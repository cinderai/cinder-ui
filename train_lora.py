import gc
import json
import os
import sys
import time
from pathlib import Path


def pick_dtype(torch, capability=None):
    major = (capability or torch.cuda.get_device_capability())[0]
    return torch.bfloat16 if major >= 8 else torch.float16


def allow_old_cards(capability=None):
    import torch
    from trl.kernels import chunked_logprob

    if (capability or torch.cuda.get_device_capability())[0] < 8:
        chunked_logprob._MM_OUT_DTYPE = False


def fix_dtypes(torch, model, dtype):
    for p in model.parameters():
        if p.requires_grad:
            p.data = p.data.float()
        elif p.dtype == torch.bfloat16 and dtype == torch.float16:
            p.data = p.data.half()
    for b in model.buffers():
        if b.dtype == torch.bfloat16 and dtype == torch.float16:
            b.data = b.data.half()
    return {str(p.dtype) for p in model.parameters() if p.requires_grad}


def nf4_path(base_path):
    return str(base_path).rstrip("/") + "-nf4"


def nf4_config(torch, dtype):
    from transformers import BitsAndBytesConfig

    return BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=dtype)


def make_nf4(base_path, out_path=None):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    out = Path(out_path or nf4_path(base_path))
    dtype = pick_dtype(torch)
    started = time.time()
    model = AutoModelForCausalLM.from_pretrained(base_path, quantization_config=nf4_config(torch, dtype), dtype=dtype, device_map={"": 0}, use_kernels=False)
    print("loaded and quantized in %.0f s" % (time.time() - started), flush=True)
    model.save_pretrained(str(out))
    AutoTokenizer.from_pretrained(base_path).save_pretrained(str(out))
    print("saved %s" % out, flush=True)


class LossGuard:
    def __init__(self, limit=0.5, window=10):
        self.limit = limit
        self.window = window
        self.losses = []
        self.stopped = False

    def push(self, loss):
        self.losses.append(float(loss))
        recent = self.losses[-self.window:]
        return len(recent) == self.window and sum(recent) / self.window < self.limit


def fast_on():
    return os.environ.get("TRAIN_FAST") != "0"


class stage:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.t = time.time()
        return self

    def __exit__(self, *exc):
        print("stage %s took %.0f s" % (self.name, time.time() - self.t), flush=True)


def fit_tokens(free_bytes, per_token=9e6, reserve=3e9):
    return max(0, int((free_bytes - reserve) / per_token))


def plan_batches(rows, smoke=False, accum=8):
    import train_data

    budget = int(os.environ.get("TRAIN_BATCH_TOKENS") or 4096)
    batches = train_data.make_batches(rows, budget, int(os.environ.get("TRAIN_BATCH_ROWS") or 4))
    if smoke:
        return batches, 1
    avg = len(rows) / max(1, len(batches))
    return batches, max(1, round(accum / avg))


def collate_one(items):
    return pad_batch(items[0])


def pad_batch(batch):
    import torch

    size = max(len(b["input_ids"]) for b in batch)
    ids = torch.zeros(len(batch), size, dtype=torch.long)
    labels = torch.full((len(batch), size), -100, dtype=torch.long)
    mask = torch.zeros(len(batch), size, dtype=torch.long)
    for i, b in enumerate(batch):
        n = len(b["input_ids"])
        ids[i, :n] = torch.tensor(b["input_ids"])
        labels[i, :n] = torch.tensor(b["labels"])
        mask[i, :n] = 1
    return {"input_ids": ids, "labels": labels, "attention_mask": mask}


