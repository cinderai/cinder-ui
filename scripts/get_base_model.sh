#!/usr/bin/env bash
set -euo pipefail

repo="${1:-Qwen/Qwen3-8B}"
root="${MODELS_DIR:-/srv/cinder/models}"
dest="$root/${repo##*/}"

if command -v huggingface-cli >/dev/null; then
    cli=(huggingface-cli download)
elif command -v hf >/dev/null; then
    cli=(hf download)
else
    echo "no huggingface-cli, install it with: pip install -U 'huggingface_hub[cli]'" >&2
    exit 1
fi

mkdir -p "$dest"
free=$(df -BG --output=avail "$root" | tail -1 | tr -dc 0-9)
if [ "$free" -lt 20 ]; then
    echo "only ${free} GB free under $root, an 8B model needs about 17 GB" >&2
    exit 1
fi

echo "downloading $repo to $dest (run it again if it stops, finished files are skipped)"
for try in 1 2 3; do
    if "${cli[@]}" "$repo" --local-dir "$dest" \
        --include "*.json" "*.safetensors" "tokenizer*" "*.model" "*.txt" "*.jinja"; then
        break
    fi
    [ "$try" = 3 ] && { echo "download kept failing, run this script again to resume" >&2; exit 1; }
    sleep 10
done

if [ ! -f "$dest/config.json" ]; then
    echo "no config.json in $dest, something went wrong" >&2
    exit 1
fi

cat <<DONE

done. add this to cinder.env and restart her:

    TRAIN_BASE_PATH=$dest

it has to be the same model Ollama runs as LOCAL_MODEL (Qwen/Qwen3-8B for qwen3:8b).
for an abliterated chat model, download that exact abliterated repo instead, e.g.
    $0 huihui-ai/Qwen3-8B-abliterated
DONE
