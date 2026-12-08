@echo off
cd /d %~dp0
pip install -r requirements.txt
scrapling install
python app.py