def make_trainer(model, rows, args, guard, batched=False, extra=()):
    from transformers import Trainer, TrainerCallback

    class Stop(TrainerCallback):
        def on_log(self, a, state, control, logs=None, **kw):
            if logs and "loss" in logs and guard.push(logs["loss"]):
                guard.stopped = True
                print("stopped early: loss below %s" % guard.limit, flush=True)
                control.should_training_stop = True

    class Speed(TrainerCallback):
        def __init__(self):
            self.t = self.t0 = None
            self.tokens = self.rows = self.total_tokens = self.total_rows = 0

        def on_train_begin(self, a, state, control, **kw):
            self.t = self.t0 = time.time()

        def add(self, tokens, n):
            self.tokens += tokens
            self.rows += n
            self.total_tokens += tokens
            self.total_rows += n

        def on_log(self, a, state, control, logs=None, **kw):
            every = int(os.environ.get("TRAIN_SPEED_EVERY") or 5)
            if self.t is not None and self.tokens and state.global_step % every == 0:
                dt = max(1e-6, time.time() - self.t)
                print("step %d: %.0f tokens/s, %.2f examples/s" % (state.global_step, self.tokens / dt, self.rows / dt), flush=True)
                self.t, self.tokens, self.rows = time.time(), 0, 0

        def on_train_end(self, a, state, control, **kw):
            dt = max(1e-6, time.time() - self.t0)
            print("train total: %d tokens, %d examples, %.0f tokens/s, %.2f examples/s" % (self.total_tokens, self.total_rows, self.total_tokens / dt, self.total_rows / dt), flush=True)

    speed = Speed()

    class CompletionTrainer(Trainer):
        def training_step(self, model, inputs, *a, **k):
            speed.add(int(inputs["attention_mask"].sum()), inputs["input_ids"].shape[0])
            return super().training_step(model, inputs, *a, **k)

        def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
            labels = inputs["labels"]
            start = min(int((row != -100).nonzero()[0]) for row in labels)
            keep = labels.shape[1] - start + 1
            inputs = dict(inputs, labels=labels[:, -keep:], logits_to_keep=keep)
            return super().compute_loss(model, inputs, return_outputs=return_outputs, num_items_in_batch=num_items_in_batch)

    trainer = CompletionTrainer(model=model, args=args, train_dataset=rows, data_collator=collate_one if batched else pad_batch, callbacks=[Stop(), speed, *extra])
    trainer.speed = speed
    return trainer


def fit(model, rows, out, fp16, bf16, epochs=1, smoke=False, accum=8, save_steps=40, stop_loss=0.5, lr=5e-5, batched=False, checkpointing=True):
    from transformers import TrainingArguments

    fast = fast_on()
    if batched:
        rows, accum = plan_batches(rows, smoke, accum)
        print("%d micro-batches, accumulation %d" % (len(rows), accum), flush=True)

    args = TrainingArguments(
        output_dir=str(Path(out) / "run"),
        num_train_epochs=epochs,
        max_steps=3 if smoke else -1,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=1 if smoke else accum,
        dataloader_num_workers=2 if fast else 0,
        dataloader_pin_memory=fast,
        learning_rate=lr,
        lr_scheduler_type="cosine",
        warmup_steps=0.1,
        bf16=bf16,
        fp16=fp16,
        gradient_checkpointing=checkpointing,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=1,
        save_strategy="no" if smoke else "steps",
        save_steps=save_steps,
        save_total_limit=2,
        save_only_model=True,
        report_to=[],
        remove_unused_columns=False,
    )
    guard = LossGuard(stop_loss)
    trainer = make_trainer(model, rows, args, guard, batched)
    return trainer, guard


def unpack(examples, tools, rules):
    if isinstance(examples, dict):
        return examples.get("examples") or [], tools or examples.get("tools"), rules or examples.get("rules") or ""
    return examples, tools, rules or ""


def apply_cuda_settings(torch):
    torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = True
    torch.backends.cuda.enable_mem_efficient_sdp(True)
    torch.backends.cuda.enable_math_sdp(True)
    torch.backends.cudnn.benchmark = False


def try_liger():
    if os.environ.get("TRAIN_LIGER") != "1":
        return False
    try:
        from liger_kernel.transformers import apply_liger_kernel_to_qwen3

        apply_liger_kernel_to_qwen3(rope=True, rms_norm=True, swiglu=True, cross_entropy=False, fused_linear_cross_entropy=False)
        print("liger kernels on", flush=True)
        return True
    except Exception as e:
        print("liger kernels not used: %s" % e, flush=True)
        return False


def unpack_all(examples, tools, rules):
    persona = offer = None
    if isinstance(examples, dict):
        persona, offer = examples.get("persona"), examples.get("offer")
    examples, tools, rules = unpack(examples, tools, rules)
    return examples, tools, rules, persona, offer


def load_tokenizer(base_path):
    try:
        from transformers import AutoTokenizer
    except ImportError:
        return None
    for src in (nf4_path(base_path) if base_path else None, base_path):
        if src and (Path(src) / "tokenizer_config.json").exists():
            return AutoTokenizer.from_pretrained(src)
    return None


def measurer(tok):
    import train_data

    if tok is None:
        return None

    def measure(item):
        prompt, completion = train_data.render(tok, item)
        return len(tok(prompt + completion, add_special_tokens=False)["input_ids"])

    return measure


