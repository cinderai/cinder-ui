#!/bin/bash
set -e
work=/srv/cinder/tmp/avatar
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$work"
cp /srv/cinder/app/services/image_server.py /srv/cinder/app/services/lora.py /srv/cinder/app/services/lazy_model.py "$work/"
cp "$here/avatar_server.py" "$work/"
avail=$(free -m | awk '/^Mem:/{print $7}')
gpu=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -1)
if [ "$avail" -lt 3500 ] || [ "$gpu" -lt 8000 ]; then
    echo "not enough room: ${avail} MB ram, ${gpu} MB vram free"
    exit 1
fi
cd "$work"
setsid nohup sudo systemd-run --scope -p MemoryMax=4500M -p MemorySwapMax=2000M --uid=ned --gid=ned \
    env HF_HOME=/srv/cinder/hf \
    PYTHONPATH=/srv/cinder/app:$work \
    LOOK_FILE=/srv/cinder/app/look.txt \
    IMAGE_LOAD_TIMES=$work/times.json \
    IMAGE_CHECKPOINT=/srv/cinder/checkpoints/animagine-xl-4.0.safetensors \
    PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True \
    /srv/cinder/venv-services/bin/uvicorn avatar_server:app --app-dir "$work" --host 127.0.0.1 --port 7895 \
    > "$work/server.log" 2>&1 < /dev/null &
echo "starting on 127.0.0.1:7895, log $work/server.log"
