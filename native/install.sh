#!/bin/sh
cd "$(dirname "$0")"
[ -x ../backend/venv/bin/python ] || python3 -m venv ../backend/venv
../backend/venv/bin/python -m pip install --default-timeout 60 --retries 8 -r ../backend/requirements.txt && ../backend/venv/bin/python host.py --install
