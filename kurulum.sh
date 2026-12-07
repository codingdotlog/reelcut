#!/bin/bash
# ReelCut kurulum — Terminal'de:  bash kurulum.sh
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"

echo "== ReelCut kurulumu =="

if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    [ -x "$b" ] && eval "$("$b" shellenv)"
  done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew yok. Önce şunu Terminal'e yapıştırıp çalıştır, sonra bu betiği tekrar çalıştır:"
  echo '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
  exit 1
fi

echo "▶ ffmpeg ve Python kontrol ediliyor…"
command -v ffmpeg >/dev/null 2>&1 || brew install ffmpeg
# Mac'in kendi Python'u (3.9) eski; Homebrew'dan güncel Python kullanılır
PY="$(brew --prefix)/bin/python3.12"
[ -x "$PY" ] || brew install python@3.12
if [ -x .venv/bin/python3 ] && ! .venv/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  rm -rf .venv          # eski Python ile kurulmuş ortamı yenile
fi

echo "▶ Program kütüphaneleri kuruluyor (birkaç dakika sürebilir)…"
"$PY" -m venv .venv
source .venv/bin/activate
pip install --upgrade pip -q
pip install -q numpy pillow anthropic "opencv-python-headless<5" PySide6-Essentials

chmod +x ReelCut.command reelcut.py reelcut_app.py

# ------------------------------------------------------------ ReelCut.app (Dock'a sabitlenebilir uygulama)
echo "▶ ReelCut uygulaması oluşturuluyor…"
APP="$DIR/ReelCut.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>ReelCut</string>
  <key>CFBundleDisplayName</key><string>ReelCut</string>
  <key>CFBundleIdentifier</key><string>local.reelcut.app</string>
  <key>CFBundleExecutable</key><string>ReelCut</string>
  <key>CFBundleIconFile</key><string>ReelCut</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
cat > "$APP/Contents/MacOS/ReelCut" <<LAUNCH
#!/bin/bash
cd "$DIR" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
[ -f anahtar.env ] && source anahtar.env
exec "$DIR/.venv/bin/python3" "$DIR/reelcut_app.py" >> "\$HOME/Library/Logs/ReelCut.log" 2>&1
LAUNCH
chmod +x "$APP/Contents/MacOS/ReelCut"

# simge (.icns)
if [ -f simge.png ] && command -v iconutil >/dev/null 2>&1; then
  ICONSET="$(mktemp -d)/ReelCut.iconset"
  mkdir -p "$ICONSET"
  for s in 16 32 128 256 512; do
    sips -z $s $s simge.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) simge.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/ReelCut.icns" || true
fi
xattr -dr com.apple.quarantine "$DIR" 2>/dev/null || true
touch "$APP"

# ------------------------------------------------------------ API anahtarı (isteğe bağlı; uygulamadaki Ayarlar'dan da girilir)
if [ ! -f anahtar.env ]; then
  echo
  echo "Yapay zekâ kurgusu için Anthropic API anahtarı gerekiyor (console.anthropic.com > API Keys)."
  echo "Şimdi boş bırakabilirsin; uygulamada sağ üstteki Ayarlar'dan da girebilirsin."
  read -r -p "API anahtarı (sk-ant-..., boş geçmek için Enter): " KEY
  if [ -n "$KEY" ]; then
    echo "export ANTHROPIC_API_KEY=\"$KEY\"" > anahtar.env
    chmod 600 anahtar.env
  fi
fi

echo
echo "✓ Kurulum tamam."
echo "  ReelCut.app bu klasörde oluşturuldu. Çift tıkla; istersen Dock'a sürükleyip sabitle."
echo "  (Bu klasörü başka yere taşırsan kurulumu bir kez daha çalıştır.)"
open -R "$APP" 2>/dev/null || true
