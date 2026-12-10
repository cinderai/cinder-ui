#!/bin/sh
set -e
cd /srv/cinder
python3 -m venv venv-services
venv-services/bin/pip install torch --index-url https://download.pytorch.org/whl/cu126
venv-services/bin/pip install -r app/services/requirements-services.txt "av<17" numpy
cp app/services/cinder-whisper.service app/services/cinder-image.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now cinder-whisper cinder-image
