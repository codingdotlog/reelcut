"""ReelCut — görsel kurgu düzenleyici.

Bir kurgunun plan.json'unu açar; parçaları küçük resimli bir şeritte gösterir. Sürükleyerek sıralama,
giriş/çıkış noktalarını kare önizlemesiyle ayarlama, aynı sahnenin başka çekimiyle değiştirme, hız, geçiş,
kadraj konumu, parça ekleme/silme, hızlı önizleme ve "Kaydet ve üret".
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget,
)

import reelcut as R
from kurgu_tipleri import PLATFORMS
from reelcut_app import APP_DIR, IS_MAC, PLATFORM_SHORT, Runner, card, label, open_path

TRANSITION_LABELS = {
    "cut": "Kesme", "dissolve": "Yumuşak geçiş", "fadeblack": "Siyaha geçiş", "fadewhite": "Beyaza geçiş",
    "slideleft": "Sola kaydır", "slideup": "Yukarı kaydır", "zoomin": "Yakınlaş", "smoothleft": "Yumuşak kaydır",
    "circleopen": "Daire açılış",
}
SPEEDS = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]
SEG_FIELDS = ("clip_id", "src_in", "src_out", "role", "reason", "transition", "transition_dur", "speed", "shot",
              "focus_x", "focus_y", "zoom", "reverse", "punch", "ramp")


def pil_to_qimage(im) -> QImage:
    im = im.convert("RGB")
    return QImage(im.tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()


def crop_to_output(im, fx: float, fy: float, ow: int, oh: int):
    """Kareyi çıktı en-boy oranına, odak noktasını merkeze alarak kırpar (videodaki akıllı kırpmanın aynısı)."""
    W, H = im.size
    target = ow / oh
    if W / H > target:
        cw, ch = int(H * target), H
    else:
        cw, ch = W, int(W / target)
    x = int(min(max(fx * W - cw / 2, 0), W - cw))
    y = int(min(max(fy * H - ch / 2, 0), H - ch))
    return im.crop((x, y, x + cw, y + ch))


class Grabber(QObject):
    """Kareleri arka planda çıkarır; arayüz donmaz. Eski istekler (token) yok sayılır."""
    ready = Signal(str, int, QImage)

    def request(self, tag: str, token: int, clip, t: float, width: int, fx: float, fy: float, ow: int, oh: int):
        def work():
            try:
                im = R.grab_frame(clip, max(0.0, min(t, clip.duration - 0.05)), width)
                im = crop_to_output(im, fx, fy, ow, oh)
                self.ready.emit(tag, token, pil_to_qimage(im))
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=work, daemon=True).start()


class ClipChooser(QDialog):
    """Klasördeki kliplerden birini seçtirir (sahne ve kullanım bilgisiyle)."""

    def __init__(self, parent, clips: list, used: set[str], title: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 520)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Klip seç. Aynı sahnenin çekimleri yan yana, ★ en iyi çekim, ✓ kurguda kullanılıyor.",
                            muted=True, wrap=True))
        self.lst = QListWidget()
        for c in sorted(clips, key=lambda c: (c.scene, not c.best_take, Path(c.path).name)):
            mark = ("✓ " if c.id in used else "   ") + Path(c.path).name
            info = f"{c.duration:.1f} sn · kalite {c.quality:.0f}"
            if c.takes > 1:
                info += f" · sahne {c.scene[1:]} ({c.takes} çekim)" + (" ★" if c.best_take else "")
            it = QListWidgetItem(f"{mark}    —  {info}")
            it.setData(Qt.UserRole, c.id)
            self.lst.addItem(it)
        self.lst.itemDoubleClicked.connect(lambda _: self.accept())
        lay.addWidget(self.lst, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Seç")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def chosen(self) -> str | None:
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else None


class EditorDialog(QDialog):
    def __init__(self, win, plan_path: Path):
        super().__init__(win)
        self.win = win
        self.plan_path = plan_path
        self.data = json.loads(plan_path.read_text(encoding="utf-8"))
        st = self.data.get("settings", {})
        self.fmt = st.get("format", "reel")
        R.set_format(self.fmt, False, st.get("style", "genel"))
        fps = st.get("fps", "30")
        R.set_output(int(fps) if str(fps).isdigit() else 30, "taslak", "h264")
        self.ow, self.oh = R.OUT_W, R.OUT_H
        self.vertical = self.oh > self.ow
        self.setWindowTitle(f"Kurguyu düzenle — {plan_path.parent.name}")
        self.resize(1320, 900)
        self._load_clips()
        self.segs = [dict(s) for s in self.data["segments"]]
        for i, s in enumerate(self.segs):
            s["_uid"] = i
        self._uid = len(self.segs)
        self.cur = 0
        self.token = 0
        self.thumb_cache: dict[tuple, QPixmap] = {}
        self.grabber = Grabber()
        self.grabber.ready.connect(self._on_frame)
        self.runner: Runner | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(140)
        self._debounce.timeout.connect(self._request_preview)
        self._build()
        self.refresh_strip()
        self.strip.setCurrentRow(0)

    # ------------------------------------------------------------------ veri
    def _load_clips(self):
        """Plandaki klipler (her zaman) + aynı klasördeki diğer klipler (değiştirme/ekleme seçenekleri)."""
        plan_clips = {cid: v["path"] for cid, v in self.data["clips"].items()}
        clips, seen = [], set()
        for cid, p in plan_clips.items():
            c = R.probe(Path(p), cid)
            if not c:
                raise SystemExit(f"Klip bulunamadı: {p}")
            clips.append(c)
            seen.add(str(Path(p).resolve()))
        folder = Path(next(iter(plan_clips.values()))).parent
        self.folder = folder
        used_ids = set(plan_clips)
        files = sorted(p for p in folder.iterdir() if p.suffix.lower() in R.VIDEO_EXTS and not p.name.startswith("."))
        n = 0
        for idx, p in enumerate(files):
            if str(p.resolve()) in seen:
                continue
            cid = f"C{idx + 1:02d}"
            while cid in used_ids:
                n += 1
                cid = f"X{n:02d}"
            used_ids.add(cid)
            c = R.probe(p, cid)
            if c:
                clips.append(c)
                seen.add(str(p.resolve()))
        by_dir: dict = {}
        for c in clips:
            by_dir.setdefault(Path(c.path).parent, []).append(c)
        for d, cl in by_dir.items():
            R.analyze_all(cl, d / ".reelcut_cache", quiet=True)
        R.group_takes(clips)
        self.clips = {c.id: c for c in clips}

    def clip(self, s: dict):
        return self.clips[s["clip_id"]]

    @staticmethod
    def dur(s: dict) -> float:
        return (s["src_out"] - s["src_in"]) / (s.get("speed") or 1.0)

    def total(self) -> float:
        t = sum(self.dur(s) for s in self.segs)
        t -= sum(s.get("transition_dur", 0) for s in self.segs[:-1] if s.get("transition", "cut") != "cut") * 0
        return t

    # ------------------------------------------------------------------ arayüz
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(label(f"{PLATFORM_SHORT.get(self.fmt, self.fmt)} · {self.plan_path.parent.name}",
                             obj="pageTitle"))
        head.addStretch(1)
        self.total_lbl = label("", muted=True)
        head.addWidget(self.total_lbl)
        root.addLayout(head)

        mid = QHBoxLayout()
        mid.setSpacing(16)
        # önizleme
        pv, pl = card()
        box = QSize(300, 534) if self.vertical else QSize(560, 315)
        self.preview = QLabel()
        self.preview.setFixedSize(box)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background: #0b0c0e; border-radius: 8px;")
        pl.addWidget(self.preview, 0, Qt.AlignHCenter)
        self.pos = QSlider(Qt.Horizontal)
        self.pos.setRange(0, 1000)
        self.pos.valueChanged.connect(self._pos_changed)
        pl.addWidget(self.pos)
        self.pos_lbl = label("", muted=True)
        pl.addWidget(self.pos_lbl, 0, Qt.AlignHCenter)
        r = QHBoxLayout()
        for text, fn in (("⇤ Girişe git", lambda: self._goto("in")), ("Giriş = burası", lambda: self._set_mark("in")),
                         ("Çıkış = burası", lambda: self._set_mark("out")), ("Çıkışa git ⇥", lambda: self._goto("out"))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r.addWidget(b)
        pl.addLayout(r)
        pl.addWidget(label("Kaydırıcıyla klibin içinde gez, iyi anı bulunca giriş/çıkışı ayarla. Önizleme, videoda "
                           "kullanılacak kadrajı gösterir.", muted=True, wrap=True))
        mid.addWidget(pv, 0)

        # özellikler
        fv, fl = card("Seçili parça")
        self.clip_lbl = label("", wrap=True)
        self.clip_lbl.setStyleSheet("font-weight: 600;")
        fl.addWidget(self.clip_lbl)
        self.scene_lbl = label("", muted=True, wrap=True)
        fl.addWidget(self.scene_lbl)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        tr = QHBoxLayout()
        self.take = QComboBox()
        self.take.activated.connect(self._take_changed)
        b_other = QPushButton("Başka klip…")
        b_other.clicked.connect(self._choose_other)
        tr.addWidget(self.take, 1)
        tr.addWidget(b_other)
        form.addRow("Çekim", tr)
        self.s_in = QDoubleSpinBox()
        self.s_out = QDoubleSpinBox()
        for sp in (self.s_in, self.s_out):
            sp.setDecimals(2)
            sp.setSingleStep(0.1)
            sp.setSuffix(" sn")
        self.s_in.valueChanged.connect(lambda v: self._edit("src_in", v))
        self.s_out.valueChanged.connect(lambda v: self._edit("src_out", v))
        io = QHBoxLayout()
        io.addWidget(self.s_in)
        io.addWidget(label("→"))
        io.addWidget(self.s_out)
        self.len_lbl = label("", muted=True)
        io.addWidget(self.len_lbl)
        io.addStretch(1)
        form.addRow("Giriş / çıkış", io)
        self.speed = QComboBox()
        self.speed.activated.connect(self._speed_changed)
        form.addRow("Hız", self.speed)
        self.zoom = QComboBox()
        for v, t in ((0.0, "Yok"), (0.06, "Hafif yakınlaş"), (-0.06, "Hafif uzaklaş")):
            self.zoom.addItem(t, v)
        self.zoom.setToolTip("Durağan çekimlere canlılık katar")
        self.zoom.activated.connect(lambda _: self._edit("zoom", self.zoom.currentData()))
        self.reverse = QCheckBox("Ters oynat")
        self.reverse.setToolTip("Kaydırmanın yönünü çevirir. İnsan veya hareketli bir şey varsa geri geri gider gibi görünür.")
        self.reverse.toggled.connect(lambda v: self._edit("reverse", bool(v)))
        mv = QHBoxLayout()
        mv.addWidget(self.zoom)
        mv.addWidget(self.reverse)
        mv.addStretch(1)
        form.addRow("Hareket", mv)
        self.punch = QComboBox()
        for v, t in ((1.0, "Geniş (olduğu gibi)"), (1.4, "Yakın ×1,4"), (1.7, "Yakın ×1,7"), (2.0, "Detay ×2")):
            self.punch.addItem(t, v)
        self.punch.setToolTip("4K çekimin içinden yakın plan kadrajı. Kadrajın yerini 'Konum' ile seçebilirsin.")
        self.punch.activated.connect(lambda _: self._edit("punch", self.punch.currentData()))
        self.ramp = QCheckBox("Hız rampası (normal → hızlı → normal)")
        self.ramp.setToolTip("Sadece hızlandırılmış parçalarda etkili; ortalama hız yukarıdaki Hız değeridir.")
        self.ramp.toggled.connect(lambda v: self._edit("ramp", bool(v)))
        pr = QHBoxLayout()
        pr.addWidget(self.punch)
        pr.addWidget(self.ramp)
        pr.addStretch(1)
        form.addRow("Yakınlık", pr)
        fr = QHBoxLayout()
        self.focus_auto = QCheckBox("Otomatik (konuyu takip et)")
        self.focus_auto.toggled.connect(self._focus_changed)
        self.focus = QSlider(Qt.Horizontal)
        self.focus.setRange(0, 100)
        self.focus.valueChanged.connect(self._focus_changed)
        fr.addWidget(self.focus_auto)
        fr.addWidget(label("Sol"))
        fr.addWidget(self.focus, 1)
        fr.addWidget(label("Sağ"))
        self.focus_row = QWidget()
        self.focus_row.setLayout(fr)
        form.addRow("Kadraj", self.focus_row)
        trr = QHBoxLayout()
        self.trans = QComboBox()
        for k, t in TRANSITION_LABELS.items():
            self.trans.addItem(t, k)
        self.trans.activated.connect(self._trans_changed)
        self.trans_dur = QDoubleSpinBox()
        self.trans_dur.setRange(0.1, 1.0)
        self.trans_dur.setSingleStep(0.1)
        self.trans_dur.setSuffix(" sn")
        self.trans_dur.valueChanged.connect(lambda v: self._edit("transition_dur", v))
        trr.addWidget(self.trans, 1)
        trr.addWidget(self.trans_dur)
        form.addRow("Sonrakine geçiş", trr)
        fl.addLayout(form)
        self.reason_lbl = label("", muted=True, wrap=True)
        fl.addWidget(self.reason_lbl)
        fl.addStretch(1)
        br = QHBoxLayout()
        for text, fn in (("⏮ Açılış yap", self._make_opening), ("◀ Sola taşı", lambda: self._move(-1)),
                         ("Sağa taşı ▶", lambda: self._move(1)), ("Parçayı sil", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            br.addWidget(b)
        br.addStretch(1)
        fl.addLayout(br)
        mid.addWidget(fv, 1)
        root.addLayout(mid, 1)

        # şerit
        sr = QHBoxLayout()
        sr.addWidget(label("Parçalar — sürükleyerek sırala", obj="sectionTitle"))
        sr.addStretch(1)
        b_add = QPushButton("＋ Klip ekle")
        b_add.clicked.connect(self._add_clip)
        sr.addWidget(b_add)
        root.addLayout(sr)
        self.strip = QListWidget()
        self.strip.setObjectName("clips")
        # liste görünümü + soldan sağa akış: sürükle-bırak gerçekten sırayı değiştirir
        self.strip.setViewMode(QListWidget.ListMode)
        self.strip.setFlow(QListWidget.LeftToRight)
        self.strip.setWrapping(False)
        self.tw, self.th = (76, 135) if self.vertical else (150, 84)
        self.strip.setIconSize(QSize(self.tw + 16, self.th + 40))
        self.strip.setSpacing(4)
        self.strip.setFixedHeight(self.th + 72)
        self.strip.setDragDropMode(QAbstractItemView.InternalMove)
        self.strip.setDefaultDropAction(Qt.MoveAction)
        self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.strip.currentRowChanged.connect(self._select)
        self.strip.model().rowsMoved.connect(self._reordered)
        root.addWidget(self.strip)

        foot = QHBoxLayout()
        self.status = label("", muted=True)
        foot.addWidget(self.status, 1)
        self.loop = QCheckBox("Döngü sonu")
        self.loop.setToolTip("Son çekim videonun ilk karesine erir; Instagram başa sardığında atlama olmaz.")
        self.loop.setChecked(bool(self.data.get("settings", {}).get("dongu", False)))
        foot.addWidget(self.loop)
        self.b_prev = QPushButton("Hızlı önizleme")
        self.b_prev.setToolTip("Yarım çözünürlükte hızlı taslak üretir ve oynatır; asıl dosyalara dokunmaz")
        self.b_prev.clicked.connect(self._preview_render)
        b_cancel = QPushButton("Vazgeç")
        b_cancel.clicked.connect(self.reject)
        self.b_save = QPushButton("Kaydet ve üret")
        self.b_save.setObjectName("primary")
        self.b_save.clicked.connect(self._save_and_render)
        foot.addWidget(self.b_prev)
        foot.addWidget(b_cancel)
        foot.addWidget(self.b_save)
        root.addLayout(foot)

    # ------------------------------------------------------------------ şerit
    def _caption(self, i: int, s: dict) -> tuple[str, str]:
        c = self.clip(s)
        sp = "" if (s.get("speed") or 1) == 1 else f" ×{s['speed']:g}"
        tr = "" if s.get("transition", "cut") == "cut" else " ⟿"
        return f"{i + 1} · {self.dur(s):.1f}s{sp}{tr}", Path(c.path).stem[:14]

    def _tile(self, raw: QPixmap, i: int, s: dict) -> QPixmap:
        """Küçük resim + altında parça numarası, süre ve klip adı."""
        from PySide6.QtGui import QFont, QPainter
        W, H = self.tw + 16, self.th + 40
        tile = QPixmap(W, H)
        tile.fill(Qt.transparent)
        p = QPainter(tile)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        img = raw.scaled(self.tw, self.th, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawPixmap((W - img.width()) // 2, 2, img)
        top, bottom = self._caption(i, s)
        f = QFont()
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#e8e8ea"))
        p.drawText(0, self.th + 4, W, 16, Qt.AlignHCenter, top)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#9a9ca3"))
        p.drawText(0, self.th + 20, W, 16, Qt.AlignHCenter, bottom)
        p.end()
        return tile

    def _thumb(self, s: dict) -> QPixmap:
        c = self.clip(s)
        t = round((s["src_in"] + s["src_out"]) / 2, 1)
        fx = s.get("focus_x")
        fy = s.get("focus_y")
        key = (c.id, t, fx, fy)
        if key in self.thumb_cache:
            return self.thumb_cache[key]
        pm = QPixmap(self.tw, self.th)
        pm.fill(QColor("#1d1e22"))
        self.thumb_cache[key] = pm
        i = min(int(t * R.ANALYSIS_FPS), max(0, len(c.focus_x) - 1))
        afx = fx if fx is not None else (c.focus_x[i] if c.focus_x else 0.5)
        afy = fy if fy is not None else (c.focus_y[i] if c.focus_y else 0.5)
        self.grabber.request(f"thumb:{c.id}:{t}:{fx}:{fy}", 0, c, t, 240, afx, afy, self.ow, self.oh)
        return pm

    def refresh_strip(self):
        self.strip.blockSignals(True)
        cur = self.strip.currentRow()
        self.strip.clear()
        for i, s in enumerate(self.segs):
            c = self.clip(s)
            it = QListWidgetItem(QIcon(self._tile(self._thumb(s), i, s)), "")
            it.setData(Qt.UserRole, s["_uid"])
            it.setToolTip(f"{Path(c.path).name}\n{s['src_in']:.2f}–{s['src_out']:.2f} sn\n{s.get('reason', '')}")
            self.strip.addItem(it)
        self.strip.blockSignals(False)
        if self.segs:
            self.strip.setCurrentRow(max(0, min(cur if cur >= 0 else self.cur, len(self.segs) - 1)))
        self._update_totals()

    def _reordered(self, *args):
        order = [self.strip.item(i).data(Qt.UserRole) for i in range(self.strip.count())]
        by = {s["_uid"]: s for s in self.segs}
        self.segs = [by[u] for u in order]
        self.segs[-1]["transition"] = "cut"
        QTimer.singleShot(0, self.refresh_strip)

    def _update_totals(self):
        tot = sum(self.dur(s) for s in self.segs)
        self.total_lbl.setText(f"{len(self.segs)} parça · toplam {tot:.1f} sn")

    def _set_item_text(self):
        it = self.strip.item(self.cur)
        if it:
            s = self.segs[self.cur]
            it.setIcon(QIcon(self._tile(self._thumb(s), self.cur, s)))
        self._update_totals()

    # ------------------------------------------------------------------ seçim ve form
    def _select(self, row: int):
        if row < 0 or row >= len(self.segs):
            return
        self.cur = row
        s = self.segs[row]
        c = self.clip(s)
        widgets = (self.take, self.s_in, self.s_out, self.speed, self.focus_auto, self.focus, self.trans,
                   self.trans_dur, self.pos, self.zoom, self.reverse, self.punch, self.ramp)
        for w in widgets:
            w.blockSignals(True)
        self.clip_lbl.setText(f"{row + 1}. parça — {Path(c.path).name}")
        bits = [f"{c.duration:.1f} sn klip", f"{round(c.fps)} fps", c.orientation]
        if c.takes > 1:
            bits.append(f"sahne {c.scene[1:]}: {c.takes} çekim" + (" (★ en iyi çekim)" if c.best_take else ""))
        self.scene_lbl.setText(" · ".join(bits))
        self.reason_lbl.setText(("Neden: " + s["reason"]) if s.get("reason") else "")
        # çekim seçenekleri: aynı sahnenin çekimleri
        self.take.clear()
        same = [x for x in self.clips.values() if x.scene == c.scene] if c.scene else [c]
        same.sort(key=lambda x: (not x.best_take, Path(x.path).name))
        for x in same:
            self.take.addItem(f"{'★ ' if x.best_take else ''}{Path(x.path).name}  ({x.duration:.1f} sn)", x.id)
        self.take.setCurrentIndex(max(0, self.take.findData(c.id)))
        self.take.setEnabled(len(same) > 1)
        for sp in (self.s_in, self.s_out):
            sp.setRange(0.0, round(c.duration, 2))
        self.s_in.setValue(s["src_in"])
        self.s_out.setValue(s["src_out"])
        self.speed.clear()
        ms = R.min_speed(c)
        for v in SPEEDS:
            if v >= ms - 1e-6:
                self.speed.addItem("Normal" if v == 1 else (f"Ağır çekim ×{v:g}" if v < 1 else f"Hızlı ×{v:g}"), v)
        self.speed.setCurrentIndex(max(0, self.speed.findData(float(s.get("speed") or 1.0))))
        self.speed.setToolTip("" if ms < 1 else "Bu klip 60fps altında çekildiği için ağır çekim yapılamaz")
        z = float(s.get("zoom") or 0.0)
        self.zoom.setCurrentIndex(0 if abs(z) < 1e-3 else (1 if z > 0 else 2))
        self.reverse.setChecked(bool(s.get("reverse")))
        p = float(s.get("punch") or 1.0)
        self.punch.setCurrentIndex(min(range(self.punch.count()), key=lambda k: abs(self.punch.itemData(k) - p)))
        self.ramp.setChecked(bool(s.get("ramp")))
        mismatch = not c.matches_output()
        self.focus_row.setEnabled(True)
        self.focus_auto.setChecked(s.get("focus_x") is None)
        fx = s.get("focus_x")
        self.focus.setValue(int(round((fx if fx is not None else 0.5) * 100)))
        self.focus.setEnabled(s.get("focus_x") is not None)
        self.focus_row.setToolTip("" if mismatch else "Bu klip çıktıyla aynı yönde; kadraj neredeyse hiç kırpılmaz")
        last = row == len(self.segs) - 1
        self.trans.setCurrentIndex(max(0, self.trans.findData(s.get("transition", "cut"))))
        self.trans.setEnabled(not last)
        self.trans_dur.setValue(max(0.1, float(s.get("transition_dur") or 0.4)))
        self.trans_dur.setEnabled(not last and s.get("transition", "cut") != "cut")
        self.pos.setValue(int(s["src_in"] / max(c.duration, 0.01) * 1000))
        for w in widgets:
            w.blockSignals(False)
        self._update_len()
        self._request_preview()

    def _update_len(self):
        s = self.segs[self.cur]
        self.len_lbl.setText(f"ekranda {self.dur(s):.2f} sn")

    def _edit(self, key: str, val):
        if not self.segs:
            return
        s = self.segs[self.cur]
        c = self.clip(s)
        s[key] = val if isinstance(val, bool) else round(float(val), 3)
        if key in ("src_in", "src_out"):
            if s["src_out"] - s["src_in"] < 0.3:
                if key == "src_in":
                    s["src_out"] = min(c.duration, s["src_in"] + 0.3)
                    self.s_out.blockSignals(True)
                    self.s_out.setValue(s["src_out"])
                    self.s_out.blockSignals(False)
                else:
                    s["src_in"] = max(0.0, s["src_out"] - 0.3)
                    self.s_in.blockSignals(True)
                    self.s_in.setValue(s["src_in"])
                    self.s_in.blockSignals(False)
            self.pos.blockSignals(True)
            self.pos.setValue(int(s[key] / max(c.duration, 0.01) * 1000))
            self.pos.blockSignals(False)
            self._debounce.start()
        self._update_len()
        self._set_item_text()

    def _speed_changed(self, _i):
        self._edit("speed", self.speed.currentData())

    def _trans_changed(self, _i):
        s = self.segs[self.cur]
        s["transition"] = self.trans.currentData()
        if s["transition"] != "cut" and not s.get("transition_dur"):
            s["transition_dur"] = 0.4
        self.trans_dur.setEnabled(s["transition"] != "cut")
        self._set_item_text()

    def _focus_changed(self, *_):
        s = self.segs[self.cur]
        auto = self.focus_auto.isChecked()
        self.focus.setEnabled(not auto)
        s["focus_x"] = None if auto else round(self.focus.value() / 100, 2)
        self._debounce.start()

    # çekim değiştir
    def _apply_clip(self, new_id: str):
        s = self.segs[self.cur]
        old = self.clip(s)
        new = self.clips[new_id]
        if new.id == old.id:
            return
        length = s["src_out"] - s["src_in"]
        a = new.best_in if new.best_out - new.best_in >= min(length, new.duration - 0.2) else 0.2
        a = max(0.0, min(a, new.duration - min(length, new.duration - 0.1)))
        s["clip_id"] = new.id
        s["src_in"] = round(a, 2)
        s["src_out"] = round(min(new.duration - 0.03, a + length), 2)
        if (s.get("speed") or 1) < R.min_speed(new):
            s["speed"] = 1.0
        s["focus_x"] = s["focus_y"] = None
        s["reason"] = "Elle değiştirildi"
        self.data["clips"][new.id] = {"path": new.path}
        self.refresh_strip()
        self._select(self.cur)

    def _take_changed(self, _i):
        self._apply_clip(self.take.currentData())

    def _choose_other(self):
        used = {s["clip_id"] for s in self.segs}
        dlg = ClipChooser(self, list(self.clips.values()), used, "Bu parçayı başka bir klible değiştir")
        if dlg.exec() and dlg.chosen():
            self._apply_clip(dlg.chosen())

    def _add_clip(self):
        used = {s["clip_id"] for s in self.segs}
        dlg = ClipChooser(self, list(self.clips.values()), used, "Kurguya klip ekle")
        if not (dlg.exec() and dlg.chosen()):
            return
        c = self.clips[dlg.chosen()]
        if c.id in used and QMessageBox.question(self, "Zaten kullanılıyor",
                                                 "Bu klip kurguda zaten var. Yine de eklensin mi?") != QMessageBox.Yes:
            return
        self._uid += 1
        seg = {"clip_id": c.id, "src_in": c.best_in, "src_out": c.best_out, "role": "body", "reason": "Elle eklendi",
               "transition": "cut", "transition_dur": 0.0, "speed": 1.0, "shot": "", "focus_x": None,
               "focus_y": None, "zoom": 0.0, "reverse": False, "punch": 1.0, "ramp": False, "_uid": self._uid}
        self.data["clips"][c.id] = {"path": c.path}
        pos = self.cur + 1 if self.segs else 0
        self.segs.insert(pos, seg)
        self.cur = pos
        self.refresh_strip()
        self.strip.setCurrentRow(pos)

    def _delete(self):
        if len(self.segs) <= 1:
            return
        self.segs.pop(self.cur)
        self.segs[-1]["transition"] = "cut"
        self.cur = min(self.cur, len(self.segs) - 1)
        self.refresh_strip()
        self.strip.setCurrentRow(self.cur)

    def _make_opening(self):
        if self.cur <= 0 or not self.segs:
            return
        s = self.segs.pop(self.cur)
        for x in self.segs:
            if x.get("role") == "hook":
                x["role"] = "body"
        s["role"] = "hook"
        self.segs.insert(0, s)
        self.segs[-1]["transition"] = "cut"
        self.cur = 0
        self.refresh_strip()
        self.strip.setCurrentRow(0)

    def _move(self, d: int):
        k = self.cur + d
        if 0 <= k < len(self.segs):
            self.segs[self.cur], self.segs[k] = self.segs[k], self.segs[self.cur]
            self.segs[-1]["transition"] = "cut"
            self.cur = k
            self.refresh_strip()
            self.strip.setCurrentRow(k)

    # ------------------------------------------------------------------ önizleme karesi
    def _pos_seconds(self) -> float:
        c = self.clip(self.segs[self.cur])
        return self.pos.value() / 1000 * c.duration

    def _pos_changed(self, _v):
        self._debounce.start()

    def _goto(self, which: str):
        s = self.segs[self.cur]
        c = self.clip(s)
        t = s["src_in"] if which == "in" else max(s["src_in"], s["src_out"] - 0.05)
        self.pos.setValue(int(t / max(c.duration, 0.01) * 1000))

    def _set_mark(self, which: str):
        t = round(self._pos_seconds(), 2)
        (self.s_in if which == "in" else self.s_out).setValue(t)

    def _request_preview(self):
        if not self.segs:
            return
        s = self.segs[self.cur]
        c = self.clip(s)
        t = self._pos_seconds()
        i = min(int(t * R.ANALYSIS_FPS), max(0, len(c.focus_x) - 1))
        fx = s["focus_x"] if s.get("focus_x") is not None else (c.focus_x[i] if c.focus_x else 0.5)
        fy = s["focus_y"] if s.get("focus_y") is not None else (c.focus_y[i] if c.focus_y else 0.5)
        inside = s["src_in"] - 0.01 <= t <= s["src_out"] + 0.01
        self.pos_lbl.setText(f"{t:.2f} sn  ·  parça {s['src_in']:.2f} → {s['src_out']:.2f} sn"
                             + ("" if inside else "  ·  (seçili aralığın dışında)"))
        self.token += 1
        self.grabber.request("preview", self.token, c, t, 720 if self.vertical else 960, fx, fy, self.ow, self.oh)

    def _on_frame(self, tag: str, token: int, img: QImage):
        if tag == "preview":
            if token != self.token:
                return
            pm = QPixmap.fromImage(img).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.preview.setPixmap(pm)
        elif tag.startswith("thumb:"):
            _, cid, t, fx, fy = tag.split(":")
            key = (cid, float(t), None if fx == "None" else float(fx), None if fy == "None" else float(fy))
            pm = QPixmap.fromImage(img).scaled(self.tw, self.th, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.thumb_cache[key] = pm
            for i, s in enumerate(self.segs):
                k2 = (s["clip_id"], round((s["src_in"] + s["src_out"]) / 2, 1), s.get("focus_x"), s.get("focus_y"))
                if k2 == key and self.strip.item(i):
                    self.strip.item(i).setIcon(QIcon(self._tile(pm, i, s)))

    # ------------------------------------------------------------------ kaydet / önizle
    def _plan_data(self) -> dict:
        d = json.loads(json.dumps(self.data))
        segs = []
        for s in self.segs:
            segs.append({k: s.get(k) for k in SEG_FIELDS})
        segs[-1]["transition"] = "cut"
        segs[-1]["transition_dur"] = 0.0
        d["segments"] = segs
        used = {s["clip_id"] for s in segs}
        d["clips"] = {cid: {"path": self.clips[cid].path} for cid in used}
        d.setdefault("meta", {})["_duzenlendi"] = True
        d.setdefault("settings", {})["dongu"] = self.loop.isChecked()
        return d

    def _save_and_render(self):
        backup = self.plan_path.with_name("plan_orijinal.json")
        if not backup.exists():
            shutil.copy2(self.plan_path, backup)
        self.plan_path.write_text(json.dumps(self._plan_data(), ensure_ascii=False, indent=2), encoding="utf-8")
        self.accept()
        self.win.rerender(self.plan_path)

    def _preview_render(self):
        if self.runner:
            return
        tmp = self.plan_path.with_name(".onizleme_plan.json")
        tmp.write_text(json.dumps(self._plan_data(), ensure_ascii=False), encoding="utf-8")
        cmd = [sys.executable, str(APP_DIR / "reelcut.py"), "--render", str(tmp), "--onizleme"]
        if IS_MAC:
            cmd.append("--hw")
        self.preview_video = None
        self.b_prev.setEnabled(False)
        self.b_save.setEnabled(False)
        self.status.setText("Önizleme hazırlanıyor…")
        self.runner = Runner()
        self.runner.event.connect(self._prev_event)
        self.runner.done.connect(self._prev_done)
        self.runner.start(cmd, self.win._env())

    def _prev_event(self, ev: dict):
        if ev.get("k") == "parca":
            self.status.setText(f"Önizleme hazırlanıyor… parça {ev['done']}/{ev['total']}")
        elif ev.get("k") == "birlestir":
            self.status.setText("Önizleme birleştiriliyor…")
        elif ev.get("k") == "onizleme":
            self.preview_video = Path(ev["video"])
        elif ev.get("k") == "hata":
            self.status.setText("Önizleme hatası: " + ev.get("mesaj", "")[:200])

    def _prev_done(self, code: int):
        self.runner = None
        self.b_prev.setEnabled(True)
        self.b_save.setEnabled(True)
        if code == 0 and self.preview_video and self.preview_video.exists():
            self.status.setText("Önizleme açıldı (yarım çözünürlük, asıl dosyalar değişmedi).")
            open_path(self.preview_video)
        elif code != 0 and not self.status.text().startswith("Önizleme hatası"):
            self.status.setText("Önizleme üretilemedi.")

    def reject(self):
        if self.runner:
            self.runner.stop()
        super().reject()
