#!/bin/sh
cd "$(dirname "$0")"
pip install -r requirements.txt && scrapling install && python app.py
