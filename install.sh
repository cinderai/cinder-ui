#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
apt-get install -y ffmpeg libopus0 libsodium23
.venv/bin/pip install -r requirements.txt
