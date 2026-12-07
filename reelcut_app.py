#!/usr/bin/env python3
"""ReelCut — uygulama penceresi.

Asıl işi reelcut.py yapar; bu pencere ayarları toplar, onu çalıştırır, ilerlemeyi ve sonuçları gösterir.
Çalıştırma:  python3 reelcut_app.py
"""

from __future__ import annotations

import json
import os
import platform
import signal
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QStackedWidget, QTextBrowser, QVBoxLayout, QWidget,
)

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import reelcut as R                                           # noqa: E402
from kurgu_tipleri import PLATFORMS, STYLES, default_duration  # noqa: E402

IS_MAC = platform.system() == "Darwin"
CONFIG_DIR = (Path.home() / "Library/Application Support/ReelCut") if IS_MAC else (Path.home() / ".config/reelcut")
STATE_FILE = CONFIG_DIR / "son_ayarlar.json"
TEMPLATES_FILE = CONFIG_DIR / "sablonlar.json"
KEY_FILE = APP_DIR / "anahtar.env"
ACCENT = "#ff6b4a"

MODELS = [("claude-sonnet-5-5", "Claude Sonnet 5.5 — hızlı, önerilen"),
          ("claude-opus-5-5", "Claude Opus 5.5 — en iyi kurgu, daha pahalı")]
PLATFORM_ORDER = ["reel", "tiktok", "shorts", "youtube", "kare"]
PLATFORM_SHORT = {"reel": "Instagram Reels", "tiktok": "TikTok", "shorts": "YouTube Shorts",
                  "youtube": "YouTube", "kare": "Instagram kare"}
FIT_OPTIONS = [("akilli", "Akıllı kırp", "Kişiyi, tabağı ya da ürünü bulup kadrajda tutar"),
               ("orta", "Ortadan kırp", "Görüntünün tam ortasını alır"),
               ("blur", "Bulanık arka plan", "Klibin tamamı görünür, boşluklar bulanık doldurulur")]
FPS_OPTIONS = [("30", "30 fps — standart (önerilen)"), ("60", "60 fps — akıcı (60fps çektiysen)"),
               ("24", "24 fps — sinematik"), ("25", "25 fps"), ("50", "50 fps"),
               ("otomatik", "Kliplerime göre (otomatik)")]

STYLE_SHEET = f"""
* {{ color: #e8e8ea; font-size: 13px; }}
QMainWindow, QDialog {{ background: #131417; }}
#header {{ background: #18191d; border-bottom: 1px solid #26282e; }}
#brand {{ font-size: 22px; font-weight: 700; }}
#tagline, .muted, QLabel[muted="true"] {{ color: #9a9ca3; }}
#sidebar {{ background: #18191d; border: none; border-right: 1px solid #26282e; outline: 0; padding-top: 10px; }}
#sidebar::item {{ padding: 12px 18px; margin: 2px 10px; border-radius: 8px; color: #c9cad0; }}
#sidebar::item:selected {{ background: #26282e; color: #ffffff; }}
#sidebar::item:hover:!selected {{ background: #1f2025; }}
#page {{ background: #131417; }}
#pageTitle {{ font-size: 20px; font-weight: 600; }}
QFrame#card {{ background: #1a1b1f; border: 1px solid #26282e; border-radius: 12px; }}
QLabel#sectionTitle {{ font-size: 14px; font-weight: 600; }}
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextBrowser {{
    background: #101114; border: 1px solid #2c2e35; border-radius: 8px; padding: 6px 8px;
    selection-background-color: {ACCENT}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: #6b6d74; background: #16171a; }}
QSlider::groove:horizontal {{ height: 4px; background: #2c2e35; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #e8e8ea; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; }}
QSlider::handle:horizontal:disabled {{ background: #55575e; }}
QSlider::sub-page:horizontal:disabled {{ background: #3a3c44; }}
QComboBox QAbstractItemView {{ background: #1a1b1f; border: 1px solid #2c2e35; selection-background-color: #2c2e35; }}
QPushButton {{ background: #24262c; border: 1px solid #30323a; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ background: #2c2e35; }}
QPushButton:disabled {{ color: #6b6d74; background: #1c1d21; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: #ffffff; font-weight: 600; padding: 9px 22px; }}
QPushButton#primary:hover {{ background: #ff7f62; }}
QPushButton#primary:disabled {{ background: #5a3a32; color: #c9b5ae; }}
QPushButton#danger {{ background: transparent; border: 1px solid #5a2f2f; color: #ff8a80; }}
QPushButton[seg="true"] {{ background: #1a1b1f; border: 1px solid #2c2e35; border-radius: 8px; padding: 8px 14px; }}
QPushButton[seg="true"]:checked {{ background: #3a2620; border: 1px solid {ACCENT}; color: #ffffff; }}
QFrame#option {{ background: #1a1b1f; border: 1px solid #2c2e35; border-radius: 10px; }}
QFrame#option[checked="true"] {{ background: #2e211d; border: 1px solid {ACCENT}; }}
QFrame#option:hover {{ border-color: #4a4c55; }}
QProgressBar {{ background: #101114; border: 1px solid #2c2e35; border-radius: 6px; height: 12px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QListWidget#clips {{ background: #101114; border: 1px solid #26282e; border-radius: 10px; padding: 8px; }}
QListWidget#clips::item {{ border-radius: 8px; padding: 6px; color: #c9cad0; }}
QListWidget#clips::item:selected {{ background: #26282e; }}
QCheckBox::indicator, QListWidget::indicator {{ width: 15px; height: 15px; border: 1px solid #4a4c55;
    border-radius: 4px; background: #101114; }}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: #34363e; border-radius: 4px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: #454750; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QPushButton#danger:disabled {{ color: #6b6d74; border-color: #2c2e35; }}
QScrollArea {{ border: none; background: transparent; }}
#pill {{ border-radius: 10px; padding: 3px 10px; font-size: 12px; }}
"""


# --------------------------------------------------------------------------- yardımcılar

def read_key() -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    try:
        for line in KEY_FILE.read_text().splitlines():
            if "ANTHROPIC_API_KEY=" in line:
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def write_key(key: str) -> None:
    KEY_FILE.write_text(f'export ANTHROPIC_API_KEY="{key}"\n')
    try:
        KEY_FILE.chmod(0o600)
    except OSError:
        pass


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def reveal(path: Path) -> None:
    if IS_MAC:
        subprocess.Popen(["open", "-R", str(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent if path.is_file() else path)))


