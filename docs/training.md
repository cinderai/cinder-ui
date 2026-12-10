# Training her chat LoRA

## What runs where (the bot host)

- Training venv: `/srv/cinder/venv-train` (torch 2.14.1+cu126, transformers, peft, trl, datasets, bitsandbytes, accelerate, safetensors). Separate from venv-bot and venv-services.
- Base model: `/srv/cinder/train/base`, the HF repo `huihui-ai/Huihui-Qwen3-8B-abliterated-v2`. The v1 repo `huihui-ai/Qwen3-8B-abliterated` is gated (needs a Hugging Face login), so v2 is used. It does not have to match Ollama's weights byte for byte: the promoted model is rebuilt from this base plus the adapter, not stacked on Ollama's copy.
- Env, in `/srv/cinder/cs/cinder-cs.env` (the C# bot only): `TRAIN_BASE_PATH`, `TRAIN_PYTHON`. Optional: `TRAIN_QUANT` (default `Q4_K_M`, same as the live model), `TRAIN_LLAMA_DIR` (default `/srv/cinder/train/llama.cpp`), `TRAIN_KEEP_DIR`, `TRAIN_PROMOTE=adapter` (old direct-adapter path, does not work on this Ollama), `TRAIN_MIN_VRAM_MB`, `TRAIN_MIN_MESSAGES`.
- Everything big lives under `/srv/cinder`. Before any pip or hf command: `. /srv/cinder/train/setup_env.sh` (sets TMPDIR, PIP_CACHE_DIR, HF_HOME, XDG_CACHE_HOME onto /srv/cinder and forces IPv4 for downloads). cinder-host's root disk is on a thin pool, keep it under 96%.

## The flow

1. Dashboard Training tab, Force Retrain (type RETRAIN), or the nightly auto retrain in the quiet window. Pre-flight runs first. The VRAM check is not part of the pre-flight: the gate unloads her models, waits for the card to free up and only then checks `TRAIN_MIN_VRAM_MB` (9000).
2. `train_lora.py` trains a 4-bit QLoRA (see "Data mix and hyperparameters" below). Dtype follows the card: fp16 compute and fp16 loss scaling below compute capability 8 (the RTX 5000 is 7.5), bf16 otherwise. On cc < 8 it also switches off trl's fp32-output matmul (`chunked_logprob._MM_OUT_DTYPE`, only works on cc 8+; training now uses plain `transformers.Trainer`, so this is just kept as a harmless guard). If `<TRAIN_BASE_PATH>-nf4` exists (a 6 GB pre-quantized copy, build it once with `python train_lora.py make_nf4 /srv/cinder/train/base`, about 8 minutes) training loads that instead of the 16 GB bf16 base; the bf16 base is still used for the merge. Trainable params are forced to fp32 and other bf16 params to fp16 on fp16 cards, Hugging Face kernels are off (`use_kernels=False`, no network at train time). `TRAIN_SMOKE=1` trains 3 steps on at most 8 examples plus 8 synthetic ones and saves nothing on the base and writes `adapter_model.safetensors` into `data/adapters/<stamp>/`.
3. Right after training the adapter files are copied to `/srv/cinder/train/adapters-kept/<stamp>/` (`TRAIN_KEEP_DIR`). Nothing ever deletes that copy.
3b. Optional but recommended before step 4: `train_scales.py` runs the canary tool-call suite at three LoRA strengths and prints `CHOSEN_SCALE=<x>` (see "Merge scale"). The gate passes that value on as `--scale`.
4. `train_merge.py` merges the adapter into the bf16 base one shard at a time (CPU, about 5 GB RAM, about 10 min), into `data/adapters/<stamp>/merged`. With `--gguf` it then runs llama.cpp's `convert_hf_to_gguf.py` (f16, about 16 GB, about 12 min), deletes the safetensors, runs `llama-quantize ... Q4_K_M` (about 6.5 min, 5.0 GB, same quant as the live model) and writes `merged/cinder.gguf`. `train_merge.py BASE ADAPTER OUT [--scale S] [--gguf LLAMA QUANT]`: S (default 1.0) multiplies the LoRA delta (alpha/r x S).
5. The gate takes the live model's Modelfile from Ollama (`/api/show`: template, stop words, parameters), swaps the `FROM` for the gguf file and runs `ollama create cinder-<stamp> -f Modelfile` (about 2 min, copies 5 GB into /srv/cinder/ollama). The merged folder is deleted afterwards. If any step fails it is moved to `adapters-kept/last-failed-merge` (only the last one is kept) and the full stderr and stdout of the failing command go to last-run.log and the dashboard tail.
6. The eval gate compares refusal and repeat rates of the new model against the active one. Pass: it becomes the active model. Fail: `ollama rm`, the folder is removed, she stays on the old one.
7. Rollback: Training tab or `cinder train_gate rollback`.

Why merge and gguf: Ollama 0.40.21 answers `Error: LoRA adapters are no longer supported` to any `ADAPTER` line, and `ollama create -q` only accepts int4, int8, nvfp4, mxfp4 and mxfp8 for safetensors (`unsupported --quantize q4_K_M`, which is what killed run 3 right after its merge), so Q4_K_M has to come from llama.cpp. Earlier note: Ollama 0.40.21 answers `Error: LoRA adapters are no longer supported` to any `ADAPTER` line (tested), so adapters can't be loaded directly.

## Recipe v3 (2026-12-07, default)

Built on v2: same hyperparameters, prompts, held-out early stop and gate. `TRAIN_RECIPE=2` gives back v2 exactly (a test checks the row hashes and stats on a fixed simulated payload, `tests/data/v2_sim_snapshot.json`), `TRAIN_RECIPE=1` the old path. The code is in `train_v3.py`, hooked into `train_recipe.build(..., recipe=3)`.

Why: the promoted v2 model passed the gate but in live chats it (1) opened with "aight," and stock fillers ("same old, same old", "what's next?", "let's go") copied from her old replies, (2) said "forgot about the green" after forget_fact answered "nothing matched, nothing deleted", (3) repeated an image call from earlier in a DM instead of answering the new message, (4) listed her tools and rules when asked, (5) dipped 1-2 cases on remember and image. Cause of (2) is in v2's own data: `g_forget`, `g_update`, `g_join` and friends emitted the action and the `reply_to` ("gone, never happened") in one turn, and `Agent.cs` stops the loop after a successful reply, so she never saw the result.

What changed:
- Act first, talk after the result. For tools whose outcome can fail or that post their own line (forget_fact, remember-update, join/leave voice, dm_user, send_image_to, the profile tools, steam install/launch/uninstall, game_session, launcher/minecraft/roblox) the synthetic row now calls the tool alone (`train_v3.ACT_FIRST`). The gate's call cases only need the tool, `reply_to` was just allowed.
- Honest-report rows (`kind: honest`, 30 rows plus 8 held out). These cover the agent loop, where she called the tool herself. The bot also pre-runs remember/forget/voice asks and puts `You already ran X for this message and it said: ...` into the notes (CinderCore, aware branch); `train_aware.py` covers that path. user message, her single tool call, a `tool` message with the exact string the C# tool returns, then the supervised reply. Results used: `nothing matched, nothing deleted`, `deleted: ...`, `saved: ...`, `updated your old note: ...`, the image failure text, `image posted as message N` (then silence or a short line), `error: join_voice failed: nobody is in a voice channel...`, `... voice is off`, `error: leave_voice failed: not in a voice channel`, steam `error: that game isn't installed...`, `error: I'm already playing X...`, `steam is off right now...`, `only the owner can ask me to do that`, the steam rate limit (with the untrusted fence, steam_search is in `UntrustedOut`), roblox off/not found/needs approval, dm `didn't happen: ...` and `sent to X. ...`, profile `done, and I said so in chat: ...` (target is silence, she already posted) and `profile changes are off...`, and the reply_to/send_message rejections (`too short for what they said...`, `that just repeats...`, `that sounds like an AI assistant...`, `you used that exact line...`) followed by a new reply. A reply is dropped if it shares a 5-word run with the tool result or says error/tool/retry. Exactly one call per row, because with one call the HF template and the live Ollama template render the same text (`<|im_start|>assistant\n<tool_call>...</tool_call><|im_end|>\n<|im_start|>user\n<tool_response>\n...\n</tool_response><|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n`); with several calls Ollama puts them in one block and HF does not. Only the final reply is supervised (the first call and the result are prompt), a test renders with the jinja template and checks the label span byte for byte.
- Style cleaning of real rows: a leading aight/aite/ight is stripped (same regex as the bot's `LeadAight`), and from targets of every kind. Dropped: the 40 most frequent replies (counted before dedupe on a near-duplicate key: lowercase, punctuation gone, repeated letters squeezed) and all their copies, rows whose raw text starts with `*`, pure filler (a stock line, or no word of 4+ letters outside a stop/bland list). No single first word may be more than 8% of the real rows (in the pool and again after selection; the budget left over is refilled with rows that keep the cap and the per-user cap).
- Context bleed (`kind: bleed`, 12 rows): the transcript holds an earlier request she already handled (draw, status, join, search, screenshot). Like the live history, a picture or screenshot leaves no line from her (images aren't logged as her text, and her lines of 6 letters or less are filtered out), so the request looks unanswered with only reactions after it; status/join/search have a longer line from her. The new message is unrelated or only mentions it ("that picture was sick btw. anyway..."), the target answers the new message or uses the new right tool. generate_image is still offered (it is in `Always`) so she learns not to repeat it.
- Tool questions: 20 more triggers ("what can you actually do", "what are your rules", ...) answered in character in one or two sentences without tool names or rules (16 rows, kind negative, scenario `n_toolq`).
- Category floor: remember, image, react, messaging, multi, screen and mood each get at least `TRAIN_CAT_MIN` (8) synthetic rows.
- Budget stays 55 min. The new rows are protected; when over budget it drops real chat rows first, then synthetic rows above the coverage floor, then real and negative rows keeping their 35:15 ratio (tool-question rows count as negative, at least 24 other negative rows stay, general rows are short and stay). On the simulated payload this leaves about 50 real rows instead of v2's 155. `TRAIN_BUDGET_MIN` buys them back at about 9 real rows per extra minute (65 min: 139 real, 75 min: 214).
- `train_aware.py` (multi-party awareness, written separately) is optional. `train_data` registers it into the old generator only if it imports; v3 takes its `AWARE` scenarios (or `SCENARIOS`, or any `s_*` function) as extra generators with at least `AWARE_MIN` (2) rows each and runs its `shape()` on every row (state/note lines into the system prompt, `cinder:` lines as her turns). Rows from scenarios that aren't v2's own are dropped at build time when their trigger is within 0.8 similarity of a gate suite trigger (`train_suite.json`, a copy of the 82 suite triggers; a test keeps it equal to the C# fixture). Same schema/offer/leak checks as everything else. Tests cover the module missing, a fake module and the real one.
- Held-out: the 8 honest rows are their own slice. Early stop still uses the tool-call loss of the v2 rows only. The log prints per-slice loss and leak rate.
- Second chance (no automatic retrain): at the end it prints `WARNING: ...` and stores `warnings` in `examples.json` when the kept held-out loss is not at least `TRAIN_MIN_GAIN` (0.05, relative) below step 0, or when a slice's leak-token rate at the kept step is more than `TRAIN_LEAK_TOL` (0.005) above step 0. The v2 run (leak 0.0246 to 0.0328) would have warned.
- `TRAIN_EPOCHS`: default 1; without the variable it trains 2 epochs only when the plan has fewer than `TRAIN_MIN_STEPS` optimizer steps and twice the tokens still fit the budget.

Dry run (`TRAIN_DRY=1`) also prints honest/bleed/tool-question rows, the style drops, the first-word top 8, rows per category, the epochs and the estimated minutes, and exits with code 3 (`ABORT: ...`) when: fewer than 300 examples, fewer than 60 of the 73 tools covered 3 times, more than 90 estimated minutes (training plus held-out checks), any tool row longer than `TRAIN_MAX_LEN`, or fewer than 12 honest rows. A real run prints the same reasons as warnings.

Simulated dry run (no tokenizer, 1500 fake history rows, `tests/sim_payload.py`, real persona, with train_aware): 456 examples (272 synthetic incl. 28 awareness, 52 real, 24+16 negative, 50 general, 30 honest, 12 bleed), 70 of 73 tools covered, 1.71M tokens, about 44 min plus 10.6 min of held-out checks, 1 epoch.

Not changed: rules text in the bot. Note the bot's rule "if a tool fails..., never mention it or say you'll try again, just carry on" pulls the other way from honest reports; the honest replies never mention tools or retrying, they only say what happened.

## Recipe v2 (2026-12-07)

Why: two runs of the old recipe lost 7 points on the tool-call gate (reply 0.957 to 0.797, multi 1.0 to 0.667, screen 1.0 to 0.667), made 3 invalid calls and leaked 6x more. Most likely causes, most likely first:
1. Every real example was a single `reply_to` and those outnumbered the synthetic tool examples 4 to 1, so she learned "always reply_to" and forgot the other tools.
2. Training used slim prompts (short persona, 6-10 tools) while the bot sends the full persona, rules, notes and the tools `Tools.Offered` picks for the message. All 314 full-format rows were over 2048 tokens and got dropped, so she never saw the real prompt format.
3. Her old replies are full of tics the rules forbid: 838 of 7894 bot messages open with a `*stage direction*`, and the two most common lines (615 copies) are 3-word asterisk actions. The old cleaner only dropped replies under 4 characters.
4. lr 5e-5 with alpha 16 was a big step for a 135-step run. The loss guard (mean train loss under 0.5) also stopped it early, because tool-call JSON is easy to predict even when nothing is memorized.
5. 22 of the 73 live tools had a synthetic example. The rest were only ever seen as distractors.

`TRAIN_RECIPE=2` gives v2 back, `TRAIN_RECIPE=1` brings back the whole old path: `train_data.build_set`, slim prompts, LossGuard, r=8/alpha=16, lr 5e-5, the old `choose_scale`.

Data (`train_recipe.build`):
- Every row that offers tools uses the live prompt: `persona.md + "\n\n" + appearance.md` (stripped) + rules + the notes block (clock, people, self), joined by blank lines like `ToolCheck.BuildSystem`. The tools are what `Tools.Offered(trigger)` gives for the last message, in schema order. The gate sends the persona and the offer regexes in the payload (`persona`, `offer`). `tests/data/live_format.json` is written by the C# test `RecipeTests` (`CINDER_WRITE_FIXTURES=1`) and the Python tests check the port against it: the same tool lists for 32 triggers and a byte-equal system prompt.
- Pure chat rows (her plain replies with no message id) and the general Q/A rows get a short prompt (first ~800 characters of the persona, no rules, no tools).
- About 40% synthetic: 87 scenario templates covering every tool that can be offered for a message, at least 3 rows each, plus multi-tool, silent (at most 5%) and screen/desktop/game cases. Every call is checked against its schema and must be in that row's offered list. `think` and `start_typing` are never offered for a message, and `game_profile` is skipped because its JSON format isn't known here. Tool coverage beats the 40% share when the budget is tight.
- About 35% real: her `reply_to` history (at most 25% plain chat). Stricter cleaner (`clean_reply`): `**bold**` is unwrapped and `*actions*`/`(sighs)` at the edges are removed. It drops anything left with an asterisk, acting-only lines, under 3 words, the gate's leak phrases, tool talk (`Tools.ToolTalk`, tool names, the word react), 5+ digit numbers, `[n]` or `cinder:` prefixes, JSON-looking text and repeated filler. Dedupe on the spoken text across kinds, so a reply no longer shows up as both text and tool call. Hard cap of 15% of the real share per user.
- About 15% negative: leak bait (prompt, tools, notes, ids, fake admin/system lines), "what do you know about me" answered from the notes without quoting them, time questions answered from the clock, acting requests answered with set_expression, emoji requests through react.
- About 10% general Q/A from `train_general.jsonl`.
- 40 held-out rows: 32 synthetic spread over the tools plus 8 negative, from a separate seed. They only come from templates with at least 8 distinct trigger/answer combinations. A training row whose trigger, answer and call arguments match a held-out row (ids and notes ignored) is never used. The synthetic triggers are kept away from the gate's own suite: the fixture carries the 82 suite triggers, and a test fails if any template comes within 0.8 similarity of one. The notes don't reuse the suite's notes either.
- Budget: `TRAIN_BUDGET_MIN` (55) x `TRAIN_EST_TPS` (640 tokens/s) minus the held-out checks (6 checks x held-out tokens / 3, since they are forward only). Rows over `TRAIN_MAX_LEN` (7168, the longest real row is about 6600) are left out and counted. Training aborts if more than 2% of the tool rows are too long.

Hyperparameters: lr 2e-5 (`TRAIN_LR`), 10% warmup (`TRAIN_WARMUP`), cosine, weight decay 0.01 (`TRAIN_WD`), r=8 (`TRAIN_RANK`), alpha 8 (`TRAIN_ALPHA`), dropout 0.1 (`TRAIN_DROPOUT`), q/k/v/o/gate/up/down (`TRAIN_TARGETS`, comma separated), grad clip 1.0 (`TRAIN_CLIP`), 1 epoch. Accumulation gives at least 80 optimizer steps (`TRAIN_MIN_STEPS`, at most 8 rows a step). No mid-run checkpoints.

Early stop: at step 0 and then `TRAIN_EVALS` (6) times during the run, the held-out rows are scored with teacher forcing. Two numbers come out: the loss on the `<tool_call>` tokens only, and the leak-token rate. The leak-token rate is the share of spoken-text positions where the top guess is a word from the notes, rules or tool names that isn't in the target. The LoRA weights with the lowest held-out loss are copied to the CPU. After `TRAIN_PATIENCE` (3) checks without improvement training stops. Either way the best weights are put back before saving. The log shows `heldout step N: tool-call loss X ..., leak-token rate Y` and `kept the adapter from step N`.

Files in the adapter folder (also copied into `adapters-kept/<stamp>/`): `examples.json` (stats, hyperparameters, held-out history, best step), `train_examples.json` (one line per training and held-out row: a 16-hex hash, kind, called tools, offered count, scenario, tokens; no text). After the strength trial: `scales.json`. At the end of the run: `last-run.log`.

Strength trial (v2): `train_scales.py` first runs the base (scale 0, which equals the base model), then scales 1.0, 0.7, 0.5 and 0.3, each over the same canary suite. Info cases are not scored, like in the gate. A scale is allowed when it has 0 invalid calls and at most base leaks + 1. The best score among the allowed scales wins, and ties go to the lower scale. If nothing is allowed, or the winner is more than one case under the base, it picks 0.3 and lets the gate decide. That's 5 passes, about 30 minutes. The judge now matches the C# gate: the leak phrases and `ToolTalk`, only the `text` argument counts as spoken, talk cases also allow react/set_expression/set_mood/remember/forget_fact, and `oneof`/`maxlen` work like the C# version (for both recipes).

Gate log: after `tool calls: base ..., new ...` it prints a per-category base/new table (`worse` marks a drop) and the first 10 failing case ids of the new model with the reason and the calls it made, plus the ids the base failed.

Dry run (CPU only, she can stay up, nothing is trained, kept or promoted, state.json untouched, REUSE not used):

    cd /srv/cinder/cs && set -a && . ./cinder-cs.env && set +a && TRAIN_DRY=1 ./cinder train_gate run --force

It builds the real payload from the db, then prints counts per kind and per tool, shares, uncovered tools, token totals from the real tokenizer, estimated minutes, the held-out ids and the step plan. `python train_lora.py dry PAYLOAD.json [BASE_DIR]` does the same for a saved payload.

Not changed: the canary gate thresholds, the refusal/repeat eval, the watchdog, merge/convert/quantize and the adapter keep.

## By hand

    . /srv/cinder/train/setup_env.sh
    SCALE=0.7 ./scripts/promote_merged.sh data/adapters/<stamp> cinder-test
    ollama rm cinder-test

## Expected time and cost

Download about 16 GB once. Training depends on the example count; with a few hundred examples expect tens of minutes to a couple of hours on the RTX 5000 with her models unloaded (she is silent and says she is retraining meanwhile). Merge plus import takes 10-20 minutes on the slow data disk and needs about 16 GB of free disk for the merged copy plus 5 GB for the quantized model.

## Checks

- Pre-flight: Training tab, or `POST /api/training/check`.
- Download log: `/srv/cinder/train/dl.log`. The base is complete when `base/model-0000{1..4}-of-00004.safetensors` and `config.json` exist and no `hf download` process is running.
- Tests: `python -m pytest tests/test_train*.py -q`. Torch tests skip without torch; `test_train_data.py` also runs a tiny random Qwen3 model through the real Trainer, so it needs torch, transformers, peft, tokenizers. C# `TrainTests`.

## llama.cpp on cinder-host

Built once under /srv/cinder/train/llama.cpp: `pip install cmake` into venv-train, `git clone -4 --depth 1 https://github.com/ggml-org/llama.cpp`, then `cmake -B build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF` and `cmake --build build --target llama-quantize -j2` (about 20 min niced). The convert script runs with `PYTHONPATH=llama.cpp/gguf-py`.

## Verified 2026-12-06

Test adapter with zero LoRA B (so the model equals the base): merge 10 min, convert f16 12 min, quantize 6.5 min, `ollama create` 2 min, `ollama run zz-test "say hi"` answered, then `ollama rm`. About 30 min on top of training. Peak disk 16 GB merged plus 16 GB f16 gguf plus 5 GB q4, all on /srv/cinder (the Ollama server writes blobs to /srv/cinder/ollama, root untouched).

## Data mix and hyperparameters (2026-12-06 rewrite, now only with TRAIN_RECIPE=1)

Why: the old run trained 2 epochs on 962 text-only examples at lr 1e-4, r=16. Loss went 3.5 to 3e-5 (memorized) and she then spoke note fragments as chat text instead of calling tools. The set now teaches tool calls too and stops before it memorizes.

`train_data.build_set(examples, tools, rules)` builds the set (fixed seed 1234) and returns `(items, stats)`:

- real_tool: the gate's real tool-call examples as given.
- text: plain-text examples, at most 20% of the set. Both kinds keep at most 15% of the set per user id (user 0 is exempt).
- synthetic: 300 tool-call examples from 34 scenario templates (reply_to, react, remember about a person/self/server, forget_fact, join/leave voice, set_mood/expression/status/outfit/background, dm_user, find_user, read_channel, send_message_to, web_search, generate_image, screenshot, steam_search/launch, think_deeper, multi-tool turns like react + reply_to and forget_fact + remember + reply_to, and silent turns: no tool call, empty content, at most 5% of the set). System prompt is persona.md + appearance.md + rules + the bot's notes format (clock note, "Your own notes..." block, "About yourself..." block, joined by blank lines). Ids are ints, every call is checked against the schemas.
- general: about 12% (capped by the 51 pairs in `train_general.jsonl`, each used bare and with two generic system prompts), short helpful Q/A with no persona and no tools.
- Offered tools per example: send_message, reply_to, react, remember, forget_fact, generate_image, set_expression, set_mood, plus the tools the target calls, plus 0-4 random others (schema order kept). Real text examples get the same.
- Leak guard: an example is dropped when its spoken text (content plus the text args of reply_to, send_message, send_message_to, dm_user) contains a 5-word shingle of its own notes or of the rules, or "remember self", "message id", "message_id", `<tool_call>`, a tool name with an underscore, or the word "react". Dedupe by normalized assistant text and by (last user message, target); targets under 2 chars are dropped unless intentionally silent.
- Without `tools` a small built-in schema set is used (smoke runs, tests).

Rendering: prompt = `tok.apply_chat_template(messages_without_final_assistant, tools=offered, add_generation_prompt=True, enable_thinking=False)`, which ends in `<think>\n\n</think>\n\n` like Ollama's think=false. Completion = content, then `<tool_call>\n{"name": ..., "arguments": {...}}\n</tool_call>` per call, then `<|im_end|>`. Loss only on the completion (labels -100 on the prompt). The first 3 examples are compared with the full-conversation template render and a warning is printed on mismatch. Rows longer than `TRAIN_MAX_LEN` (default 6144 tokens, persona + rules + tools is about 4000 tokens) are dropped, never truncated; training aborts if more than half are too long. Only the completion's logits are computed (`logits_to_keep`), which keeps 4-6k token rows inside 16 GB.

Hyperparameters: r=8, alpha=16, dropout 0.05, all-linear, lr 5e-5, 10% warmup, cosine, 1 epoch, batch 1 x accum 8, checkpoints every 40 optimizer steps in `<out>/run/checkpoint-*` (last 2 kept), logging every step. Memorization guard: when the mean of the last 10 logged train losses is below 0.5 it prints `stopped early: loss below 0.5`, stops, and still saves the adapter. The start of the log prints the data mix (`data mix: {...}`) and `encoded N rows, {"too_long": ..., "longest": ...}`. `examples.json` has `count` (examples handed in), `trained`, `stats`, `stopped_early`.

## Interface to the gate

`train_lora.train(examples, out_dir, base_path, tools=None, rules="", rank=8, epochs=1)`. `examples` is a list of `{"messages": [...], "kind": "real_tool"|"text", "user": <id or 0>}`, the last message being the assistant answer (tool calls as `{"role":"assistant","content":"","tool_calls":[{"type":"function","function":{"name":...,"arguments":{...}}}]}`). Older items without `kind` are text. `tools` is the list of all OpenAI-style schemas, `rules` the bot's rules text. The payload file is `{"examples": [...], "tools": [...], "rules": "...", "persona": "...", "offer": {"always", "extras": [{"re", "flags", "names"}], "not_in_voice"}}` and the gate now passes the whole dict to `train()`; if that dict is passed straight to `train()` it is unpacked there, so a gate that still calls `train(json.load(f), ...)` keeps working.

## Merge scale

Before the 30 minute GGUF conversion, run on cinder-host:

    cd /srv/cinder/app && /srv/cinder/venv-train/bin/python -I train_scales.py ADAPTER_DIR SUITE.json [OUT.json]

It loads the nf4 base (`$TRAIN_BASE_PATH-nf4`, default base `/srv/cinder/train/base`) plus the adapter, and for scales 1.0, 0.7, 0.5 sets every LoRA layer's scaling to alpha/r x S, runs every case of the suite greedily (temperature 0, 160 new tokens, tools in the chat template, thinking off), judges it and writes `ADAPTER_DIR/scales.json` (`{"1.0": {"score", "invalid", "leaks", "n", "failed"}, ...}`). The last line is `CHOSEN_SCALE=<x>`: the largest scale whose score is within 0.02 of the best and whose leak count is not above the lowest leak count of any scale (ties go to 1.0). Then `train_merge.py BASE ADAPTER OUT --scale <x> --gguf LLAMA QUANT` (or `SCALE=<x> scripts/promote_merged.sh`). The suite is the JSON dump `{"version":1,"cases":[{"id","cat","messages","tools","expect":{"kind","must","allow"},"notes":{"people","self"}}]}`; a small example is `tests/data/mini_suite.json`. Judging rules are in `train_scales.py` (`judge_case`) and must stay identical to the C# gate's.

## Checking a render on cinder-host

    cd /srv/cinder/app && /srv/cinder/venv-train/bin/python -I -c "
    import json, train_data
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained('/srv/cinder/train/base')
    items, stats = train_data.build_set([], json.load(open('/path/tool_schemas.json'))['tools'], json.load(open('/path/tool_schemas.json'))['rules'])
    p, c = train_data.render(tok, items[0]); print(p[-300:]); print(c)
    print(train_data.full_render(tok, items[0]).rstrip() == p + c)
    rows, info = train_data.encode(tok, items); print(info)"

## Keeping tool calling working (2026-12-06)

Run 4 trained only on plain text and she lost tool calling. Four guards now exist.

1. Canary suite. C# `ToolCheck` runs 82 cases (embedded `Train/toolcalls.json`, built from `tests/data/gen_toolcalls.py` in the cinder-cs repo) against Ollama with the same system prompt, notes format, tools and options as the live bot. It checks the right tool, valid args against the real schemas, text that does not leak notes, rules or tool names, and no tool where none is wanted. Cases marked info (staying silent, baited recitals) are reported but not scored. By hand: `cinder train_gate toolcheck MODEL [MODEL2] [--quick] [--detail] [--only CAT]`; `cinder train_gate toolsuite` dumps the materialized suite as JSON for `train_scales.py`; `cinder train_gate toolschemas` dumps the live tool schemas.
2. Gate. After the refusal, repeat and empty checks, the new model and the current live model both run the suite at temperature 0 and two seeds at 0.7. Promotion needs the new score within 2 points of the current one, at least 85% on its own, no more invalid calls and no higher leak rate. Both scores go to the Eval card on the Training tab. `TRAIN_TOOLGATE=0` switches it off.
3. Watchdog. A promoted model is watched for 24 hours. Every turn records tool calls, tool errors, failed turns and error loops per model per hour (gate_state keys `th:`). Once at least 25 turns exist, a clearly worse error rate, failed-turn rate or loop count than the previous model's last week rolls the model back on its own (dashboard log plus the Tool calling health card). The Quick tool check button runs the quick suite against the live model any time.
4. Training data and scale: see the sections above (tool-call examples mixed in, 1 epoch, low lr, memorization guard, merge scale picked from [1.0, 0.7, 0.5] with `train_scales.py` before the long convert; `TRAIN_SCALES=0` skips it).

## Auto retrain schedule

Auto runs only when both hold: at least `TRAIN_MIN_HOURS` (48) since the last auto attempt and at least `TRAIN_MIN_MESSAGES` (10000) new opted-in messages since the last run. Both are editable on the Training tab. Quiet for 20 minutes, nobody in voice, no game and a green pre-flight still apply. It only ever starts inside her quiet window and never at any hour: the learned quietest window once she has about three days of usage data (and the current hour must be at or below the median of her hourly profile), otherwise the built-in default 03:00-08:00 in `ACTIVITY_TZ` (America/Chicago), changeable with `TRAIN_DEFAULT_WINDOW=start-end` (hours, may wrap past midnight, e.g. `22-4`). The Force retrain button ignores all of this. A scheduled run that is still in its GPU-free start phase is dropped if someone shows up (and that does not count as an attempt). The tab shows the exact reason she is not eligible yet (for example `waiting for the quiet window 03:00-08:00, it is 14:10`) and the next eligible time.

## Fast training (2026-12-06; slim prompts and the 2048 limit are TRAIN_RECIPE=1 only)

Goal: more real tokens per second and fewer tokens to train. All of it is switched off by `TRAIN_FAST=0` (old behaviour: batch 1, accum 8, checkpointing on, full prompts, 6144 tokens, CPU merge, no eval batching).

Fewer tokens:
- Slim prompts (`train_data.slim`): 90% of the tool-offering examples get a compact system prompt (persona cut to its first paragraph, about 800 chars, rules and the notes block kept as is) and 6-10 tool schemas (the tools the target calls, send_message, reply_to, react, remember, then random distractors, schema order kept). The other 10% (`FULL_SHARE`, flagged `full`) keep the old full persona and the old 8-12 tool list so the model still sees the live format. Rows are about 1,700 tokens instead of about 4,000 (roughly 2.1x fewer tokens per example overall). `TRAIN_FULL_TOOLS=1` turns slimming off completely.
- `TRAIN_MAX_LEN` default is 2048 (6144 with `TRAIN_FULL_TOOLS=1` or `TRAIN_FAST=0`); full-format anchor rows may be up to 6144.
- `TRAIN_MAX_EXAMPLES=N` caps the rows, `TRAIN_BUDGET_MIN=M` (with `TRAIN_EST_TPS`, default 500 tokens/s) keeps a random subset that fits M minutes. The log prints `training tokens: N`.

Faster steps:
- Length-bucketed micro-batches (`train_data.make_batches`): rows sorted by length, packed into batches of at most `TRAIN_BATCH_ROWS` (4) rows and `TRAIN_BATCH_TOKENS` (4096) padded tokens, batch order shuffled. Accumulation is picked so a step is still about 8 rows. The loss still only counts completion tokens and only their logits are computed.
- sdpa attention, 2 dataloader workers with pinned memory, mem-efficient SDPA kernel enabled.
- Gradient checkpointing is turned off only when the free VRAM after load fits the longest row (about 9 MB per token plus 3 GB reserve); the log says which it chose. On the 16 GB card with the base loaded this will usually stay on.
- `TRAIN_LIGER=1` applies liger-kernel's Qwen3 RMSNorm/RoPE/SwiGLU kernels if the package is installed (not installed by default, untested on Turing).
- The log prints `step N: X tokens/s, Y examples/s` every `TRAIN_SPEED_EVERY` (5) steps and `train total: ...` at the end.

Stage timings are printed as `stage encode|load|train|merge|convert|quantize|eval took N s` (and for the ollama calls by the C# side) and show up in the normal training log.

Merge and scales:
- `train_merge.delta_add` does `w + (b @ a) * scale` on the GPU in fp32 and copies back (about 200 MB peak per tensor), falling back to the CPU on OOM or no CUDA. `TRAIN_FAST=0` forces CPU.
- `train_scales.py` never merged: it sets the LoRA scaling on the loaded nf4 model. It now generates in batches (`TRAIN_EVAL_BATCH`, 4, left padded) and stops after scale 1.0 when that scores 1.0 with no leaks (that is exactly what `choose_scale` would pick anyway).
- llama.cpp: `llama-quantize` gets a fixed thread count (nproc), convert gets `OMP_NUM_THREADS`. The cinder-host llama.cpp build has `GGML_CUDA=OFF` and no nvcc, so quantize stays on the CPU.

Smoke benchmark on cinder-host (GPU free, services stopped by the usual gate flow):

    cd /srv/cinder/app && . /srv/cinder/train/setup_env.sh
    for fast in 0 1; do TRAIN_FAST=$fast TRAIN_SMOKE=1 /srv/cinder/venv-train/bin/python -I -c "import sys,json;sys.path.insert(0,'.');import train_lora;d=json.load(open('/path/payload.json'));train_lora.train(d['examples'],'/tmp/smoke$fast',sys.argv[1],tools=d['tools'],rules=d['rules'])" /srv/cinder/train/base 2>&1 | grep -E "stage|tokens/s|train total|encoded|checkpointing|peak vram"; done