def budget_for(hp, evals):
    total = hp["budget_min"] * 60 * hp["tps"]
    return lambda heldout_tokens: max(0, total - evals * heldout_tokens / 3)


def eval_count():
    return int(os.environ.get("TRAIN_EVALS") or 6)


def build_v2(examples, tools, rules, persona, offer, tok, smoke=False):
    import train_recipe

    hp = train_recipe.hyper()
    return train_recipe.build(examples[:8] if smoke else examples, tools, rules, persona, offer, measure=measurer(tok), budget_tokens=None if smoke else budget_for(hp, eval_count()), smoke=smoke, heldout=hp["heldout"], max_len=hp["max_len"])


def dry_run(examples, base_path, tools=None, rules=""):
    import train_recipe

    examples, tools, rules, persona, offer = unpack_all(examples, tools, rules)
    hp = train_recipe.hyper()
    tok = load_tokenizer(base_path)
    started = time.time()
    if train_recipe.active():
        items, hold, stats, lengths = build_v2(examples, tools, rules, persona, offer, tok)
        for line in train_recipe.report(stats, hp["tps"], hp["budget_min"], stats["heldout_tokens"], eval_count()):
            print(line, flush=True)
        accum = train_recipe.accum_for(len(items), hp["min_steps"])
        print("optimizer steps about %d (%d rows per step), lr %g, rank %d, alpha %g, dropout %g, targets %s" % (len(items) // accum, accum, hp["lr"], hp["rank"], hp["alpha"], hp["dropout"], ",".join(hp["targets"])), flush=True)
        print("held-out ids: %s" % json.dumps([r["h"] for r in train_recipe.listing(hold)]), flush=True)
        if stats["too_long_tool_share"] > 0.02:
            print("ERROR: %.1f%% of the tool rows are longer than %d tokens, raise TRAIN_MAX_LEN" % (100 * stats["too_long_tool_share"], hp["max_len"]), flush=True)
        if stats.get("recipe", 2) >= 3:
            import train_v3

            steps = len(items) // accum
            print("epochs %d" % train_v3.epochs_for(steps, stats["tokens"], stats["budget_tokens"], hp["min_steps"]), flush=True)
            reasons = train_v3.abort_reasons(stats, train_recipe.minutes_of(stats, hp["tps"], stats["heldout_tokens"], eval_count()))
            if reasons:
                for why in reasons:
                    print("ABORT: %s" % why, flush=True)
                print("dry run took %.0f s, nothing trained" % (time.time() - started), flush=True)
                raise SystemExit(3)
    else:
        import train_data

        items, stats = train_data.build_set(examples, tools, rules)
        print("old recipe data mix: %s" % json.dumps(stats, sort_keys=True), flush=True)
        if tok is not None:
            rows, enc = train_data.encode(tok, items, 6144 if train_data.full_prompts() else 2048, 6144)
            print("encoded %d rows, %s, tokens %d" % (len(rows), json.dumps(enc), sum(len(r["input_ids"]) for r in rows)), flush=True)
    print("tokens %s" % ("from the real tokenizer" if tok is not None else "estimated at %.1f chars per token, no tokenizer found" % train_recipe.CHARS_PER_TOKEN), flush=True)
    print("dry run took %.0f s, nothing trained" % (time.time() - started), flush=True)


def train(examples, out_dir, base_path, tools=None, rules="", rank=8, epochs=1):
    import train_recipe

    if os.environ.get("TRAIN_DRY") == "1":
        return dry_run(examples, base_path, tools, rules)
    if train_recipe.active():
        return train_v2(examples, out_dir, base_path, tools, rules, epochs)
    return train_v1(examples, out_dir, base_path, tools, rules, rank, epochs)


def fit_v2(model, rows, heldout, out, fp16, bf16, hp, dtype, smoke=False, batched=False, checkpointing=True, epochs=1):
    from transformers import TrainerCallback, TrainingArguments

    import train_recipe

    fast = fast_on()
    accum = train_recipe.accum_for(len(rows), hp["min_steps"])
    if batched:
        rows, accum = plan_batches(rows, smoke, accum)
        print("%d micro-batches, accumulation %d" % (len(rows), accum), flush=True)
    steps = max(1, -(-len(rows) // (1 if smoke else accum))) * epochs
    every = max(1 if smoke else 5, steps // max(1, eval_count() - 1))
    print("about %d optimizer steps over %d epoch(s), held-out check every %d" % (steps, epochs, every), flush=True)
    args = TrainingArguments(
        output_dir=str(Path(out) / "run"),
        num_train_epochs=epochs,
        max_steps=3 if smoke else -1,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=1 if smoke else accum,
        dataloader_num_workers=2 if fast else 0,
        dataloader_pin_memory=fast,
        learning_rate=hp["lr"],
        lr_scheduler_type="cosine",
        warmup_steps=hp["warmup"],
        weight_decay=hp["weight_decay"],
        max_grad_norm=hp["clip"],
        bf16=bf16,
        fp16=fp16,
        gradient_checkpointing=checkpointing,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=1,
        save_strategy="no",
        report_to=[],
        remove_unused_columns=False,
    )
    keeper = train_recipe.BestKeeper(hp["patience"])

    class Heldout(TrainerCallback):
        def check(self, model, step):
            started = time.time()
            res = train_recipe.heldout_eval(model, heldout, dtype)
            print("heldout step %d: tool-call loss %.4f over %d tokens, leak-token rate %.4f (%.0f s)" % (step, res["loss"], res["tokens"], res["leak_rate"], time.time() - started), flush=True)
            if "honest" in res.get("slices", {}):
                print("heldout step %d slices: %s" % (step, ", ".join("%s loss %.4f leak %.4f" % (k, v["loss"], v["leak_rate"]) for k, v in res["slices"].items())), flush=True)
            return keeper.push(step, res, lambda: train_recipe.lora_snapshot(model))

        def on_train_begin(self, a, state, control, model=None, **kw):
            if heldout:
                self.check(model, 0)

        def on_step_end(self, a, state, control, model=None, **kw):
            if heldout and (state.global_step % every == 0 or state.global_step >= state.max_steps):
                if self.check(model, state.global_step):
                    print("stopped early: held-out tool-call loss has not improved for %d checks" % keeper.patience, flush=True)
                    control.should_training_stop = True

    trainer = make_trainer(model, rows, args, LossGuard(float("-inf")), batched, extra=[Heldout()])
    return trainer, keeper


def train_v2(examples, out_dir, base_path, tools=None, rules="", epochs=1):
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    import train_data
    import train_recipe

    if not base_path:
        raise SystemExit("set TRAIN_BASE_PATH to the base model folder")
    examples, tools, rules, persona, offer = unpack_all(examples, tools, rules)
    smoke = os.environ.get("TRAIN_SMOKE") == "1"
    fast = fast_on()
    hp = train_recipe.hyper()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dtype = pick_dtype(torch)
    try:
        allow_old_cards()
    except ImportError:
        pass
    if fast:
        apply_cuda_settings(torch)
        try_liger()
    cached = nf4_path(base_path)
    source = cached if (Path(cached) / "config.json").exists() else base_path
    with stage("encode"):
        tok = AutoTokenizer.from_pretrained(source)
        items, hold, stats, lengths = build_v2(examples, tools, rules, persona, offer, tok, smoke)
        recipe = stats.get("recipe", 2)
        print("recipe v%d data mix: %s" % (recipe, json.dumps(stats, sort_keys=True)), flush=True)
        for line in train_recipe.report(stats, hp["tps"], hp["budget_min"], stats["heldout_tokens"], eval_count())[1:]:
            print(line, flush=True)
        if recipe >= 3 and not smoke:
            import train_v3

            for why in train_v3.abort_reasons(stats, train_recipe.minutes_of(stats, hp["tps"], stats["heldout_tokens"], eval_count())):
                print("WARNING: the dry run would abort: %s" % why, flush=True)
        if stats["too_long_tool_share"] > 0.02 and not smoke:
            raise SystemExit("%.1f%% of the tool rows are longer than %d tokens, raise TRAIN_MAX_LEN" % (100 * stats["too_long_tool_share"], hp["max_len"]))
        rows, enc = train_data.encode(tok, items, hp["max_len"], hp["max_len"])
        print("encoded %d rows, %s, max_length %d" % (len(rows), json.dumps(enc), hp["max_len"]), flush=True)
        if not rows or enc["too_long"]:
            raise SystemExit("%d rows are longer than %d tokens after selection, raise TRAIN_MAX_LEN" % (enc["too_long"], hp["max_len"]))
        heldout = train_recipe.encode_heldout(tok, hold, hp["max_len"])
        print("held-out rows %d, tool-call tokens %d" % (len(heldout), sum(sum(r["tool"]) for r in heldout)), flush=True)
        (out / "train_examples.json").write_text(json.dumps({"recipe": recipe, "train": train_recipe.listing(items, lengths), "heldout": train_recipe.listing(hold, lengths)}))
    if enc["render_mismatch"]:
        print("WARNING: prompt plus completion differs from the full chat template render", flush=True)
    print("training tokens: %d" % sum(len(r["input_ids"]) for r in rows), flush=True)
    print("loading %s" % source, flush=True)
    with stage("load"):
        kwargs = {"attn_implementation": "sdpa"} if fast else {}
        model = AutoModelForCausalLM.from_pretrained(source, quantization_config=nf4_config(torch, dtype), dtype=dtype, device_map={"": 0}, use_kernels=False, **kwargs)
    model.enable_input_require_grads()
    lora = LoraConfig(r=hp["rank"], lora_alpha=hp["alpha"], lora_dropout=hp["dropout"], target_modules=hp["targets"], task_type="CAUSAL_LM")
    model = get_peft_model(model, lora)
    print("lora r=%d alpha=%g dropout=%g targets=%s lr=%g wd=%g warmup=%g clip=%g" % (hp["rank"], hp["alpha"], hp["dropout"], ",".join(hp["targets"]), hp["lr"], hp["weight_decay"], hp["warmup"], hp["clip"]), flush=True)
    print("trainable dtypes: %s" % sorted(fix_dtypes(torch, model, dtype)), flush=True)
    checkpointing = True
    if fast and torch.cuda.is_available():
        free = torch.cuda.mem_get_info()[0]
        longest = max(len(r["input_ids"]) for r in rows)
        fits = fit_tokens(free)
        if longest <= 2048 and fits >= longest:
            checkpointing = False
            os.environ["TRAIN_BATCH_TOKENS"] = str(min(int(os.environ.get("TRAIN_BATCH_TOKENS") or 4096), fits))
        print("gradient checkpointing %s, %.1f GB free fits %d tokens, longest row %d" % ("off" if not checkpointing else "on", free / 1e9, fits, longest), flush=True)
    epochs = 1
    if recipe >= 3:
        import train_v3

        epochs = train_v3.epochs_for(len(rows) // train_recipe.accum_for(len(rows), hp["min_steps"]), sum(len(r["input_ids"]) for r in rows), stats["budget_tokens"], hp["min_steps"])
    trainer, keeper = fit_v2(model, rows, heldout, out, dtype == torch.float16, dtype == torch.bfloat16, hp, dtype, smoke=smoke, batched=fast, checkpointing=checkpointing, epochs=epochs)
    print("trainable dtypes after trainer: %s" % sorted(fix_dtypes(torch, trainer.model, dtype)), flush=True)
    with stage("train"):
        trainer.train()
    if keeper.state is not None:
        train_recipe.lora_restore(trainer.model, keeper.state)
        print("kept the adapter from step %d (held-out tool-call loss %.4f)" % (keeper.best_step, keeper.best), flush=True)
    warned = []
    if recipe >= 3:
        import train_v3

        warned = train_v3.warnings(keeper.history)
        for line in warned:
            print("WARNING: %s" % line, flush=True)
    if smoke:
        print("smoke losses: %s" % [h["loss"] for h in trainer.state.log_history if "loss" in h], flush=True)
        print("peak vram %.1f GB" % (torch.cuda.max_memory_allocated() / 1e9), flush=True)
    else:
        trainer.model.save_pretrained(str(out))
        tok.save_pretrained(str(out))
        (out / "examples.json").write_text(json.dumps({"count": len(examples), "trained": len(rows), "stats": stats, "recipe": recipe, "hyper": hp, "epochs": epochs, "best_step": keeper.best_step, "heldout": keeper.history, "stopped_early": keeper.bad >= keeper.patience, "warnings": warned}))
    del trainer, model
    gc.collect()
    torch.cuda.empty_cache()


def train_v1(examples, out_dir, base_path, tools=None, rules="", rank=8, epochs=1):
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    import train_data

    if not base_path:
        raise SystemExit("set TRAIN_BASE_PATH to the base model folder")
    examples, tools, rules = unpack(examples, tools, rules)
    smoke = os.environ.get("TRAIN_SMOKE") == "1"
    fast = fast_on()
    full = train_data.full_prompts() or not fast
    max_length = int(os.environ.get("TRAIN_MAX_LEN") or (6144 if full else 2048))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dtype = pick_dtype(torch)
    try:
        allow_old_cards()
    except ImportError:
        pass
    if fast:
        apply_cuda_settings(torch)
        try_liger()
    cached = nf4_path(base_path)
    source = cached if (Path(cached) / "config.json").exists() else base_path
    with stage("encode"):
        tok = AutoTokenizer.from_pretrained(source)
        items, stats = train_data.build_set(examples[:8] if smoke else examples, tools, rules, smoke=smoke, full=full)
        print("data mix: %s" % json.dumps(stats, sort_keys=True), flush=True)
        rows, enc = train_data.encode(tok, items, max_length, 6144)
        print("encoded %d rows, %s, max_length %d" % (len(rows), json.dumps(enc), max_length), flush=True)
    if enc["render_mismatch"]:
        print("WARNING: prompt plus completion differs from the full chat template render", flush=True)
    if not rows or enc["too_long"] > len(items) / 2:
        raise SystemExit("too many examples exceed %d tokens (%d of %d), raise TRAIN_MAX_LEN" % (max_length, enc["too_long"], len(items)))
    cap = int(os.environ.get("TRAIN_MAX_EXAMPLES") or 0)
    if cap and len(rows) > cap:
        rows = rows[:cap]
    minutes = float(os.environ.get("TRAIN_BUDGET_MIN") or 0)
    if minutes:
        before = len(rows)
        rows = train_data.pick_budget(rows, minutes, float(os.environ.get("TRAIN_EST_TPS") or 500))
        print("time budget %.0f min: using %d of %d rows" % (minutes, len(rows), before), flush=True)
    print("training tokens: %d" % sum(len(r["input_ids"]) for r in rows), flush=True)
    print("loading %s" % source, flush=True)
    with stage("load"):
        kwargs = {"attn_implementation": "sdpa"} if fast else {}
        model = AutoModelForCausalLM.from_pretrained(source, quantization_config=nf4_config(torch, dtype), dtype=dtype, device_map={"": 0}, use_kernels=False, **kwargs)
    model.enable_input_require_grads()
    lora = LoraConfig(r=rank, lora_alpha=rank * 2, lora_dropout=0.05, target_modules="all-linear", task_type="CAUSAL_LM")
    model = get_peft_model(model, lora)
    print("trainable dtypes: %s" % sorted(fix_dtypes(torch, model, dtype)), flush=True)
    checkpointing = True
    if fast and torch.cuda.is_available():
        free = torch.cuda.mem_get_info()[0]
        longest = max(len(r["input_ids"]) for r in rows)
        fits = fit_tokens(free)
        if longest <= 2048 and fits >= longest:
            checkpointing = False
            os.environ["TRAIN_BATCH_TOKENS"] = str(min(int(os.environ.get("TRAIN_BATCH_TOKENS") or 4096), fits))
            print("gradient checkpointing off, %.1f GB free, micro-batch up to %d tokens" % (free / 1e9, fits), flush=True)
        else:
            print("gradient checkpointing on, %.1f GB free fits %d tokens, longest row %d" % (free / 1e9, fits, longest), flush=True)
    trainer, guard = fit(model, rows, out, dtype == torch.float16, dtype == torch.bfloat16, epochs=epochs, smoke=smoke, batched=fast, checkpointing=checkpointing)
    print("trainable dtypes after trainer: %s" % sorted(fix_dtypes(torch, trainer.model, dtype)), flush=True)
    with stage("train"):
        trainer.train()
    if smoke:
        print("smoke losses: %s" % [h["loss"] for h in trainer.state.log_history if "loss" in h], flush=True)
        print("peak vram %.1f GB" % (torch.cuda.max_memory_allocated() / 1e9), flush=True)
    else:
        trainer.model.save_pretrained(str(out))
        tok.save_pretrained(str(out))
        (out / "examples.json").write_text(json.dumps({"count": len(examples), "trained": len(rows), "stats": stats, "stopped_early": guard.stopped}))
    del trainer, model
    gc.collect()
    torch.cuda.empty_cache()


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "make_nf4":
        make_nf4(*sys.argv[2:4])
    elif len(sys.argv) >= 3 and sys.argv[1] == "dry":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        dry_run(json.loads(Path(sys.argv[2]).read_text()), sys.argv[3] if len(sys.argv) > 3 else os.environ.get("TRAIN_BASE_PATH", ""))
    else:
        raise SystemExit("usage: train_lora.py make_nf4 BASE_DIR [OUT_DIR] | dry PAYLOAD.json [BASE_DIR]")
