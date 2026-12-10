import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def lora_pairs(adapter):
    from safetensors import safe_open
    pairs = {}
    with safe_open(str(Path(adapter) / "adapter_model.safetensors"), "pt") as f:
        for key in f.keys():
            if ".lora_A." in key:
                name = key.split(".lora_A.")[0]
                pairs.setdefault(name, {})["a"] = key
            elif ".lora_B." in key:
                name = key.split(".lora_B.")[0]
                pairs.setdefault(name, {})["b"] = key
    return pairs


def target_key(name):
    name = name.removeprefix("base_model.model.")
    return name + ".weight"


def delta_add(w, a, b, scale, device=None):
    import torch

    if device is None:
        device = "cuda" if torch.cuda.is_available() and os.environ.get("TRAIN_FAST") != "0" else "cpu"
    if device != "cpu":
        try:
            r = (w.to(device).float() + (b.to(device).float() @ a.to(device).float()) * scale).to(w.dtype).cpu()
            return r
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
    return (w.float() + (b.float() @ a.float()) * scale).to(w.dtype)


def merge(base, adapter, out, scale=1.0):
    import torch
    from safetensors import safe_open
    from safetensors.torch import save_file

    base, adapter, out = Path(base), Path(adapter), Path(out)
    cfg = json.loads((adapter / "adapter_config.json").read_text())
    rank = cfg["r"]
    scale = cfg["lora_alpha"] / (rank ** 0.5 if cfg.get("use_rslora") else rank) * float(scale)
    pairs = {target_key(n): p for n, p in lora_pairs(adapter).items() if "a" in p and "b" in p}
    if not pairs:
        raise SystemExit("no lora weights found in %s" % adapter)
    out.mkdir(parents=True, exist_ok=True)
    for item in base.iterdir():
        if item.suffix != ".safetensors" and item.is_file():
            shutil.copy2(item, out / item.name)
    done = set()
    started = time.time()
    with safe_open(str(adapter / "adapter_model.safetensors"), "pt") as lora:
        for shard in sorted(base.glob("*.safetensors")):
            tensors = {}
            with safe_open(str(shard), "pt") as f:
                for key in f.keys():
                    w = f.get_tensor(key)
                    if key in pairs:
                        a = lora.get_tensor(pairs[key]["a"])
                        b = lora.get_tensor(pairs[key]["b"])
                        w = delta_add(w, a, b, scale)
                        done.add(key)
                    tensors[key] = w.contiguous()
            save_file(tensors, str(out / shard.name), metadata={"format": "pt"})
            del tensors
    print("stage merge took %.0f s" % (time.time() - started), flush=True)
    missing = set(pairs) - done
    if missing:
        raise SystemExit("adapter has %d weights the base doesn't, first: %s" % (len(missing), sorted(missing)[0]))
    return len(done)


def to_gguf(merged, llama_dir, quant, name="cinder.gguf"):
    merged, llama_dir = Path(merged), Path(llama_dir)
    quantize = llama_dir / "build" / "bin" / "llama-quantize"
    convert = llama_dir / "convert_hf_to_gguf.py"
    for need in (quantize, convert):
        if not need.exists():
            raise SystemExit("missing %s, see docs/training.md to build llama.cpp" % need)
    full = merged / "full-f16.gguf"
    final = merged / name
    env = dict(os.environ, PYTHONPATH=str(llama_dir / "gguf-py"))
    threads = str(os.cpu_count() or 4)
    started = time.time()
    subprocess.run([sys.executable, str(convert), str(merged), "--outfile", str(full), "--outtype", "f16"], check=True, env=dict(env, OMP_NUM_THREADS=threads))
    print("stage convert took %.0f s" % (time.time() - started), flush=True)
    for shard in merged.glob("*.safetensors"):
        shard.unlink()
    started = time.time()
    subprocess.run([str(quantize), str(full), str(final), quant.upper(), threads], check=True)
    print("stage quantize took %.0f s" % (time.time() - started), flush=True)
    full.unlink()
    return final


if __name__ == "__main__":
    args = sys.argv[1:]
    scale = 1.0
    if "--scale" in args:
        i = args.index("--scale")
        if i + 1 >= len(args):
            raise SystemExit("--scale takes a number")
        scale = float(args[i + 1])
        args = args[:i] + args[i + 2:]
    gguf = None
    if "--gguf" in args:
        i = args.index("--gguf")
        gguf = args[i + 1:i + 3]
        args = args[:i]
        if len(gguf) != 2:
            raise SystemExit("--gguf takes LLAMA_DIR and QUANT")
    if len(args) != 3:
        raise SystemExit("usage: train_merge.py BASE_DIR ADAPTER_DIR OUT_DIR [--scale S] [--gguf LLAMA_DIR QUANT]")
    print("merged %d weights into %s" % (merge(*args, scale=scale), args[2]), flush=True)
    if gguf:
        print("wrote %s" % to_gguf(args[2], *gguf), flush=True)