def open_path(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def fmt_secs(s: float) -> str:
    s = int(round(s))
    return f"{s // 60} dk {s % 60} sn" if s >= 60 else f"{s} sn"


def label(text: str, *, muted: bool = False, obj: str | None = None, wrap: bool = False) -> QLabel:
    l = QLabel(text)
    if muted:
        l.setProperty("muted", True)
    if obj:
        l.setObjectName(obj)
    l.setWordWrap(wrap)
    return l


def card(title: str | None = None, hint: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(18, 16, 18, 18)
    lay.setSpacing(10)
    if title:
        lay.addWidget(label(title, obj="sectionTitle"))
    if hint:
        lay.addWidget(label(hint, muted=True, wrap=True))
    return f, lay


def segmented(options: list[tuple[str, str]], tips: dict | None = None,
              exclusive: bool = True) -> tuple[QWidget, QButtonGroup]:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    grp = QButtonGroup(w)
    grp.setExclusive(exclusive)
    for key, text in options:
        b = QPushButton(text)
        b.setCheckable(True)
        b.setProperty("seg", True)
        b.setProperty("key", key)
        b.setCursor(Qt.PointingHandCursor)
        if tips and key in tips:
            b.setToolTip(tips[key])
        grp.addButton(b)
        lay.addWidget(b)
    lay.addStretch(1)
    return w, grp


def seg_value(grp: QButtonGroup) -> str:
    b = grp.checkedButton()
    return b.property("key") if b else ""


def seg_values(grp: QButtonGroup) -> list[str]:
    return [b.property("key") for b in grp.buttons() if b.isChecked()]


def seg_set_many(grp: QButtonGroup, keys: list[str]) -> None:
    for b in grp.buttons():
        b.setChecked(b.property("key") in keys)
    if not any(b.isChecked() for b in grp.buttons()) and grp.buttons():
        grp.buttons()[0].setChecked(True)


def seg_set(grp: QButtonGroup, key: str) -> None:
    for b in grp.buttons():
        if b.property("key") == key:
            b.setChecked(True)
            return
    if grp.buttons():
        grp.buttons()[0].setChecked(True)


class OptionCard(QFrame):
    """Başlık + açıklama içeren seçilebilir kart (kurgu tipi için)."""
    clicked = Signal(str)

    def __init__(self, key: str, title: str, desc: str):
        super().__init__()
        self.key = key
        self.setObjectName("option")
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(3)
        t = label(title)
        t.setStyleSheet("font-weight: 600; background: transparent; border: none;")
        d = label(desc, muted=True, wrap=True)
        d.setStyleSheet("font-size: 12px; background: transparent; border: none;")
        lay.addWidget(t)
        lay.addWidget(d)
        self.setMinimumHeight(66)

    def setChecked(self, on: bool) -> None:
        self.setProperty("checked", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):
        self.clicked.emit(self.key)


# --------------------------------------------------------------------------- arka plan işleri

class ThumbLoader(QObject):
    """Klip küçük resimlerini ve bilgilerini arka planda çıkarır."""
    loaded = Signal(int, object, object)   # sıra, QImage, ClipInfo
    finished = Signal()

    def __init__(self, files: list[Path]):
        super().__init__()
        self.files = files
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        for i, p in enumerate(self.files):
            if self._stop:
                break
            c = R.probe(p, f"C{i + 1:02d}")
            img = None
            if c:
                pil = R.grab_frame(c, min(1.0, c.duration / 2), 200)
                pil = pil.convert("RGB")
                data = pil.tobytes()
                img = QImage(data, pil.width, pil.height, pil.width * 3, QImage.Format_RGB888).copy()
            self.loaded.emit(i, img, c)
        self.finished.emit()


class Runner(QObject):
    """reelcut.py'yi alt süreç olarak çalıştırır; satırları ve ilerleme olaylarını sinyalle iletir."""
    line = Signal(str)
    event = Signal(dict)
    done = Signal(int)

    def __init__(self):
        super().__init__()
        self.proc: subprocess.Popen | None = None

    def start(self, cmd: list[str], env: dict) -> None:
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                     start_new_session=True, cwd=str(APP_DIR))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        buf = b""
        assert self.proc and self.proc.stdout
        while True:
            chunk = self.proc.stdout.read1(4096) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(1)
            if not chunk:
                break
            buf += chunk
            while True:
                idx = min([i for i in (buf.find(b"\n"), buf.find(b"\r")) if i >= 0], default=-1)
                if idx < 0:
                    break
                raw, buf = buf[:idx], buf[idx + 1:]
                self._emit(raw.decode("utf-8", "replace"))
        if buf:
            self._emit(buf.decode("utf-8", "replace"))
        self.done.emit(self.proc.wait())

    def _emit(self, text: str):
        text = text.rstrip()
        if not text:
            return
        if text.startswith("@@"):
            try:
                self.event.emit(json.loads(text[2:]))
                return
            except ValueError:
                pass
        self.line.emit(text)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                self.proc.terminate()


# --------------------------------------------------------------------------- pencereler

class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ayarlar")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addWidget(label("Anthropic API anahtarı", obj="sectionTitle"))
        lay.addWidget(label("Yapay zekâ kurgusu için gerekli. console.anthropic.com → API Keys bölümünden "
                            "alınır; kullanım Claude aboneliğinden ayrı, yüklediğin krediden düşer.",
                            muted=True, wrap=True))
        row = QHBoxLayout()
        self.key = QLineEdit(read_key())
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("sk-ant-…")
        show = QPushButton("Göster")
        show.setCheckable(True)
        show.toggled.connect(lambda on: self.key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        row.addWidget(self.key, 1)
        row.addWidget(show)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        test = QPushButton("Anahtarı test et")
        test.clicked.connect(self.test_key)
        get = QPushButton("Anahtar nasıl alınır?")
        get.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://console.anthropic.com/settings/keys")))
        self.result = label("", muted=True, wrap=True)
        row2.addWidget(test)
        row2.addWidget(get)
        row2.addStretch(1)
        lay.addLayout(row2)
        lay.addWidget(self.result)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Kaydet")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addSpacing(6)
        lay.addWidget(bb)

    def test_key(self):
        key = self.key.text().strip()
        if not key:
            self.result.setText("Önce bir anahtar yaz.")
            return
        self.result.setText("Kontrol ediliyor…")
        QApplication.processEvents()
        try:
            import anthropic
            anthropic.Anthropic(api_key=key).models.list(limit=1)
            self.result.setText("✓ Anahtar çalışıyor.")
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "401" in msg or "authentication" in msg.lower():
                msg = "Anahtar geçersiz."
            self.result.setText(f"✗ {msg[:200]}")

    def save(self):
        key = self.key.text().strip()
        if key:
            write_key(key)
            os.environ["ANTHROPIC_API_KEY"] = key
        self.accept()


class ResultCard(QFrame):
    def __init__(self, win: "MainWindow", info: dict):
        super().__init__()
        self.setObjectName("card")
        self.win = win
        self.info = info
        d = Path(info["dir"])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(18)
        cover = next((p for p in (d / "kapak/kapak_1_yazili.jpg", d / "kapak/kapak_1.jpg") if p.exists()), None)
        img = QLabel()
        img.setFixedSize(QSize(150, 150 * 16 // 9) if info.get("vertical", True) else QSize(240, 135))
        img.setAlignment(Qt.AlignCenter)
        img.setStyleSheet("background: #101114; border-radius: 8px;")
        if cover:
            pm = QPixmap(str(cover)).scaled(img.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            img.setPixmap(pm)
        lay.addWidget(img, 0, Qt.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(6)
        parts = []
        if info.get("job"):
            parts.append(info["job"])
        if info.get("platform"):
            parts.append(PLATFORM_SHORT.get(info["platform"], info["platform"]))
        if info.get("key"):
            parts.append(f"{info['key']} · {info['label']}")
        title = " · ".join(parts) or "Kurgu"
        right.addWidget(label(title, obj="pageTitle"))
        right.addWidget(label(f"{info.get('sure', 0):.1f} sn · {info.get('parca', 0)} parça · {d.name}/", muted=True))
        if info.get("hikaye"):
            st = label(info["hikaye"], wrap=True)
            st.setStyleSheet("color: #c9cad0;")
            right.addWidget(st)
        right.addStretch(1)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        video = Path(info["video"]) if info.get("video") else None
        b_play = QPushButton("▶  Oynat")
        b_play.setObjectName("primary")
        b_play.setEnabled(bool(video and video.exists()))
        b_play.clicked.connect(lambda: open_path(video))
        b_find = QPushButton("Finder'da göster" if IS_MAC else "Klasörü aç")
        b_find.clicked.connect(lambda: reveal(video if video and video.exists() else d))
        b_rep = QPushButton("Raporu oku")
        b_rep.clicked.connect(lambda: win.show_report(d / "rapor.md"))
        b_cov = QPushButton("Kapaklar")
        b_cov.clicked.connect(lambda: open_path(d / "kapak"))
        b_ed = QPushButton("Düzenle")
        b_ed.setToolTip("Sırayı, kesim noktalarını, çekimleri, hızı, geçişleri ve kadrajı görsel olarak düzenle")
        b_ed.clicked.connect(lambda: win.open_editor(d / "plan.json"))
        b_auto = QPushButton("Otomatik iyileştir")
        b_auto.setToolTip("Kurguya ritim, sıra ve geçiş kurallarını uygular: durağan çekimleri kısaltır ve hafif "
                          "yakınlaştırır, yavaş kaydırmaları hızlandırır, benzer çekimleri ayırır, gündüz/gece "
                          "sıçramasını düzeltir, geçişleri sadeleştirir. Yapay zekâ tekrar çağrılmaz (ücretsiz).")
        b_auto.clicked.connect(lambda: win.rerender(d / "plan.json", ["--cila"]))
        b_re = QPushButton("Yeniden üret")
        b_re.setToolTip("plan.json'u düzenlediysen videoyu, Resolve dosyasını ve kapakları yeniden üretir "
                        "(yapay zekâ tekrar çağrılmaz)")
        b_re.clicked.connect(lambda: win.rerender(d / "plan.json"))
        for b in (b_play, b_ed, b_auto, b_find, b_rep, b_cov, b_re):
            btns.addWidget(b)
        btns.addStretch(1)
        right.addLayout(btns)
        lay.addLayout(right, 1)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ReelCut")
        self.resize(1220, 820)
        self.setMinimumSize(1040, 720)
        self.setAcceptDrops(True)
        self.state = load_json(STATE_FILE, {})
        self.templates = load_json(TEMPLATES_FILE, {})
        self.clip_infos: dict[str, object] = {}
        self.thumbs: dict[str, QPixmap] = {}
        self.compare_path: Path | None = None
        self.thread: QThread | None = None
        self.loader: ThumbLoader | None = None
        self.runner: Runner | None = None
        self.n_versions = 1
        self.version_idx = 0
        self.render_only = False
        self.manual_duration = False
        self.results: list[dict] = []
        self.queue: list[dict] = self.state.get("kuyruk", [])
        for j in self.queue:
            if j.get("status") == "çalışıyor":
                j["status"] = "bekliyor"
        self.queue_running = False
        self.current: dict | None = None
        self.n_platforms = 1
        self.platform_idx = 0
        self.platform_name = ""

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._header())
        body = QHBoxLayout()
        body.setSpacing(0)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(220)
        for t in ("1   Klipler", "2   Kurgu", "3   Görüntü ve çıktı", "4   Kuyruk", "5   Sonuçlar"):
            self.sidebar.addItem(QListWidgetItem(t))
        self.pages = QStackedWidget()
        self.pages.setObjectName("page")
        self.pages.addWidget(self._page_clips())
        self.pages.addWidget(self._page_edit())
        self.pages.addWidget(self._page_output())
        self.pages.addWidget(self._page_queue())
        self.pages.addWidget(self._page_results())
        self.sidebar.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.sidebar.setCurrentRow(0)
        body.addWidget(self.sidebar)
        body.addWidget(self.pages, 1)
        root.addLayout(body, 1)
        root.addWidget(self._footer())
        self.setCentralWidget(central)
        self.apply_state(self.state)
        self.refresh_key_status()
        if self.state.get("folder") and Path(self.state["folder"]).is_dir():
            QTimer.singleShot(200, lambda: self.set_folder(Path(self.state["folder"])))

    # ----------------------------------------------------------------- yerleşim
    def _header(self) -> QWidget:
        h = QFrame()
        h.setObjectName("header")
        lay = QHBoxLayout(h)
        lay.setContentsMargins(22, 14, 22, 14)
        box = QVBoxLayout()
        box.setSpacing(0)
        box.addWidget(label("ReelCut", obj="brand"))
        box.addWidget(label("Kısa kliplerden otomatik Reels, TikTok ve YouTube kurgusu", obj="tagline"))
        lay.addLayout(box)
        lay.addStretch(1)
        self.key_pill = QLabel()
        self.key_pill.setObjectName("pill")
        lay.addWidget(self.key_pill)
        b = QPushButton("Ayarlar")
        b.clicked.connect(self.open_settings)
        lay.addWidget(b)
        return h

    def _page_wrap(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        outer = QScrollArea()
        outer.setWidgetResizable(True)
        inner = QWidget()
        inner.setObjectName("page")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(14)
        lay.addWidget(label(title, obj="pageTitle"))
        lay.addWidget(label(subtitle, muted=True, wrap=True))
        outer.setWidget(inner)
        return outer, lay

    def _page_clips(self) -> QWidget:
        page, lay = self._page_wrap("Klipler", "Kliplerin olduğu klasörü seç ya da klasörü bu pencereye sürükle. "
                                               "İşaretini kaldırdığın klipler kurguya girmez; kliplerine hiç dokunulmaz.")
        row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_edit.setReadOnly(True)
        self.folder_edit.setPlaceholderText("Henüz klasör seçilmedi")
        pick = QPushButton("Klasör seç…")
        pick.setObjectName("primary")
        pick.clicked.connect(self.pick_folder)
        row.addWidget(self.folder_edit, 1)
        row.addWidget(pick)
        lay.addLayout(row)
        info_row = QHBoxLayout()
        self.clip_info = label("", muted=True)
        b_all = QPushButton("Tümünü seç")
        b_all.clicked.connect(lambda: self.check_all(True))
        b_none = QPushButton("Hiçbirini seçme")
        b_none.clicked.connect(lambda: self.check_all(False))
        info_row.addWidget(self.clip_info, 1)
        info_row.addWidget(b_all)
        info_row.addWidget(b_none)
        lay.addLayout(info_row)
        self.one_take = QCheckBox("Aynı sahneyi birkaç kez çektiysem sadece en iyi çekimi kullan")
        self.one_take.setToolTip("Program art arda çekilmiş, birbirine çok benzeyen klipleri aynı sahne sayar ve "
                                 "her sahneden en net / en iyi ışıklı çekimi seçer. Rapor hangi çekimin "
                                 "kullanıldığını gösterir.")
        lay.addWidget(self.one_take)
        self.clip_list = QListWidget()
        self.clip_list.setObjectName("clips")
        self.clip_list.setViewMode(QListWidget.IconMode)
        self.clip_list.setIconSize(QSize(150, 150))
        self.clip_list.setGridSize(QSize(176, 214))
        self.clip_list.setResizeMode(QListWidget.Adjust)
        self.clip_list.setMovement(QListWidget.Static)
        self.clip_list.setSpacing(6)
        self.clip_list.setWordWrap(True)
        self.clip_list.setMinimumHeight(420)
        self.clip_list.itemChanged.connect(self.on_clip_toggled)
        self.clip_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.clip_list.customContextMenuRequested.connect(self.clip_menu)
        self.clip_list.itemDoubleClicked.connect(lambda it: self.set_opening(it.data(Qt.UserRole)))
        lay.addWidget(self.clip_list, 1)
        self.opening_lbl = label("İpucu: bir klibe sağ tıklayıp (ya da çift tıklayıp) “Açılış videosu yap” dersen "
                                 "video onunla başlar.", muted=True, wrap=True)
        lay.addWidget(self.opening_lbl)
        return page

    # ----------------------------------------------------------------- açılış videosu
    def current_opening(self) -> str:
        return self.state.get("acilis", {}).get(self.folder_edit.text(), "")

    def set_opening(self, name: str):
        folder = self.folder_edit.text()
        if not folder:
            return
        ac = dict(self.state.get("acilis", {}))
        ac[folder] = "" if ac.get(folder) == name else name        # aynı klip tekrar seçilirse kaldırılır
        self.state["acilis"] = ac
        for i in range(self.clip_list.count()):
            it = self.clip_list.item(i)
            if it.data(Qt.UserRole) == ac[folder] and it.checkState() != Qt.Checked:
                self.clip_list.blockSignals(True)
                it.setCheckState(Qt.Checked)                       # açılış kurgu dışında olamaz
                self.clip_list.blockSignals(False)
            self.paint_item(it)
        self.update_clip_info()
        self.save_state()

    def clip_menu(self, pos):
        it = self.clip_list.itemAt(pos)
        if not it:
            return
        name = it.data(Qt.UserRole)
        m = QMenu(self)
        is_open = self.current_opening() == name
        a_open = m.addAction("Açılışı kaldır" if is_open else "Açılış videosu yap")
        a_tog = m.addAction("Kurguya al" if it.checkState() != Qt.Checked else "Kurgu dışı bırak")
        act = m.exec(self.clip_list.viewport().mapToGlobal(pos))
        if act == a_open:
            self.set_opening(name)
        elif act == a_tog:
            it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked else Qt.Checked)
            if it.checkState() != Qt.Checked and is_open:
                self.set_opening(name)                              # dışarı alınan klip açılış olamaz

    def _page_edit(self) -> QWidget:
        page, lay = self._page_wrap("Kurgu", "Nereye yükleyeceğini ve ne tür bir video olduğunu seç. "
                                             "Kısa açıklama kurguyu en çok etkileyen ayardır.")
        # şablonlar
        trow = QHBoxLayout()
        trow.addWidget(label("Şablon"))
        self.tpl_combo = QComboBox()
        self.tpl_combo.setMinimumWidth(260)
        self.tpl_combo.activated.connect(self.load_template)
        b_save = QPushButton("Farklı kaydet…")
        b_save.clicked.connect(self.save_template)
        b_del = QPushButton("Sil")
        b_del.clicked.connect(self.delete_template)
        trow.addWidget(self.tpl_combo)
        trow.addWidget(b_save)
        trow.addWidget(b_del)
        trow.addStretch(1)
        lay.addLayout(trow)
        self.refresh_templates()

        c, cl = card("Platform", "Kadrajı, temposu ve varsayılan süreyi belirler. Birden çok platform "
                                 "seçebilirsin: klipler bir kez analiz edilir, her platform kendi temposuyla "
                                 "ayrı kurgulanır.")
        w, self.g_platform = segmented([(k, PLATFORM_SHORT[k]) for k in PLATFORM_ORDER],
                                       {k: PLATFORMS[k]["label"] for k in PLATFORM_ORDER}, exclusive=False)
        self.g_platform.buttonClicked.connect(self._platform_clicked)
        cl.addWidget(w)
        self.platform_hint = label("", muted=True, wrap=True)
        cl.addWidget(self.platform_hint)
        self.k4 = QCheckBox("YouTube'u 4K üret (kaynak klipler 4K ise önerilir)")
        cl.addWidget(self.k4)
        lay.addWidget(c)

        c, cl = card("Kurgu tipi", "Hikâye yapısını, açılışı ve geçişleri belirler.")
        grid = QGridLayout()
        grid.setSpacing(10)
        self.style_cards: dict[str, OptionCard] = {}
        for i, (k, v) in enumerate(STYLES.items()):
            oc = OptionCard(k, v["label"].split(" (")[0], v.get("short", ""))
            oc.clicked.connect(self.set_style)
            self.style_cards[k] = oc
            grid.addWidget(oc, i // 3, i % 3)
        cl.addLayout(grid)
        lay.addWidget(c)

        c, cl = card("Süre ve açıklama")
        r = QHBoxLayout()
        r.addWidget(label("Hedef süre"))
        self.duration = QSpinBox()
        self.duration.setRange(5, 600)
        self.duration.setSuffix(" sn")
        self.duration.valueChanged.connect(self._duration_edited)
        r.addWidget(self.duration)
        self.dur_hint = label("", muted=True)
        r.addWidget(self.dur_hint)
        r.addStretch(1)
        cl.addLayout(r)
        self.brief = QPlainTextEdit()
        self.brief.setPlaceholderText("Ne anlatsın? Örnek: Kadıköy kafemiz, sıcak atmosfer, latte art ile açılsın, "
                                      "logoyla bitsin.")
        self.brief.setFixedHeight(84)
        cl.addWidget(self.brief)
        lay.addWidget(c)

        c, cl = card("Alternatif kurgular", "Aynı kliplerden birden çok farklı kurgu üretir: A klasik, "
                                            "B farklı giriş ve daha dinamik, C farklı hikâye.")
        w, self.g_alt = segmented([("1", "1 kurgu"), ("2", "2 kurgu"), ("3", "3 kurgu")])
        cl.addWidget(w)
        lay.addWidget(c)

        c, cl = card("Yapay zekâ")
        self.use_ai = QCheckBox("Kurguyu yapay zekâ (Claude) planlasın")
        cl.addWidget(self.use_ai)
        self.ai_hint = label("", muted=True, wrap=True)
        cl.addWidget(self.ai_hint)
        mr = QHBoxLayout()
        mr.addWidget(label("Model"))
        self.model = QComboBox()
        for k, t in MODELS:
            self.model.addItem(t, k)
        mr.addWidget(self.model)
        mr.addStretch(1)
        cl.addLayout(mr)
        lay.addWidget(c)
        lay.addStretch(1)
        return page

    def _page_output(self) -> QWidget:
        page, lay = self._page_wrap("Görüntü ve çıktı", "Kadraja uymayan kliplerin nasıl yerleşeceği ve "
                                                        "videonun kalitesi.")
        c, cl = card("Formata uymayan klipler", "Örneğin Reels'te yatay çekimler, YouTube'da dikey çekimler.")
        w, self.g_fit = segmented([(k, t) for k, t, _ in FIT_OPTIONS], {k: d for k, _, d in FIT_OPTIONS})
        self.g_fit.buttonClicked.connect(lambda _: self.fit_hint.setText(self._fit_text()))
        cl.addWidget(w)
        self.fit_hint = label("", muted=True)
        cl.addWidget(self.fit_hint)
        lay.addWidget(c)

        c, cl = card("Video ayarları")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        self.fps = QComboBox()
        for k, t in FPS_OPTIONS:
            self.fps.addItem(t, k)
        self.quality = QComboBox()
        for k, v in R.QUALITIES.items():
            self.quality.addItem(v["label"], k)
        self.codec = QComboBox()
        for k, v in R.CODECS.items():
            self.codec.addItem(v["label"], k)
        self.hw = QCheckBox("Mac donanım hızlandırması (çok daha hızlı, dosya biraz büyük)")
        for i, (t, wdg) in enumerate((("Kare hızı", self.fps), ("Kalite", self.quality), ("Codec", self.codec))):
            grid.addWidget(label(t), i, 0)
            grid.addWidget(wdg, i, 1)
        grid.setColumnStretch(2, 1)
        cl.addLayout(grid)
        cl.addWidget(self.hw)
        self.ambient = QCheckBox("Ortam sesini koru (kliplerin kendi sesi, geçişlerde yumuşak; müziği sonra üstüne eklersin)")
        self.ambient.setChecked(True)
        cl.addWidget(self.ambient)
        self.loop = QCheckBox("Döngü sonu (son çekim ilk kareye erir; Instagram başa sardığında atlama olmaz)")
        self.loop.setToolTip("İşaretlersen uygulanır. Kapanış kartıyla birlikte kullanılamaz; açıksa kart eklenmez.")
        cl.addWidget(self.loop)
        lay.addWidget(c)

        c, cl = card("Marka: logo ve kapanış kartı", "Mekân ve ürün videoları için. Logo videonun köşesinde "
                     "durur (Instagram/TikTok arayüzüne denk gelmeyecek yerde); kapanış kartı sona yumuşak geçişle "
                     "eklenir. Şablona kaydedersen her müşterin için hazır olur.")
        r = QHBoxLayout()
        self.logo_prev = QLabel()
        self.logo_prev.setFixedSize(44, 44)
        self.logo_prev.setAlignment(Qt.AlignCenter)
        self.logo_prev.setStyleSheet("background: #101114; border: 1px solid #2c2e35; border-radius: 8px;")
        self.logo_edit = QLineEdit()
        self.logo_edit.setPlaceholderText("Logo yok (şeffaf PNG önerilir)")
        self.logo_edit.textChanged.connect(self._logo_preview)
        b_logo = QPushButton("Logo seç…")
        b_logo.clicked.connect(self.pick_logo)
        b_nologo = QPushButton("Kaldır")
        b_nologo.clicked.connect(lambda: self.logo_edit.setText(""))
        r.addWidget(self.logo_prev)
        r.addWidget(self.logo_edit, 1)
        r.addWidget(b_logo)
        r.addWidget(b_nologo)
        cl.addLayout(r)
        r = QHBoxLayout()
        r.addWidget(label("Konum"))
        self.logo_pos = QComboBox()
        for k, t in (("sag-ust", "Sağ üst"), ("sol-ust", "Sol üst"), ("sag-alt", "Sağ alt"), ("sol-alt", "Sol alt")):
            self.logo_pos.addItem(t, k)
        r.addWidget(self.logo_pos)
        r.addSpacing(14)
        r.addWidget(label("Boyut"))
        self.logo_size = QSpinBox()
        self.logo_size.setRange(5, 35)
        self.logo_size.setSuffix(" %")
        self.logo_size.setToolTip("Logonun genişliği, video genişliğinin yüzdesi")
        r.addWidget(self.logo_size)
        r.addStretch(1)
        cl.addLayout(r)
        self.end_on = QCheckBox("Sona kapanış kartı ekle (logo + başlık + alt satır, bulanık son kare üzerinde)")
        cl.addWidget(self.end_on)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        self.end_title = QLineEdit()
        self.end_title.setPlaceholderText("Kafe Moda")
        self.end_sub = QLineEdit()
        self.end_sub.setPlaceholderText("Moda Cad. 12, Kadıköy · @kafemoda")
        from PySide6.QtWidgets import QDoubleSpinBox
        self.end_dur = QDoubleSpinBox()
        self.end_dur.setRange(1.5, 6.0)
        self.end_dur.setSingleStep(0.5)
        self.end_dur.setSuffix(" sn")
        g.addWidget(label("Başlık"), 0, 0)
        g.addWidget(self.end_title, 0, 1)
        g.addWidget(label("Alt satır"), 1, 0)
        g.addWidget(self.end_sub, 1, 1)
        g.addWidget(label("Süre"), 2, 0)
        g.addWidget(self.end_dur, 2, 1, Qt.AlignLeft)
        g.setColumnStretch(1, 1)
        cl.addLayout(g)
        for wdg in (self.end_title, self.end_sub, self.end_dur):
            self.end_on.toggled.connect(wdg.setEnabled)
        lay.addWidget(c)

        c, cl = card("Çıktı klasörü", "Boş bırakırsan klip klasörünün içinde ReelCut_<platform>_<tip> "
                                      "klasörüne yazılır.")
        r = QHBoxLayout()
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("Otomatik")
        b = QPushButton("Seç…")
        b.clicked.connect(self.pick_out)
        r.addWidget(self.out_edit, 1)
        r.addWidget(b)
        cl.addLayout(r)
        lay.addWidget(c)
        lay.addStretch(1)
        return page

    def _page_queue(self) -> QWidget:
        page, lay = self._page_wrap("Kuyruk", "Birden çok klasörü (müşteri, gün…) kendi ayarlarıyla sıraya koy, "
                                              "kuyruğu başlatıp bırak; işler sırayla yapılır. Bir iş eklemek için "
                                              "klasörü ve ayarları seçip alttaki “Kuyruğa ekle”ye bas.")
        self.queue_list = QListWidget()
        self.queue_list.setObjectName("clips")
        self.queue_list.setMinimumHeight(360)
        self.queue_list.setStyleSheet("QListWidget::item { padding: 10px; }")
        lay.addWidget(self.queue_list, 1)
        r = QHBoxLayout()
        b_rm = QPushButton("Seçiliyi kaldır")
        b_rm.clicked.connect(self.remove_job)
        b_clr = QPushButton("Bitenleri temizle")
        b_clr.clicked.connect(self.clear_finished_jobs)
        b_up = QPushButton("Yukarı")
        b_up.clicked.connect(lambda: self.move_job(-1))
        b_dn = QPushButton("Aşağı")
        b_dn.clicked.connect(lambda: self.move_job(1))
        self.b_queue = QPushButton("Kuyruğu başlat")
        self.b_queue.setObjectName("primary")
        self.b_queue.clicked.connect(self.start_queue)
        for b in (b_rm, b_clr, b_up, b_dn):
            r.addWidget(b)
        r.addStretch(1)
        r.addWidget(self.b_queue)
        lay.addLayout(r)
        self.refresh_queue()
        return page

    def refresh_queue(self):
        icons = {"bekliyor": "○", "çalışıyor": "▶", "bitti": "✓", "hata": "✗", "durduruldu": "■"}
        sel = self.queue_list.currentRow()
        self.queue_list.clear()
        for i, j in enumerate(self.queue, 1):
            it = QListWidgetItem(f"{icons.get(j['status'], '○')}  {i}.  {self.job_label(j)}    — {j['status']}")
            if j["status"] == "bitti":
                it.setForeground(QColor("#6fd3a8"))
            elif j["status"] in ("hata", "durduruldu"):
                it.setForeground(QColor("#ff8a80"))
            elif j["status"] == "çalışıyor":
                it.setForeground(QColor(ACCENT))
            self.queue_list.addItem(it)
        if 0 <= sel < self.queue_list.count():
            self.queue_list.setCurrentRow(sel)
        n_wait = sum(1 for j in self.queue if j["status"] == "bekliyor")
        if hasattr(self, "sidebar"):
            self.sidebar.item(3).setText(f"4   Kuyruk" + (f"  ({n_wait})" if n_wait else ""))
        if hasattr(self, "b_queue"):
            self.b_queue.setEnabled(n_wait > 0 and self.runner is None)

    def add_to_queue(self):
        job = self.current_job()
        if not job:
            return
        self.queue.append(job)
        self.save_state()
        self.refresh_queue()
        self.set_status(f"Kuyruğa eklendi: {self.job_label(job)}")

    def remove_job(self):
        i = self.queue_list.currentRow()
        if 0 <= i < len(self.queue) and self.queue[i]["status"] != "çalışıyor":
            self.queue.pop(i)
            self.save_state()
            self.refresh_queue()

    def clear_finished_jobs(self):
        self.queue = [j for j in self.queue if j["status"] in ("bekliyor", "çalışıyor")]
        self.save_state()
        self.refresh_queue()

    def move_job(self, d: int):
        i = self.queue_list.currentRow()
        k = i + d
        if 0 <= i < len(self.queue) and 0 <= k < len(self.queue):
            self.queue[i], self.queue[k] = self.queue[k], self.queue[i]
            self.refresh_queue()
            self.queue_list.setCurrentRow(k)
            self.save_state()

    def start_queue(self):
        if self.runner:
            return
        if not any(j["status"] == "bekliyor" for j in self.queue):
            QMessageBox.information(self, "Kuyruk boş", "Kuyrukta bekleyen iş yok.")
            return
        self.queue_running = True
        self.clear_results()
        self.run_next_job()

    def run_next_job(self):
        nxt = next((j for j in self.queue if j["status"] == "bekliyor"), None)
        if nxt is None:
            self.queue_running = False
            self.current = None
            done = sum(1 for j in self.queue if j["status"] == "bitti")
            bad = sum(1 for j in self.queue if j["status"] in ("hata", "durduruldu"))
            self.set_status(f"✓ Kuyruk bitti: {done} iş tamam" + (f", {bad} iş yapılamadı" if bad else ""))
            self.set_progress(1)
            self.refresh_queue()
            self.sidebar.setCurrentRow(4)
            QApplication.beep()
            return
        if not self.check_orphan(nxt["folder"]):
            self.queue_running = False
            self.set_status("Kuyruk bekletildi: klasörde arkada çalışan bir iş var")
            return
        nxt["status"] = "çalışıyor"
        self.current = nxt
        self.refresh_queue()
        self._prepare_counts(nxt["st"])
        self.render_only = False
        self._launch(self.build_cmd(nxt))

    def _page_results(self) -> QWidget:
        page, lay = self._page_wrap("Sonuçlar", "Her kurgu kapağı, videosu, Resolve dosyası ve raporuyla burada.")
        row = QHBoxLayout()
        b = QPushButton("Önceki bir sonucu aç…")
        b.clicked.connect(self.open_previous)
        self.b_compare = QPushButton("Karşılaştırmayı oku")
        self.b_compare.setVisible(False)
        self.b_compare.clicked.connect(lambda: self.compare_path and self.show_report(self.compare_path))
        row.addWidget(b)
        row.addWidget(self.b_compare)
        row.addStretch(1)
        lay.addLayout(row)
        self.results_box = QVBoxLayout()
        self.results_box.setSpacing(12)
        self.empty_results = label("Henüz sonuç yok. Klipleri ve ayarları seçip “Kurguyu başlat”a bas.", muted=True)
        self.results_box.addWidget(self.empty_results)
        lay.addLayout(self.results_box)
        lay.addStretch(1)
        return page

    def _footer(self) -> QWidget:
        f = QFrame()
        f.setObjectName("header")
        lay = QVBoxLayout(f)
        lay.setContentsMargins(22, 12, 22, 12)
        lay.setSpacing(8)
        r = QHBoxLayout()
        self.status = label("Hazır")
        self.status.setMinimumWidth(320)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFixedHeight(12)
        self.b_log = QPushButton("Kayıt")
        self.b_log.setCheckable(True)
        self.b_stop = QPushButton("Durdur")
        self.b_stop.setObjectName("danger")
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(self.stop)
        self.b_add = QPushButton("Kuyruğa ekle")
        self.b_add.setToolTip("Şu anki klasörü ve ayarları kuyruğa ekler")
        self.b_add.clicked.connect(self.add_to_queue)
        self.b_start = QPushButton("Kurguyu başlat")
        self.b_start.setObjectName("primary")
        self.b_start.clicked.connect(self.start)
        r.addWidget(self.status)
        r.addWidget(self.progress, 1)
        r.addWidget(self.b_log)
        r.addWidget(self.b_stop)
        r.addWidget(self.b_add)
        r.addWidget(self.b_start)
        lay.addLayout(r)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(150)
        self.log.setVisible(False)
        self.log.setFont(QFont("Menlo" if IS_MAC else "Monospace", 11))
        self.b_log.toggled.connect(self.log.setVisible)
        lay.addWidget(self.log)
        return f

    # ----------------------------------------------------------------- durum
    def collect(self) -> dict:
        return {
            "platforms": self.platforms, "platform": self.platforms[0], "k4": self.k4.isChecked(),
            "tip": self.current_style, "duration": self.duration.value(), "manual_duration": self.manual_duration,
            "brief": self.brief.toPlainText().strip(), "alternatif": seg_value(self.g_alt),
            "use_ai": self.use_ai.isChecked(), "model": self.model.currentData(),
            "fit": seg_value(self.g_fit), "fps": self.fps.currentData(), "kalite": self.quality.currentData(),
            "codec": self.codec.currentData(), "hw": self.hw.isChecked(), "ses": self.ambient.isChecked(),
            "dongu": self.loop.isChecked(),
            "tek_cekim": self.one_take.isChecked(),
            "logo": self.logo_edit.text().strip(), "logo_konum": self.logo_pos.currentData(),
            "logo_boyut": self.logo_size.value(), "kapanis_on": self.end_on.isChecked(),
            "kapanis_baslik": self.end_title.text().strip(), "kapanis_alt": self.end_sub.text().strip(),
            "kapanis_sure": self.end_dur.value(),
        }

    def apply_state(self, st: dict) -> None:
        seg_set_many(self.g_platform, st.get("platforms") or [st.get("platform", "reel")])
        self.k4.setChecked(st.get("k4", False))
        self.set_style(st.get("tip", "otomatik"), update_duration=False)
        self.brief.setPlainText(st.get("brief", ""))
        seg_set(self.g_alt, str(st.get("alternatif", "1")))
        self.use_ai.setChecked(st.get("use_ai", True))
        i = self.model.findData(st.get("model", MODELS[0][0]))
        self.model.setCurrentIndex(max(0, i))
        seg_set(self.g_fit, st.get("fit", PLATFORMS[self.platforms[0]]["fit"]))
        for combo, key, default in ((self.fps, "fps", "30"), (self.quality, "kalite", "yuksek"),
                                    (self.codec, "codec", "h264")):
            combo.setCurrentIndex(max(0, combo.findData(st.get(key, default))))
        self.hw.setChecked(st.get("hw", IS_MAC))
        self.ambient.setChecked(st.get("ses", True))
        self.loop.setChecked(st.get("dongu", False))
        self.one_take.setChecked(st.get("tek_cekim", True))
        self.logo_edit.setText(st.get("logo", ""))
        self.logo_pos.setCurrentIndex(max(0, self.logo_pos.findData(st.get("logo_konum", "sag-ust"))))
        self.logo_size.setValue(int(st.get("logo_boyut", 14)))
        self.end_on.setChecked(bool(st.get("kapanis_on", False)))
        self.end_title.setText(st.get("kapanis_baslik", ""))
        self.end_sub.setText(st.get("kapanis_alt", ""))
        self.end_dur.setValue(float(st.get("kapanis_sure", 2.5)))
        for wdg in (self.end_title, self.end_sub, self.end_dur):
            wdg.setEnabled(self.end_on.isChecked())
        self.hw.setVisible(IS_MAC)
        self.manual_duration = bool(st.get("manual_duration"))
        if self.manual_duration and st.get("duration"):
            self.duration.blockSignals(True)
            self.duration.setValue(int(st["duration"]))
            self.duration.blockSignals(False)
        self.on_platform_change(reset_fit=False)

    def refresh_key_status(self):
        has = bool(read_key())
        if has:
            self.key_pill.setText("●  Yapay zekâ hazır")
            self.key_pill.setStyleSheet("background: #16302a; color: #6fd3a8;")
            self.ai_hint.setText("Claude klipleri görüp hikâyeyi, girişi, kesimleri ve kapağı planlar.")
        else:
            self.key_pill.setText("●  API anahtarı yok")
            self.key_pill.setStyleSheet("background: #3a2c14; color: #f2c46d;")
            self.ai_hint.setText("API anahtarı girilmedi: kurgu yapay zekâsız, sadece netlik/hareket/çekim sırasına "
                                 "göre yapılır. Anahtarı sağ üstteki Ayarlar'dan girebilirsin.")
        self.use_ai.setEnabled(has)
        if not has:
            self.use_ai.setChecked(False)

    # ----------------------------------------------------------------- olaylar: kurgu
    @property
    def current_style(self) -> str:
        return getattr(self, "_style", "otomatik")

    def set_style(self, key: str, update_duration: bool = True) -> None:
        self._style = key
        for k, oc in self.style_cards.items():
            oc.setChecked(k == key)
        if update_duration:
            self.update_duration_hint()

    def _platform_clicked(self, btn):
        if not seg_values(self.g_platform):          # en az bir platform seçili kalsın
            btn.setChecked(True)
        self.on_platform_change()

    @property
    def platforms(self) -> list[str]:
        return [k for k in PLATFORM_ORDER if k in seg_values(self.g_platform)] or ["reel"]

    def on_platform_change(self, reset_fit: bool = True):
        ps = self.platforms
        multi = len(ps) > 1
        if not multi and reset_fit:
            seg_set(self.g_fit, PLATFORMS[ps[0]]["fit"])
        self.fit_hint.setText(self._fit_text())
        self.platform_hint.setText(
            ("Çıkacak videolar: " + " · ".join(f"{PLATFORM_SHORT[p]} {self._auto_dur(p)} sn" for p in ps))
            if multi else "")
        self.platform_hint.setVisible(multi)
        self.duration.setEnabled(not multi)
        self.update_duration_hint()

    def _duration_edited(self, _v):
        self.manual_duration = True
        self.dur_hint.setText("elle ayarlandı · ")
        self.dur_hint.setText(f"elle ayarlandı (önerilen {self._auto_dur()} sn)")

    def _auto_dur(self, platform: str | None = None) -> int:
        return int(default_duration(platform or self.platforms[0], self.current_style))

    def _fit_text(self) -> str:
        if len(self.platforms) > 1:
            return ("Birden çok platform seçili: her platform kendi varsayılanını kullanır "
                    "(dikey formatlar akıllı kırp, YouTube bulanık arka plan).")
        return next(d for k, _, d in FIT_OPTIONS if k == seg_value(self.g_fit))

    def update_duration_hint(self):
        if len(self.platforms) > 1:
            self.dur_hint.setText("her platform kendi önerilen süresini kullanır")
            if hasattr(self, "platform_hint"):
                self.platform_hint.setText("Çıkacak videolar: " + " · ".join(
                    f"{PLATFORM_SHORT[p]} {self._auto_dur(p)} sn" for p in self.platforms))
            return
        auto = self._auto_dur()
        if not self.manual_duration:
            self.duration.blockSignals(True)
            self.duration.setValue(auto)
            self.duration.blockSignals(False)
            self.dur_hint.setText("platforma ve kurgu tipine göre önerilen")
        else:
            self.dur_hint.setText(f"elle ayarlandı (önerilen {auto} sn)")

    # şablonlar
    def refresh_templates(self):
        self.tpl_combo.blockSignals(True)
        self.tpl_combo.clear()
        self.tpl_combo.addItem("— şablon seç —", "")
        for name in sorted(self.templates):
            self.tpl_combo.addItem(name, name)
        self.tpl_combo.blockSignals(False)

    def save_template(self):
        name, ok = QInputDialog.getText(self, "Şablon kaydet", "Şablon adı (ör. “Kafe müşterim – Reels”):")
        if ok and name.strip():
            self.templates[name.strip()] = self.collect()
            save_json(TEMPLATES_FILE, self.templates)
            self.refresh_templates()
            self.tpl_combo.setCurrentIndex(self.tpl_combo.findData(name.strip()))
            self.set_status(f"“{name.strip()}” şablonu kaydedildi.")

    def load_template(self, _i):
        name = self.tpl_combo.currentData()
        if name and name in self.templates:
            self.apply_state(self.templates[name])
            self.refresh_key_status()
            self.set_status(f"“{name}” şablonu yüklendi.")

    def delete_template(self):
        name = self.tpl_combo.currentData()
        if name and QMessageBox.question(self, "Şablonu sil", f"“{name}” silinsin mi?") == QMessageBox.Yes:
            self.templates.pop(name, None)
            save_json(TEMPLATES_FILE, self.templates)
            self.refresh_templates()

    # ----------------------------------------------------------------- olaylar: klipler
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            if p.is_file():
                p = p.parent
            if p.is_dir():
                self.sidebar.setCurrentRow(0)
                self.set_folder(p)
                break

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Kliplerin olduğu klasörü seç", self.folder_edit.text() or str(Path.home()))
        if d:
            self.set_folder(Path(d))

    def pick_logo(self):
        f, _ = QFileDialog.getOpenFileName(self, "Logo seç", str(Path.home()), "Görseller (*.png *.jpg *.jpeg *.webp)")
        if f:
            self.logo_edit.setText(f)

    def _logo_preview(self, path: str):
        pm = QPixmap(path) if path and Path(path).exists() else QPixmap()
        self.logo_prev.setPixmap(pm.scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull()
                                 else QPixmap())

    def pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Çıktı klasörü", self.out_edit.text() or self.folder_edit.text())
        if d:
            self.out_edit.setText(d)

    def set_folder(self, folder: Path):
        if self.loader:
            self.loader.stop()
            try:
                self.loader.loaded.disconnect(self.on_thumb)       # eski klasörün küçük resimleri karışmasın
            except (RuntimeError, TypeError):
                pass
            th = getattr(self, "thread", None)
            if th is not None and th.isRunning():
                th.quit()
                if not th.wait(4000):                              # hâlâ çalışıyorsa yok edilmesin: sakla
                    self._old_threads = getattr(self, "_old_threads", []) + [(th, self.loader)]
            self.loader = None
        self.folder_edit.setText(str(folder))
        files = sorted(p for p in folder.iterdir() if p.suffix.lower() in R.VIDEO_EXTS and not p.name.startswith("."))
        self.clip_list.clear()
        self.clip_infos = {}
        excluded = set(self.state.get("excluded", {}).get(str(folder), []))
        placeholder = QPixmap(150, 150)
        placeholder.fill(QColor("#1d1e22"))
        for p in files:
            it = QListWidgetItem(QIcon(placeholder), f"{p.name}\n…")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if p.name in excluded else Qt.Checked)
            it.setData(Qt.UserRole, p.name)
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.clip_list.addItem(it)
        self.update_clip_info()
        if not files:
            self.clip_info.setText("Bu klasörde video yok (.mov, .mp4, .m4v…).")
            return
        self.thread = QThread()
        self.loader = ThumbLoader(files)
        self.loader.moveToThread(self.thread)
        self.thread.started.connect(self.loader.run)
        self.loader.loaded.connect(self.on_thumb)
        self.loader.finished.connect(self.thread.quit)
        self.thread.start()

    def on_thumb(self, i: int, img, c):
        it = self.clip_list.item(i)
        if it is None:
            return
        name = it.data(Qt.UserRole)
        if img is not None:
            pm = QPixmap.fromImage(img).scaled(150, 150, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            canvas = QPixmap(150, 150)
            canvas.fill(QColor("#0d0e10"))
            from PySide6.QtGui import QPainter
            pa = QPainter(canvas)
            pa.drawPixmap((150 - pm.width()) // 2, (150 - pm.height()) // 2, pm)
            pa.end()
            self.thumbs[name] = canvas
            self.paint_item(it)
        if c:
            self.clip_infos[name] = c
            tags = [f"{c.duration:.1f} sn"]
            if max(c.width, c.height) >= 3000:
                tags.append("4K")
            if c.hdr:
                tags.append("HDR")
            if c.fps >= 45:
                tags.append(f"{round(c.fps)}fps")
            tags.append({"dikey": "dikey", "yatay": "yatay", "kare": "kare"}[c.orientation])
            it.setText(f"{name}\n{' · '.join(tags)}")
        else:
            it.setText(f"{name}\nokunamadı")
        self.update_clip_info()

    def paint_item(self, it: QListWidgetItem):
        """Kurgu dışı bırakılan klibin küçük resmini soluklaştırır."""
        name = it.data(Qt.UserRole)
        base = self.thumbs.get(name)
        if base is None:
            return
        pm = QPixmap(base)
        if it.checkState() != Qt.Checked:
            from PySide6.QtGui import QPainter
            pa = QPainter(pm)
            pa.fillRect(pm.rect(), QColor(10, 10, 12, 185))
            pa.setPen(QColor("#ff8a73"))
            f = pa.font()
            f.setBold(True)
            pa.setFont(f)
            pa.drawText(pm.rect(), Qt.AlignCenter, "Kurgu dışı")
            pa.end()
        if name and name == self.current_opening():
            from PySide6.QtGui import QPainter
            pa = QPainter(pm)
            pa.setRenderHint(QPainter.Antialiasing)
            pa.setBrush(QColor("#ffb347"))
            pa.setPen(Qt.NoPen)
            pa.drawRoundedRect(6, 6, 70, 22, 6, 6)
            pa.setPen(QColor("#1a1206"))
            f = pa.font()
            f.setBold(True)
            f.setPointSize(9)
            pa.setFont(f)
            pa.drawText(6, 6, 70, 22, Qt.AlignCenter, "▶ AÇILIŞ")
            pa.end()
        self.clip_list.blockSignals(True)
        it.setIcon(QIcon(pm))
        self.clip_list.blockSignals(False)

    def on_clip_toggled(self, it: QListWidgetItem):
        if it.checkState() != Qt.Checked and it.data(Qt.UserRole) == self.current_opening():
            self.set_opening(it.data(Qt.UserRole))            # kurgu dışı bırakılan klip açılış olamaz
        self.paint_item(it)
        self.update_clip_info()

    def check_all(self, on: bool):
        for i in range(self.clip_list.count()):
            it = self.clip_list.item(i)
            self.clip_list.blockSignals(True)
            it.setCheckState(Qt.Checked if on else Qt.Unchecked)
            self.clip_list.blockSignals(False)
            self.paint_item(it)
        self.update_clip_info()

    def selected_and_excluded(self) -> tuple[list[str], list[str]]:
        sel, exc = [], []
        for i in range(self.clip_list.count()):
            it = self.clip_list.item(i)
            (sel if it.checkState() == Qt.Checked else exc).append(it.data(Qt.UserRole))
        return sel, exc

    def update_clip_info(self):
        sel, exc = self.selected_and_excluded()
        total = sum(self.clip_infos[n].duration for n in sel if n in self.clip_infos)
        parts = [f"{len(sel)} klip seçili" + (f" ({len(exc)} dışarıda)" if exc else "")]
        if total:
            parts.append(f"toplam {fmt_secs(total)} görüntü")
        infos = [self.clip_infos[n] for n in sel if n in self.clip_infos]
        k4 = sum(1 for c in infos if max(c.width, c.height) >= 3000)
        hdr = sum(1 for c in infos if c.hdr)
        hf = sum(1 for c in infos if c.fps >= 45)
        extra = [f"{k4} × 4K" if k4 else "", f"{hdr} × HDR" if hdr else "", f"{hf} × 60fps+" if hf else ""]
        op = self.current_opening()
        if op and op in sel:
            extra.append(f"açılış: {op}")
        self.clip_info.setText(" · ".join(parts + [e for e in extra if e]))

    # ----------------------------------------------------------------- çalıştırma
    def set_status(self, t: str):
        self.status.setText(t)

    def set_progress(self, frac: float):
        self.progress.setValue(int(max(0, min(1, frac)) * 1000))

    def _env(self) -> dict:
        env = dict(os.environ)
        env.update({"REELCUT_GUI": "1", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})
        key = read_key()
        if key:
            env["ANTHROPIC_API_KEY"] = key
        # Mac uygulamasından açılınca Homebrew yolu PATH'te olmayabilir
        env["PATH"] = env.get("PATH", "") + ":/opt/homebrew/bin:/usr/local/bin"
        return env

    def current_job(self) -> dict | None:
        folder = self.folder_edit.text()
        if not folder:
            QMessageBox.information(self, "Klasör seçilmedi", "Önce kliplerin olduğu klasörü seç.")
            self.sidebar.setCurrentRow(0)
            return None
        sel, exc = self.selected_and_excluded()
        if len(sel) < 2:
            QMessageBox.information(self, "Klip yok", "Kurgu için en az 2 klip seçili olmalı.")
            return None
        st = self.collect()
        op = self.current_opening()
        return {"folder": folder, "st": st, "excluded": exc, "out": self.out_edit.text().strip(),
                "acilis": op if op in sel else "", "status": "bekliyor"}

    @staticmethod
    def job_label(job: dict) -> str:
        st = job["st"]
        plats = " + ".join(PLATFORM_SHORT[p] for p in st.get("platforms") or [st["platform"]])
        alt = f" · {st['alternatif']} kurgu" if str(st["alternatif"]) != "1" else ""
        return f"{Path(job['folder']).name} — {plats} · {STYLES[st['tip']]['label'].split(' (')[0]}{alt}"

    @staticmethod
    def build_cmd(job: dict) -> list[str]:
        st = job["st"]
        plats = st.get("platforms") or [st["platform"]]
        cmd = [sys.executable, str(APP_DIR / "reelcut.py"), job["folder"],
               "-f", ",".join(plats), "-t", st["tip"], "-a", str(st["alternatif"]),
               "--fps", st["fps"], "-k", st["kalite"], "-c", st["codec"], "--model", st["model"]]
        if len(plats) == 1:               # çoklu platformda her platform kendi süre ve kırpma varsayılanını kullanır
            cmd += ["-d", str(st["duration"]), "--fit", st["fit"]]
        if st["k4"]:
            cmd.append("--4k")
        if st["hw"] and IS_MAC:
            cmd.append("--hw")
        if not st["use_ai"]:
            cmd.append("--no-ai")
        if not st.get("ses", True):
            cmd += ["--ses", "kapali"]
        if st.get("dongu"):
            cmd.append("--dongu")
        if st["brief"]:
            cmd += ["-b", st["brief"]]
        if job.get("out"):
            cmd += ["-o", job["out"]]
        for n in job.get("excluded", []):
            cmd += ["--haric", n]
        if job.get("acilis"):
            cmd += ["--acilis", job["acilis"]]
        if not st.get("tek_cekim", True):
            cmd.append("--tum-cekimler")
        if st.get("logo") and Path(st["logo"]).exists():
            cmd += ["--logo", st["logo"], "--logo-konum", st.get("logo_konum", "sag-ust"),
                    "--logo-boyut", str(st.get("logo_boyut", 14))]
        if st.get("kapanis_on") and (st.get("kapanis_baslik") or st.get("kapanis_alt")):
            cmd += ["--kapanis-baslik", st.get("kapanis_baslik", ""), "--kapanis-alt", st.get("kapanis_alt", ""),
                    "--kapanis-sure", str(st.get("kapanis_sure", 2.5))]
        return cmd

    def _prepare_counts(self, st: dict):
        self.n_versions = int(st["alternatif"])
        self.n_platforms = len(st.get("platforms") or [st["platform"]])
        self.platform_idx = 0

    def check_orphan(self, folder: str) -> bool:
        """Bu klasörde arkada kalmış (ör. uygulama kapanınca) çalışan bir iş var mı? Varsa durdurmayı öner.
        True: devam edilebilir, False: kullanıcı vazgeçti."""
        lock = Path(folder) / ".reelcut_cache" / "calisiyor.json"
        try:
            info = json.loads(lock.read_text())
            pid = int(info["pid"])
            os.kill(pid, 0)                      # süreç hâlâ yaşıyor mu?
        except (OSError, ValueError, KeyError):
            return True
        if self.runner and self.runner.proc and self.runner.proc.pid == pid:
            return True
        r = QMessageBox.question(
            self, "Arkada çalışan bir iş var",
            f"Bu klasör için saat {info.get('start', '?')}'de başlamış bir kurgu işi hâlâ arka planda çalışıyor "
            "(büyük ihtimalle uygulama kapanınca arkada kaldı).\n\nAynı anda iki iş Mac'i çok yorar. "
            "Eski işi durdurup yenisi başlatılsın mı?")
        if r != QMessageBox.Yes:
            return False
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except (ProcessLookupError, PermissionError):
                try:
                    os.kill(pid, sig)
                except OSError:
                    pass
            for _ in range(30):
                try:
                    os.kill(pid, 0)
                except OSError:
                    break
                QApplication.processEvents()
                import time as _t
                _t.sleep(0.1)
        lock.unlink(missing_ok=True)
        return True

    def start(self):
        if self.queue and any(j["status"] == "bekliyor" for j in self.queue):
            r = QMessageBox.question(self, "Kuyrukta iş var",
                                     "Kuyrukta bekleyen işler var. Önce kuyruk çalıştırılsın mı?\n\n"
                                     "Hayır dersen sadece şu anki ayarlarla tek bir kurgu yapılır.")
            if r == QMessageBox.Yes:
                self.start_queue()
                return
        job = self.current_job()
        if not job:
            return
        if not self.check_orphan(job["folder"]):
            return
        self.queue_running = False
        self.current = None
        self._prepare_counts(job["st"])
        self.render_only = False
        self.clear_results()
        self._launch(self.build_cmd(job))

    def rerender(self, plan: Path, extra: list[str] | None = None):
        if self.runner:
            return
        cmd = [sys.executable, str(APP_DIR / "reelcut.py"), "--render", str(plan)] + (extra or [])
        if self.hw.isChecked() and IS_MAC:
            cmd.append("--hw")
        self.n_versions = 1
        self.n_platforms = 1
        self.platform_idx = 0
        self.render_only = True
        self._launch(cmd)

    def _launch(self, cmd: list[str]):
        self.save_state()
        self.version_idx = 0
        self.log.clear()
        self.log.appendPlainText("$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n")
        self.set_progress(0)
        self.set_status("Klipler okunuyor…")
        self.b_start.setEnabled(False)
        self.b_stop.setEnabled(True)
        if hasattr(self, "b_queue"):
            self.b_queue.setEnabled(False)
        self.runner = Runner()
        self.runner.line.connect(self.on_line)
        self.runner.event.connect(self.on_event)
        self.runner.done.connect(self.on_done)
        self.runner.start(cmd, self._env())

    def stop(self):
        q = "Çalışan iş durdurulsun mu?" + (" Kuyruk da durur." if self.queue_running else "")
        if self.runner and QMessageBox.question(self, "Durdur", q) == QMessageBox.Yes:
            self.runner.stop()
            self.set_status("Durduruluyor…")

    def on_line(self, t: str):
        if t.lstrip().startswith("frame=") or "parçalar hazırlanıyor" in t:
            return
        self.log.appendPlainText(t)

    # ilerleme: analiz %0-30, sonra her platform eşit pay: planlama %15 + versiyonlar %85
    def _platform_span(self) -> tuple[float, float]:
        if self.render_only:
            return 0.0, 1.0
        span = 0.70 / max(1, self.n_platforms)
        return 0.30 + span * self.platform_idx, span

    def _version_span(self) -> tuple[float, float]:
        pb, ps = self._platform_span()
        plan_part = 0.0 if self.render_only else 0.15
        share = ps * (1 - plan_part) / max(1, self.n_versions)
        return pb + ps * plan_part + share * self.version_idx, share

    def _prefix(self) -> str:
        p = ""
        if self.queue_running and self.current is not None:
            p += f"İş {self.queue.index(self.current) + 1}/{len(self.queue)} · "
        if getattr(self, "n_platforms", 1) > 1 and getattr(self, "platform_name", ""):
            p += f"{self.platform_name} · "
        if self.n_versions > 1:
            p += f"Versiyon {chr(65 + min(self.version_idx, 25))}: "
        return p

    def on_event(self, ev: dict):
        k = ev.get("k")
        q = (f"İş {self.queue.index(self.current) + 1}/{len(self.queue)} · "
             if self.queue_running and self.current is not None else "")
        if k == "analiz":
            self.set_progress(0.30 * ev["done"] / ev["total"])
            extra = " (ilk seferde uzun 4K kliplerde birkaç dakika sürebilir)" if ev["done"] < ev["total"] else ""
            self.set_status(f"{q}Klipler analiz ediliyor… {ev['done']}/{ev['total']}{extra}")
        elif k == "platform":
            self.platform_idx = ev.get("i", 0)
            self.platform_name = PLATFORM_SHORT.get(ev.get("platform"), "")
            self.version_idx = 0
            self.set_progress(self._platform_span()[0])
        elif k == "plan":
            pb, ps = self._platform_span()
            self.set_progress(pb + ps * 0.15 * ev.get("i", 0) / max(1, ev.get("n", 1)))
            who = "Claude kurguyu planlıyor" if "yerel" not in ev.get("label", "") else "Kurgu planlanıyor"
            pre = q + (f"{self.platform_name} · " if self.n_platforms > 1 and self.platform_name else "")
            extra = f" (versiyon {ev['key']}: {ev['label']})" if ev.get("n", 1) > 1 else ""
            self.set_status(pre + who + extra + "…")
        elif k == "parca":
            b, sh = self._version_span()
            self.set_progress(b + sh * 0.8 * ev["done"] / ev["total"])
            self.set_status(f"{self._prefix()}video hazırlanıyor… parça {ev['done']}/{ev['total']}")
        elif k == "birlestir":
            b, sh = self._version_span()
            self.set_progress(b + sh * 0.85)
            self.set_status(f"{self._prefix()}parçalar birleştiriliyor…")
        elif k == "onizleme":
            pass
        elif k == "versiyon":
            self.version_idx += 1
            b, _ = self._version_span()
            self.set_progress(b)
            if self.queue_running and self.current is not None:
                ev["job"] = Path(self.current["folder"]).name
            self.add_result(ev)
        elif k == "bitti":
            self.set_progress(1)
            self.last_outdir = Path(ev["dir"])
            self.compare_path = self.last_outdir / "karsilastirma.md"
            self.b_compare.setVisible(self.compare_path.exists())
        elif k == "hata":
            self._last_error = ev.get("mesaj", "")      # kayıtta zaten görünüyor; uyarı penceresinde gösterilir

    def on_done(self, code: int):
        self.runner = None
        self.b_start.setEnabled(True)
        self.b_stop.setEnabled(False)
        if self.queue_running and self.current is not None:
            stopped = code < 0 or code in (143, -15)
            self.current["status"] = "bitti" if code == 0 else ("durduruldu" if stopped else "hata")
            self.save_state()
            self.refresh_queue()
            if stopped:
                self.queue_running = False
                self.current = None
                self.set_status("Kuyruk durduruldu")
                return
            if code != 0:
                self.log.appendPlainText("(Bu iş yapılamadı, kuyruk sonraki işle devam ediyor.)")
            QTimer.singleShot(300, self.run_next_job)
            return
        self.refresh_queue()
        if code == 0:
            self.set_status("✓ Bitti")
            self.set_progress(1)
            self.sidebar.setCurrentRow(4)
            QApplication.beep()
        elif code < 0 or code in (143, -15):
            self.set_status("Durduruldu")
        else:
            self.set_status("Hata oluştu — ayrıntı kayıtta")
            self.log.setVisible(True)
            self.b_log.setChecked(True)
            msg = getattr(self, "_last_error", "") or "Ayrıntılar için kayda bak."
            QMessageBox.warning(self, "Bir sorun oluştu", msg[:1200])
            self._last_error = ""

    # ----------------------------------------------------------------- sonuçlar
    def clear_results(self):
        self.results = []
        while self.results_box.count():
            w = self.results_box.takeAt(0).widget()
            if w and w is not self.empty_results:
                w.deleteLater()
        self.results_box.addWidget(self.empty_results)
        self.empty_results.setVisible(True)
        self.b_compare.setVisible(False)

    def add_result(self, info: dict):
        info.setdefault("vertical", info.get("platform", self.platforms[0]) != "youtube")
        # aynı klasör yeniden üretildiyse eski kartı değiştir
        for i in range(self.results_box.count()):
            w = self.results_box.itemAt(i).widget()
            if isinstance(w, ResultCard) and w.info["dir"] == info["dir"]:
                w.deleteLater()
        self.empty_results.setVisible(False)
        self.results_box.addWidget(ResultCard(self, info))

    def open_previous(self):
        d = QFileDialog.getExistingDirectory(self, "Bir ReelCut çıktı klasörü seç", self.folder_edit.text())
        if d:
            self.load_results(Path(d))

    def load_results(self, d: Path):
        plans = [d / "plan.json"] if (d / "plan.json").exists() else sorted(d.glob("*/plan.json"))
        if not plans:
            QMessageBox.information(self, "Sonuç yok", "Bu klasörde ReelCut çıktısı (plan.json) bulunamadı.")
            return
        self.clear_results()
        for p in plans:
            data = load_json(p, {})
            meta = data.get("meta", {})
            v = meta.get("_variant") or {}
            segs = data.get("segments", [])
            sure = sum((s["src_out"] - s["src_in"]) / (s.get("speed") or 1) for s in segs)
            video = next((x for x in sorted(p.parent.glob("*.mp4")) + sorted(p.parent.glob("*.mov"))
                          if x.name != "onizleme.mp4"), None)
            fmt = data.get("settings", {}).get("format", "reel")
            self.add_result({"dir": str(p.parent), "video": str(video) if video else "", "key": v.get("key", ""),
                             "platform": fmt,
                             "label": v.get("label", ""), "sure": sure, "parca": len(segs),
                             "hikaye": meta.get("story", ""), "vertical": fmt != "youtube"})
        self.compare_path = d / "karsilastirma.md"
        self.b_compare.setVisible(self.compare_path.exists())
        self.sidebar.setCurrentRow(4)

    def open_editor(self, plan: Path):
        if self.runner:
            QMessageBox.information(self, "Bekle", "Şu an bir iş çalışıyor; bitince düzenleyebilirsin.")
            return
        if not plan.exists():
            QMessageBox.information(self, "Plan yok", "Bu sonucun plan.json dosyası bulunamadı.")
            return
        from duzenleyici import EditorDialog
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            dlg = EditorDialog(self, plan)
        finally:
            QApplication.restoreOverrideCursor()
        dlg.exec()

    def show_report(self, path: Path):
        if not path.exists():
            QMessageBox.information(self, "Rapor yok", f"{path.name} bulunamadı.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(path.parent.name + " — " + path.name)
        dlg.resize(980, 720)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setMarkdown(path.read_text(encoding="utf-8"))
        lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Kapat")
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    # ----------------------------------------------------------------- ayarlar / kapanış
    def open_settings(self):
        if SettingsDialog(self).exec():
            self.refresh_key_status()
            if read_key():
                self.use_ai.setChecked(True)

    def save_state(self):
        st = self.collect()
        st["folder"] = self.folder_edit.text()
        exc_all = self.state.get("excluded", {})
        if st["folder"]:
            exc_all[st["folder"]] = self.selected_and_excluded()[1]
        st["excluded"] = exc_all
        st["acilis"] = self.state.get("acilis", {})
        st["kuyruk"] = self.queue
        self.state = st
        save_json(STATE_FILE, st)

    def closeEvent(self, e):
        if self.runner:
            if QMessageBox.question(self, "Çıkış", "Kurgu hâlâ çalışıyor. Durdurup çıkılsın mı?") != QMessageBox.Yes:
                e.ignore()
                return
            self.runner.stop()
        if self.loader:
            self.loader.stop()
        self.save_state()
        e.accept()


def apply_theme(app: QApplication) -> None:
    """Koyu tema: Fusion stili + koyu palet (yerel alt parçalar da koyu çizilsin) + stil sayfası."""
    from PySide6.QtGui import QPalette
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in ((QPalette.Window, "#131417"), (QPalette.WindowText, "#e8e8ea"), (QPalette.Base, "#101114"),
                      (QPalette.AlternateBase, "#1a1b1f"), (QPalette.Text, "#e8e8ea"), (QPalette.Button, "#24262c"),
                      (QPalette.ButtonText, "#e8e8ea"), (QPalette.Highlight, ACCENT),
                      (QPalette.HighlightedText, "#ffffff"), (QPalette.ToolTipBase, "#24262c"),
                      (QPalette.ToolTipText, "#e8e8ea"), (QPalette.PlaceholderText, "#6b6d74")):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b6d74"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b6d74"))
    app.setPalette(pal)
    app.setStyleSheet(STYLE_SHEET)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ReelCut")
    apply_theme(app)
    icon = APP_DIR / "simge.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    import faulthandler
    try:
        log_dir = Path.home() / "Library/Logs" if IS_MAC else CONFIG_DIR
        log_dir.mkdir(parents=True, exist_ok=True)
        faulthandler.enable(open(log_dir / "ReelCut-hata.log", "a"))
    except OSError:
        pass
    w = MainWindow()
    w.show()
    code = app.exec()
    # pencere kapanınca çalışan iş arkada kalmasın
    if w.runner:
        w.runner.stop()
    sys.stdout.flush()
    sys.stderr.flush()
    # PySide6'nın kapanıştaki temizlik adımı bazı sürümlerde çöküyor (macOS "beklenmedik şekilde kapandı");
    # ayarlar zaten kaydedildi, bu yüzden Python'un kapanış temizliğini atlayıp doğrudan çıkıyoruz.
    os._exit(code)


if __name__ == "__main__":
    main()
