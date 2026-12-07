#!/bin/bash
# ReelCut uygulama penceresini açar (ReelCut.app ile aynı şey; kurulumdan sonra ReelCut.app'i kullanabilirsin).
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -f anahtar.env ] && source anahtar.env
if [ -x .venv/bin/python3 ]; then
  exec .venv/bin/python3 reelcut_app.py
else
  osascript -e 'display alert "ReelCut kurulmamış" message "Önce Terminal’de kurulum.sh dosyasını çalıştır (BENIOKU.md’ye bak)."'
fi
