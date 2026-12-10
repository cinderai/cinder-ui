#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
.venv/bin/pip install -r requirements-train.txt
cp cinder-train.service cinder-train.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now cinder-train.timer
