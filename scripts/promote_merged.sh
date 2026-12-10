#!/usr/bin/env bash
set -euo pipefail

adapter="${1:?usage: promote_merged.sh ADAPTER_DIR NEW_MODEL_NAME [LIVE_MODEL]}"
name="${2:?usage: promote_merged.sh ADAPTER_DIR NEW_MODEL_NAME [LIVE_MODEL]}"
live="${3:-huihui_ai/qwen3-abliterated:8b}"
base="${TRAIN_BASE_PATH:?set TRAIN_BASE_PATH}"
python="${TRAIN_PYTHON:-python3}"
quant="${TRAIN_QUANT:-q4_K_M}"
scale="${SCALE:-1.0}"
here="$(cd "$(dirname "$0")/.." && pwd)"
merged="$adapter/merged"

"$python" -I "$here/train_merge.py" "$base" "$adapter" "$merged" --scale "$scale"
{
    echo "FROM $merged"
    ollama show "$live" --modelfile | grep -v -e '^#' -e '^FROM ' -e '^ADAPTER '
} > "$adapter/Modelfile"
ollama create "$name" -f "$adapter/Modelfile" -q "$quant"
rm -rf "$merged"
echo "made $name, point LOCAL_MODEL at it or let train_gate promote it"
