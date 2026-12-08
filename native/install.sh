#!/bin/sh
cd "$(dirname "$0")"
python3 -m pip install -r ../backend/requirements.txt && python3 host.py --install
echo "Done. Fully restart your browser; the backend will start by itself."
