#!/usr/bin/env python3
"""
ReelCut — kısa kliplerden otomatik Reel / TikTok / YouTube kurgusu.

Kullanım:
    python3 reelcut.py <klip_klasörü> [-f reel|tiktok|shorts|youtube|kare] [-t yemek|gezi|mekan|vlog|...]
                       [--4k] [-d 30] [--brief "..."]
    (platform ve kurgu tipi ayarları: kurgu_tipleri.py)
    python3 reelcut.py --render <çıktı_klasörü>/plan.json      # plan.json'u elle düzenleyip yeniden üret

Çıktılar (çıktı klasöründe):
    <platform>.mp4    reel 1080x1920 / youtube 1920x1080 / kare 1080x1080 (fps, kalite, codec seçilebilir; sessiz)
    <format>.fcpxml   DaVinci Resolve > File > Import > Timeline ile açılır (orijinal kliplere bağlı)
    plan.json     Kurgu planı (sıra, giriş/çıkış saniyeleri, geçişler) — düzenlenebilir
    rapor.md      Hangi klip neden seçildi, hook metni ve açıklama önerisi
"""

from __future__ import annotations

import re
import argparse
import base64
import concurrent.futures as cf
import hashlib
import io
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape
from urllib.parse import quote

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kurgu_tipleri import PLATFORMS, STYLES, shot_range, default_duration  # noqa: E402

VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".mts", ".avi", ".mkv"}
OUT_W, OUT_H, OUT_FPS = 1080, 1920, 30
FORMAT = "reel"
STYLE = "otomatik"
QUALITY = "yuksek"
CODEC = "h264"
FPS_CHOICES = [24, 25, 30, 50, 60]

QUALITIES = {
    #             x264 CRF, x265 CRF, preset, Mac donanım bitrate (1080p30 için Mbps), ProRes profili
    "taslak":   {"crf": 26, "crf265": 30, "preset": "veryfast", "mbps": 6,  "prores": 0,
                 "label": "Taslak — hızlı önizleme, küçük dosya"},
    "standart": {"crf": 20, "crf265": 24, "preset": "medium",   "mbps": 12, "prores": 2,
                 "label": "Standart — sosyal medya için yeterli"},
    "yuksek":   {"crf": 17, "crf265": 21, "preset": "slow",     "mbps": 18, "prores": 3,
                 "label": "Yüksek — önerilen (Instagram/YouTube yeniden sıkıştırmasına dayanıklı)"},
    "maksimum": {"crf": 14, "crf265": 18, "preset": "slow",     "mbps": 30, "prores": 3,
                 "label": "Maksimum — arşiv/master, büyük dosya"},
}
CODECS = {
    "h264":   {"ext": "mp4", "label": "H.264 — her yerde oynar (önerilen)"},
    "hevc":   {"ext": "mp4", "label": "HEVC/H.265 — aynı kalitede ~%40 daha küçük dosya"},
    "prores": {"ext": "mov", "label": "ProRes 422 — Resolve/montaj için master, çok büyük dosya"},
}


def set_output(fps: int = 30, quality: str = "yuksek", codec: str = "h264") -> None:
    global OUT_FPS, QUALITY, CODEC
    OUT_FPS, QUALITY, CODEC = int(fps), quality, codec


def pick_auto_fps(clips) -> int:
    """'otomatik': kliplerin çoğunluğunun kare hızına en yakın standart değer."""
    vals = [min(FPS_CHOICES, key=lambda f: abs(f - c.fps)) for c in clips]
    best = max(set(vals), key=vals.count) if vals else 30
    return min(best, 60)


def set_format(fmt: str, k4: bool = False, style: str = "otomatik") -> None:
    global OUT_W, OUT_H, FORMAT, STYLE
    STYLE = style
    w, h = PLATFORMS[fmt]["w"], PLATFORMS[fmt]["h"]
    OUT_W, OUT_H, FORMAT = (w * 2, h * 2, fmt) if k4 else (w, h, fmt)
ANALYSIS_FPS = 4
ANALYSIS_W = 160
DEFAULT_MODEL = "claude-sonnet-5-5"
IS_MAC = platform.system() == "Darwin"

TRANSITIONS = {
    # plan adı      : (ffmpeg xfade adı, Resolve'daki karşılığı)
    "cut":        (None, None),
    "dissolve":   ("fade", "Cross Dissolve"),
    "fadeblack":  ("fadeblack", "Dip to Color Dissolve"),
    "fadewhite":  ("fadewhite", "Dip to Color Dissolve"),
    "slideleft":  ("slideleft", "Cross Dissolve"),
    "slideup":    ("slideup", "Cross Dissolve"),
    "zoomin":     ("zoomin", "Cross Dissolve"),
    "smoothleft": ("smoothleft", "Cross Dissolve"),
    "circleopen": ("circleopen", "Cross Dissolve"),
}


def log(msg: str) -> None:
    print(msg, flush=True)


LOCK_NAME = "calisiyor.json"


def take_lock(folder: Path) -> None:
    """Klasörde çalışan bir iş olduğunu işaretler (uygulama, arkada kalmış işleri bununla bulur)."""
    import atexit
    import signal as _signal
    d = folder / ".reelcut_cache"
    d.mkdir(parents=True, exist_ok=True)
    lock = d / LOCK_NAME
    lock.write_text(json.dumps({"pid": os.getpid(), "start": time.strftime("%H:%M"), "folder": str(folder)}))

    def release(*_):
        try:
            if json.loads(lock.read_text()).get("pid") == os.getpid():
                lock.unlink()
        except (OSError, ValueError):
            pass
    atexit.register(release)
    # durdurulunca (SIGTERM) temiz çık: kilit kalksın
    _signal.signal(_signal.SIGTERM, lambda *_: sys.exit(143))


def gui(kind: str, **data) -> None:
    """Uygulama penceresi için makine okunur ilerleme olayı (sadece pencereden çalıştırılınca)."""
    if os.environ.get("REELCUT_GUI"):
        print("@@" + json.dumps({"k": kind, **data}, ensure_ascii=False), flush=True)


def die(msg: str) -> None:
    gui("hata", mesaj=str(msg))
    print(f"\nHATA: {msg}", file=sys.stderr)
    sys.exit(1)


# --------------------------------------------------------------------------- ffmpeg yardımcıları

def check_tools() -> None:
    for t in ("ffmpeg", "ffprobe"):
        if not shutil.which(t):
            die(f"'{t}' bulunamadı. Kurulum: brew install ffmpeg")


_FILTERS_CACHE: str | None = None


def has_filter(name: str) -> bool:
    global _FILTERS_CACHE
    if _FILTERS_CACHE is None:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
        _FILTERS_CACHE = r.stdout
    return f" {name} " in _FILTERS_CACHE


def _hdr_lut(transfer: str) -> Path:
    """HDR (HLG ya da PQ, BT.2020) → SDR (BT.709) 3D LUT dosyası üretir. zscale olmayan ffmpeg'lerde
    (ör. Homebrew'un güncel ffmpeg'i) iPhone HDR videolarını doğru renge çevirmek için kullanılır.
    Yaklaşım (ITU-R BT.2408): HDR referans beyazı (203 nit) SDR beyazına oturur, daha parlak ışıklar
    yumuşak bir eğriyle sıkıştırılır; renkler BT.2020'den BT.709'a dönüştürülür."""
    import tempfile
    name = "hlg" if transfer == "arib-std-b67" else "pq"
    out = Path(tempfile.gettempdir()) / f"reelcut_{name}_to_sdr_v1.cube"
    if out.exists():
        return out
    n = 33
    v = np.linspace(0.0, 1.0, n)
    b_, g_, r_ = np.meshgrid(v, v, v, indexing="ij")          # .cube: kırmızı en hızlı değişir
    rgb = np.stack([r_, g_, b_], axis=-1).reshape(-1, 3)
    if name == "hlg":
        a, b, c = 0.17883277, 0.28466892, 0.55991073
        e = np.where(rgb <= 0.5, rgb ** 2 / 3.0, (np.exp((rgb - c) / a) + b) / 12.0)   # sahne ışığı 0-1
        ys = e @ np.array([0.2627, 0.6780, 0.0593])
        nits = 1000.0 * np.power(np.maximum(ys, 1e-6), 0.2)[:, None] * e               # OOTF (γ=1.2, 1000 nit)
    else:
        m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
        p = np.power(rgb, 1 / m2)
        nits = 10000.0 * np.power(np.maximum(p - c1, 0) / (c2 - c3 * p), 1 / m1)
    lin = nits / 203.0                                                                   # 1.0 = SDR beyazı
    m = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]])
    lin = np.clip(lin @ m.T, 0.0, None)                                                  # BT.2020 → BT.709
    mx = lin.max(axis=1, keepdims=True)
    knee = 0.75
    mapped = np.where(mx <= knee, mx, knee + (1 - knee) * (1 - np.exp(-(mx - knee) / (1 - knee))))
    lin = np.where(mx > 1e-9, lin * mapped / np.maximum(mx, 1e-9), lin)                  # ton eşleme (renk korunur)
    sdr = np.power(np.clip(lin, 0.0, 1.0), 1 / 2.4)                                      # BT.1886 ekran kodlaması
    lines = [f"TITLE \"ReelCut {name.upper()} to SDR\"", f"LUT_3D_SIZE {n}"]
    lines += [f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in sdr]
    out.write_text("\n".join(lines) + "\n")
    return out


def hdr_filter(c: "ClipInfo | None" = None) -> str:
    """iPhone HDR (HLG / Dolby Vision) ya da PQ görüntüyü normal SDR'a çevirir; yoksa soluk görünür.
    ffmpeg'de zscale varsa onu, yoksa (Homebrew ffmpeg'inde olduğu gibi) kendi renk tablomuzu kullanır."""
    if has_filter("zscale") and has_filter("tonemap") and not os.environ.get("REELCUT_LUT_HDR"):
        return ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
                "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    if not has_filter("lut3d"):
        return ""
    trc = getattr(c, "trc", "") or "arib-std-b67"
    lut = _hdr_lut(trc)
    return ("scale=in_color_matrix=bt2020:in_range=tv:out_range=pc,format=gbrp16le,"
            f"lut3d=file='{lut}':interp=tetrahedral,"
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv")


def hwaccel_args() -> list[str]:
    return ["-hwaccel", "videotoolbox"] if IS_MAC else []


@dataclass
class ClipInfo:
    id: str
    path: str
    duration: float
    width: int            # ekranda göründüğü (döndürme uygulanmış) genişlik
    height: int
    fps: float
    hdr: bool
    has_audio: bool
    creation_time: str | None
    codec: str
    fps_rational: str = "30/1"
    trc: str = ""            # renk aktarım eğrisi (HLG: arib-std-b67, PQ: smpte2084)
    rotation: int = 0        # dosyadaki döndürme bilgisi (iPhone dikey videoları: -90)
    tc_start: float = 0.0   # gömülü timecode (Blackmagic Camera vb.) — Resolve için
    # analiz sonuçları
    sharp: list[float] = field(default_factory=list)
    motion: list[float] = field(default_factory=list)
    bright: list[float] = field(default_factory=list)
    quality: float = 0.0
    best_in: float = 0.0
    best_out: float = 0.0
    sheet_times: list[float] = field(default_factory=list)
    focus_x: list[float] = field(default_factory=list)   # kare başı ana konu konumu (0=sol, 1=sağ)
    focus_y: list[float] = field(default_factory=list)   # (0=üst, 1=alt)
    faces: list[int] = field(default_factory=list)       # kare başı yüz sayısı
    sig: dict = field(default_factory=dict)              # görsel imza (tekrar çekim tespiti)
    shift: list = field(default_factory=list)            # kare çifti başına kamera kayması [dx, dy]
    resid: list = field(default_factory=list)            # kare çifti başına konu hareketi
    scene: str = ""                                      # sahne grubu (aynı sahnenin tekrar çekimleri)
    takes: int = 1
    best_take: bool = True

    def matches_output(self) -> bool:
        """Klip çıktı formatıyla aynı yönde mi (kırpınca fazla görüntü kaybetmez)?"""
        return abs(math.log((self.width / self.height) / (OUT_W / OUT_H))) < 0.45

    @property
    def orientation(self) -> str:
        if self.height > self.width * 1.1:
            return "dikey"
        if self.width > self.height * 1.1:
            return "yatay"
        return "kare"


def probe(path: Path, cid: str) -> ClipInfo | None:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True)
    if r.returncode != 0:
        log(f"  ! okunamadı, atlanıyor: {path.name}")
        return None
    d = json.loads(r.stdout)
    vs = [s for s in d.get("streams", []) if s.get("codec_type") == "video"
          and s.get("disposition", {}).get("attached_pic", 0) == 0]
    if not vs:
        return None
    v = vs[0]
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    if "rotate" in (v.get("tags") or {}):
        rot = int(float(v["tags"]["rotate"]))
    if abs(rot) % 180 == 90:
        w, h = h, w
    dur = float(v.get("duration") or d.get("format", {}).get("duration") or 0)
    if dur <= 0.3:
        log(f"  ! çok kısa, atlanıyor: {path.name}")
        return None
    fr = v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1"
    try:
        num, den = (int(x) for x in fr.split("/"))
        fps = num / den if den else 30.0
    except Exception:
        fps, num, den = 30.0, 30, 1
    if not (1 < fps < 1000):
        fps, num, den = 30.0, 30, 1
    trc = (v.get("color_transfer") or "").lower()
    tags = {**(d.get("format", {}).get("tags") or {}), **(v.get("tags") or {})}
    ctime = (tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time"))
    tc = None
    for st in d.get("streams", []):
        tc = tc or (st.get("tags") or {}).get("timecode")
    tc = tc or tags.get("timecode")
    tc_start = 0.0
    if tc:
        try:
            hh, mm, ss, ff = (int(x) for x in tc.replace(";", ":").split(":"))
            nominal = max(1, round(num / den if den else 30))
            frames = ((hh * 60 + mm) * 60 + ss) * nominal + ff
            tc_start = float(Fraction(frames * den, num)) if den else frames / 30
        except Exception:
            tc_start = 0.0
    return ClipInfo(
        id=cid, path=str(path.resolve()), duration=dur, width=w, height=h, fps=fps,
        hdr=trc in ("arib-std-b67", "smpte2084"), trc=trc, rotation=rot,
        has_audio=any(s.get("codec_type") == "audio" for s in d.get("streams", [])),
        creation_time=ctime, codec=v.get("codec_name", "?"), fps_rational=f"{num}/{den}",
        tc_start=tc_start,
    )


# --------------------------------------------------------------------------- odak (akıllı kırpma) analizi

FOCUS_W = 640          # odak/yüz analizi çözünürlüğü (netlik vb. metrikler bunun 1/4'ünde hesaplanır)
_FACE = None


def _face_detector():
    """OpenCV yüz dedektörü (yüklü değilse None → sadece görsel dikkat + hareket kullanılır)."""
    global _FACE
    if _FACE is None:
        try:
            import cv2
            _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            if _FACE.empty():
                _FACE = False
        except Exception:
            _FACE = False
    return _FACE or None


def _box_blur(a: np.ndarray, r: int) -> np.ndarray:
    if r <= 0:
        return a
    k = 2 * r + 1
    p = np.pad(a, r, mode="edge")
    c = p.cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def _saliency(img: np.ndarray) -> np.ndarray:
    """Spektral artık yöntemi: görüntüde göze çarpan (farklı, dikkat çeken) bölgeler."""
    f = np.fft.fft2(img)
    log_amp = np.log(np.abs(f) + 1e-6)
    resid = log_amp - _box_blur(log_amp, 1)
    sal = np.abs(np.fft.ifft2(np.exp(resid + 1j * np.angle(f)))) ** 2
    sal = _box_blur(sal, 2)
    return sal / (sal.max() + 1e-9)


def compute_focus(frames: np.ndarray) -> tuple[list[float], list[float], list[int]]:
    """Her karede ana konunun merkezi (0-1) ve yüz sayısı. Yüzler > hareket ≈ görsel dikkat."""
    n, h, w = frames.shape
    sw = 64
    sh = max(8, int(round(sw * h / w)))
    ys = (np.arange(sh) + 0.5) / sh
    xs = (np.arange(sw) + 0.5) / sw
    gy, gx = np.meshgrid(ys, xs, indexing="ij")
    center_bias = np.exp(-(((gx - 0.5) ** 2) / 0.18 + ((gy - 0.5) ** 2) / 0.18))
    det = _face_detector()
    fx, fy, nf = [], [], []
    prev = None
    for i in range(n):
        fr = frames[i]
        small = np.asarray(Image.fromarray(fr.astype(np.uint8)).resize((sw, sh), Image.BILINEAR), np.float32) / 255
        sal = _saliency(small)
        mot = np.zeros_like(small) if prev is None else _box_blur(np.abs(small - prev), 2)
        prev = small
        mot = mot / (mot.max() + 1e-9) if mot.max() > 0.02 else mot * 0
        wmap = 0.55 * sal + 0.45 * mot
        faces = []
        if det is not None:
            try:
                faces = det.detectMultiScale(fr.astype(np.uint8), scaleFactor=1.15, minNeighbors=5,
                                             minSize=(max(24, w // 40), max(24, w // 40)))
            except Exception:
                faces = []
        for (x, y, fw, fh) in faces:
            cx, cy = (x + fw / 2) / w, (y + fh / 2) / h
            s = max(fw / w, 0.04)
            wmap = wmap + 3.0 * np.exp(-(((gx - cx) ** 2) + ((gy - cy) ** 2)) / (2 * (1.5 * s) ** 2))
        wmap = wmap * (0.35 + 0.65 * center_bias)
        thr = np.quantile(wmap, 0.85)
        m = np.where(wmap >= thr, wmap - thr, 0)
        tot = m.sum()
        if tot <= 1e-9:
            fx.append(0.5); fy.append(0.5)
        else:
            fx.append(round(float((m * gx).sum() / tot), 3))
            fy.append(round(float((m * gy).sum() / tot), 3))
        nf.append(int(len(faces)))
    return fx, fy, nf


def _median(a: np.ndarray, k: int) -> np.ndarray:
    if len(a) < 3:
        return a
    r = k // 2
    p = np.pad(a, r, mode="edge")
    return np.array([np.median(p[i:i + k]) for i in range(len(a))])


def focus_keyframes(c: "ClipInfo", a: float, b: float, speed: float, axis: str,
                    override: float | None) -> list[tuple[float, float]]:
    """Segmentin kırpma merkezi için (ekran saniyesi, 0-1 konum) anahtar kareleri.
    Konu az hareket ediyorsa sabit kadraj (daha profesyonel görünür), çok hareket ediyorsa yumuşak kaydırma."""
    vals = c.focus_x if axis == "x" else c.focus_y
    L = (b - a) / speed
    if not vals:
        return [(0.0, override if override is not None else 0.5)]
    i0 = max(0, int(a * ANALYSIS_FPS))
    i1 = min(len(vals), int(math.ceil(b * ANALYSIS_FPS)) + 1)
    seg = np.array(vals[i0:i1] or vals[-1:], dtype=float)
    seg = _median(seg, 5)
    # hareketli ortalama ile yumuşat
    k = min(len(seg), 7)
    if k >= 3:
        seg = np.convolve(np.pad(seg, k // 2, mode="edge"), np.ones(k) / k, mode="valid")[: len(seg)]
    mean = float(seg.mean())
    if override is not None and abs(override - mean) > 0.15:
        seg = seg + (override - mean)          # AI/kullanıcı konumu öncelikli, yerel hareketi koru
        mean = override
    seg = np.clip(seg, 0.0, 1.0)
    if float(seg.max() - seg.min()) < 0.12 or L < 1.2:
        return [(0.0, round(float(np.clip(mean, 0, 1)), 3))]
    # 0.5 sn aralıklı anahtar kareler (ekran zamanında)
    times = np.arange(len(seg)) / ANALYSIS_FPS + i0 / ANALYSIS_FPS     # kaynak zamanı
    kf = []
    t = 0.0
    while t <= L + 1e-6:
        src = a + t * speed
        kf.append((round(t, 3), round(float(np.interp(src, times, seg)), 3)))
        t += 0.5
    if kf[-1][0] < L:
        kf.append((round(L, 3), round(float(np.interp(b, times, seg)), 3)))
    # kaydırma hızını sınırla (saniyede en fazla kadrajın %25'i)
    out = [kf[0]]
    for t, v in kf[1:]:
        pt, pv = out[-1]
        lim = 0.25 * (t - pt)
        out.append((t, round(pv + max(-lim, min(lim, v - pv)), 3)))
    return out


def piecewise_expr(kf: list[tuple[float, float]]) -> str:
    """Anahtar karelerden ffmpeg zaman ifadesi (doğrusal ara değer)."""
    if len(kf) == 1:
        return f"{kf[0][1]}"
    expr = f"{kf[-1][1]}"
    for (t0, v0), (t1, v1) in reversed(list(zip(kf[:-1], kf[1:]))):
        dt = max(t1 - t0, 1e-3)
        expr = f"if(lt(t,{t1}),{v0}+({v1 - v0:.4f})*(t-{t0})/{dt:.4f},{expr})"
    return expr


# --------------------------------------------------------------------------- aynı sahnenin tekrar çekimleri

def frame_signature(frames: list[Image.Image]) -> dict:
    """Klibin görsel imzası: kadraj yapısı (16x16 gri, normalize) + renk dağılımı (4x4x4 histogram)."""
    g, h = [], []
    for im in frames:
        a = np.asarray(im.convert("L").resize((16, 16), Image.BILINEAR), np.float32).ravel()
        a = (a - a.mean()) / (a.std() + 1e-6)
        g.append([round(float(x), 2) for x in a])
        rgb = np.asarray(im.convert("RGB").resize((48, 48), Image.BILINEAR)) // 64
        idx = rgb[..., 0] * 16 + rgb[..., 1] * 4 + rgb[..., 2]
        hist = np.bincount(idx.ravel(), minlength=64).astype(np.float32)
        h.append([round(float(x), 4) for x in hist / hist.sum()])
    return {"g": g, "h": h}


def take_similarity(a: "ClipInfo", b: "ClipInfo") -> float:
    """0-1 arası benzerlik: iki klibin en çok benzeyen kareleri üzerinden kadraj + renk."""
    if not a.sig or not b.sig or a.orientation != b.orientation:
        return 0.0
    ga, gb = np.array(a.sig["g"]), np.array(b.sig["g"])
    ha, hb = np.array(a.sig["h"]), np.array(b.sig["h"])
    struct = float((ga @ gb.T / ga.shape[1]).max())
    color = float(np.minimum(ha[:, None, :], hb[None, :, :]).sum(-1).max())
    return 0.6 * max(0.0, struct) + 0.4 * color


def _capture_seconds(c: "ClipInfo") -> float | None:
    from datetime import datetime
    if not c.creation_time:
        return None
    t = c.creation_time.strip().replace("Z", "+00:00")
    for cut in (None, 19):
        try:
            return datetime.fromisoformat(t if cut is None else t[:cut]).timestamp()
        except ValueError:
            continue
    return None


def group_takes(clips: list["ClipInfo"]) -> list[list["ClipInfo"]]:
    """Art arda çekilmiş, birbirine çok benzeyen klipleri aynı sahne grubunda toplar.
    Sadece çekim sırasında yakın klipler (en fazla 6 klip arayla) karşılaştırılır; böylece farklı
    zamanlarda çekilmiş benzer sahneler yanlışlıkla birleşmez."""
    order = sorted(clips, key=lambda c: (_capture_seconds(c) or 0, Path(c.path).name))
    parent = list(range(len(order)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(order)):
        for j in range(i + 1, min(len(order), i + 7)):
            sim = take_similarity(order[i], order[j])
            ti, tj = _capture_seconds(order[i]), _capture_seconds(order[j])
            close = ti is not None and tj is not None and abs(tj - ti) < 300
            if sim >= 0.80 or (close and sim >= 0.70):
                parent[find(j)] = find(i)
    groups: dict[int, list] = {}
    for i, c in enumerate(order):
        groups.setdefault(find(i), []).append(c)
    result = []
    for n, members in enumerate(groups.values(), 1):
        members.sort(key=lambda c: c.quality + 3 * (max(c.faces) if c.faces else 0), reverse=True)
        for k, c in enumerate(members):
            c.scene = f"S{n:02d}"
            c.takes = len(members)
            c.best_take = k == 0
        result.append(members)
    return result


# --------------------------------------------------------------------------- kamera ve konu hareketi
#  Eski "hareket" ölçümü (kareler arası piksel farkı) el titremesini ve ayrıntılı dokuları hareket sanıyordu.
#  Burada iki kare arasındaki kamera kayması faz korelasyonuyla bulunur; kayma düzeltildikten sonra kalan
#  fark "konu hareketi" sayılır (dokuya göre normalize edilir).

def _phase_shift(a: np.ndarray, b: np.ndarray, win: np.ndarray) -> tuple[float, float]:
    Fa = np.fft.fft2(a * win)
    Fb = np.fft.fft2(b * win)
    X = Fa * np.conj(Fb)
    X /= np.abs(X) + 1e-9
    r = np.fft.ifft2(X).real
    h, w = r.shape
    iy, ix = np.unravel_index(int(np.argmax(r)), r.shape)
    c = r[iy, ix]

    def sub(l, rr):
        den = 2 * (l - 2 * c + rr)
        return (l - rr) / den if abs(den) > 1e-9 else 0.0
    dx = ix + sub(r[iy, (ix - 1) % w], r[iy, (ix + 1) % w])
    dy = iy + sub(r[(iy - 1) % h, ix], r[(iy + 1) % h, ix])
    if dx > w / 2:
        dx -= w
    if dy > h / 2:
        dy -= h
    return -dx, -dy


def camera_motion(frames: np.ndarray) -> tuple[list, list]:
    """Kare çiftleri için kamera kayması [dx, dy] (kare genişliği oranı) ve konu hareketi."""
    n, h, w = frames.shape
    if n < 2:
        return [[0.0, 0.0]], [0.0]
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    shifts, resid = [], []
    m = max(2, w // 20)
    for i in range(1, n):
        a, b = frames[i - 1], frames[i]
        dx, dy = _phase_shift(a, b, win)
        shifts.append([round(dx / w, 4), round(dy / w, 4)])
        bb = np.roll(np.roll(b, int(round(-dy)), 0), int(round(-dx)), 1)
        da = float(np.abs(a[m:-m, m:-m] - bb[m:-m, m:-m]).mean())
        gy, gx = np.gradient(a)
        tex = float(np.hypot(gx, gy)[m:-m, m:-m].mean()) + 1.0
        resid.append(round(da / tex, 3))
    return shifts, resid


def window_motion(c: "ClipInfo", a: float, b: float, speed: float = 1.0) -> dict:
    """Bir aralığın hareket özeti. cam: saniyede net kamera yolu (kare genişliği oranı), jit: titreme,
    subj: konu hareketi. kind: static / slow / dynamic."""
    if not c.shift:
        return {"cam": 0.0, "jit": 0.0, "subj": 0.0, "kind": "unknown", "dx": 0.0, "dy": 0.0}
    i0 = max(0, int(a * ANALYSIS_FPS))
    i1 = min(len(c.shift), max(i0 + 1, int(math.ceil(b * ANALYSIS_FPS))))
    sh = np.array(c.shift[i0:i1] or c.shift[-1:], dtype=float)
    rs = np.array(c.resid[i0:i1] or c.resid[-1:], dtype=float)
    secs = max(len(sh) / ANALYSIS_FPS, 1e-3)
    cam = float(np.linalg.norm(sh.sum(0))) / secs * speed           # ekranda görünen hız
    path = float(np.linalg.norm(sh, axis=1).sum()) / secs * speed
    jit = max(0.0, path - cam)
    subj = float(rs.mean()) * speed
    if cam < 0.04 and subj < 0.9 and jit < 0.08:
        kind = "static"
    elif cam < 0.25 and subj < 1.35 and jit < 0.15:
        kind = "slow"
    else:
        kind = "dynamic"
    dx, dy = (sh.sum(0) / secs * speed).tolist()
    return {"cam": round(cam, 3), "jit": round(jit, 3), "subj": round(subj, 2), "kind": kind,
            "dx": round(dx, 3), "dy": round(dy, 3)}


def motion_pass(clips: list["ClipInfo"], cache_dir: Path) -> None:
    """Önbellekte kamera hareketi verisi olmayan klipler için sadece bu ölçümü yapar (yüz bulma vb. tekrarlanmaz)."""
    todo = [c for c in clips if not c.shift]
    if not todo:
        return
    log(f"  Kamera hareketi ölçülüyor ({len(todo)} klip)…")

    def work(c):
        aw = ANALYSIS_W
        ah = int(round(aw * c.height / c.width / 2)) * 2
        buf = np.frombuffer(decode_small_frames(c, aw, ah, ["format=gray"]), dtype=np.uint8)
        n = len(buf) // (aw * ah)
        if n >= 2:
            c.shift, c.resid = camera_motion(buf[: n * aw * ah].reshape(n, ah, aw).astype(np.float32))
        else:
            c.shift, c.resid = [[0.0, 0.0]], [0.0]
        jf = cache_dir / f"{cache_key(Path(c.path))}.json"
        try:
            d = json.loads(jf.read_text())
            d.update({"shift": c.shift, "resid": c.resid})
            jf.write_text(json.dumps(d))
        except (OSError, ValueError):
            pass
        return c

    workers = max(1, min(4, (os.cpu_count() or 4) // 2, int(total_ram_gb() // 4)))
    with cf.ThreadPoolExecutor(workers) as ex:
        for i, _ in enumerate(cf.as_completed([ex.submit(work, c) for c in todo]), 1):
            gui("analiz", done=i, total=len(todo))


def rank_quality(clips: list["ClipInfo"]) -> None:
    """Kalite puanı iPhone 4K görüntülerinde hep tavana vuruyordu; klasör içinde sıralamaya çevrilir (40-100)."""
    if len(clips) < 2:
        return
    order = sorted(clips, key=lambda c: (c.quality, float(np.mean(np.log1p(c.sharp))) if c.sharp else 0))
    for i, c in enumerate(order):
        c.quality = round(40 + 60 * i / (len(order) - 1), 1)


# --------------------------------------------------------------------------- yerel görüntü analizi

def _laplacian_var(img: np.ndarray) -> float:
    lap = (-4 * img[1:-1, 1:-1] + img[:-2, 1:-1] + img[2:, 1:-1] + img[1:-1, :-2] + img[1:-1, 2:])
    return float(lap.var())


def _rotation_filters(c: ClipInfo) -> list[str]:
    """Dosyadaki döndürme bilgisini filtreye çevirir (ffmpeg'in kendi otomatik döndürmesiyle aynı mantık)."""
    theta = (-int(c.rotation)) % 360
    return {90: ["transpose=clock"], 180: ["hflip", "vflip"], 270: ["transpose=cclock"]}.get(theta, [])


def small_frame_commands(c: ClipInfo, aw: int, ah: int, post: list[str], scaler: str = "scale_vt") -> list[list[str]]:
    """Analiz kareleri için denenecek ffmpeg komutları, hızlıdan yavaşa:
    1) Mac grafik birimi: çöz + küçült GPU'da, belleğe saniyede sadece 4 küçük kare iner (4K/60fps'te çok hızlı)
    2) donanımla çöz, işlemcide küçült   3) tamamen yazılım."""
    cmds = []
    rotf = _rotation_filters(c)
    swap = bool(rotf) and rotf[0].startswith("transpose")
    sw_, sh_ = (ah, aw) if swap else (aw, ah)          # GPU, döndürmeden önceki (kodlanmış) yönde küçültür
    if scaler != "scale_vt" or (IS_MAC and has_filter("scale_vt")):
        if scaler == "scale_vt":
            pre = ["-hwaccel", "videotoolbox", "-hwaccel_output_format", "videotoolbox_vld"]
            vf = [f"fps={ANALYSIS_FPS}", f"scale_vt=w={sw_}:h={sh_}", "hwdownload", "format=nv12|p010le"]
        else:                                           # aynı mantığın yazılım hâli (test için)
            pre = []
            vf = [f"fps={ANALYSIS_FPS}", f"scale={sw_}:{sh_}"]
        cmds.append(["ffmpeg", "-v", "error", *pre, "-noautorotate", "-i", c.path, "-an",
                     "-vf", ",".join(vf + rotf + [f"scale={aw}:{ah}"] + post), "-f", "rawvideo", "-"])
    base_vf = ",".join([f"fps={ANALYSIS_FPS}", f"scale={aw}:{ah}"] + post)
    if hwaccel_args():
        cmds.append(["ffmpeg", "-v", "error", "-threads", "4", *hwaccel_args(), "-i", c.path, "-an",
                     "-vf", base_vf, "-f", "rawvideo", "-"])
    cmds.append(["ffmpeg", "-v", "error", "-threads", "4", "-i", c.path, "-an", "-vf", base_vf, "-f", "rawvideo", "-"])
    return cmds


def decode_small_frames(c: ClipInfo, aw: int, ah: int, post: list[str]) -> bytes:
    expected = max(1, int(c.duration * ANALYSIS_FPS * 0.6))
    out = b""
    for cmd in small_frame_commands(c, aw, ah, post):
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode == 0 and len(r.stdout) // (aw * ah) >= expected:
            return r.stdout
        out = r.stdout if len(r.stdout) > len(out) else out
    return out


def analyze_clip(c: ClipInfo) -> None:
    """Saniyede 4 kare örnekleyip netlik, hareket, parlaklık ve ana konunun yerini ölçer."""
    aw = FOCUS_W
    ah = int(round(aw * c.height / c.width / 8)) * 8
    post = (["", hdr_filter(c)] if (c.hdr and hdr_filter(c)) else [""])[1:] + ["format=gray"]
    buf = np.frombuffer(decode_small_frames(c, aw, ah, post), dtype=np.uint8)
    n = len(buf) // (aw * ah)
    if n == 0:
        c.sharp, c.motion, c.bright = [0.0], [0.0], [0.0]
        c.focus_x, c.focus_y, c.faces = [0.5], [0.5], [0]
    else:
        big = buf[: n * aw * ah].reshape(n, ah, aw)
        c.focus_x, c.focus_y, c.faces = compute_focus(big)
        frames = big.astype(np.float32).reshape(n, ah // 4, 4, aw // 4, 4).mean(axis=(2, 4))
        c.shift, c.resid = camera_motion(frames)
        c.sharp = [_laplacian_var(f) for f in frames]
        c.bright = [float(f.mean()) for f in frames]
        c.motion = [0.0] + [float(np.abs(frames[i] - frames[i - 1]).mean()) for i in range(1, n)]
        if n > 1:
            c.motion[0] = c.motion[1]

    sharp = np.array(c.sharp)
    motion = np.array(c.motion)
    bright = np.array(c.bright)
    # kare başı skor: netlik + biraz hareket iyi, aşırı sarsıntı / karanlık / patlamış ışık kötü
    s_norm = np.clip(np.log1p(sharp) / 7.0, 0, 1.2)
    m_good = np.clip(motion / 12.0, 0, 1) - np.clip((motion - 35) / 30.0, 0, 1)
    expo = 1 - np.clip(np.abs(bright - 125) / 125, 0, 1) ** 2
    score = 0.55 * s_norm + 0.25 * m_good + 0.20 * expo
    c.quality = round(min(100.0, float(np.percentile(score, 70)) * 100), 1)

    # en iyi pencere (varsayılan 2.5 sn) — kayıt başı/sonundaki sallantıyı atla
    win = min(2.5, max(0.5, c.duration - 0.6))
    wn = max(1, int(win * ANALYSIS_FPS))
    lo = int(0.3 * ANALYSIS_FPS)
    last = len(score) - int(0.3 * ANALYSIS_FPS) - wn
    best_i = lo
    if last >= lo:
        cs = np.concatenate([[0.0], np.cumsum(score)])
        means = [(cs[i + wn] - cs[i]) / wn for i in range(lo, last + 1)]
        best_i = lo + int(np.argmax(means))
    c.best_in = round(max(0.0, min(best_i / ANALYSIS_FPS, c.duration - win)), 2)
    c.best_out = round(min(c.duration, c.best_in + win), 2)


def per_second(vals: list[float], dur: float) -> list[float]:
    out = []
    for s in range(int(math.ceil(dur))):
        seg = vals[s * ANALYSIS_FPS:(s + 1) * ANALYSIS_FPS]
        out.append(round(float(np.mean(seg)), 1) if seg else 0.0)
    return out


def grab_frame(c: ClipInfo, t: float, width: int) -> Image.Image:
    h = int(round(width * c.height / c.width / 2)) * 2
    vf = [f"scale={width}:{h}"]
    if c.hdr and hdr_filter(c):
        vf.append(hdr_filter(c))
    vf += ["format=rgb24"]
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", c.path, "-frames:v", "1",
                        "-vf", ",".join(vf), "-f", "rawvideo", "-"], capture_output=True)
    if len(r.stdout) < width * h * 3:
        return Image.new("RGB", (width, h), (40, 40, 40))
    return Image.frombuffer("RGB", (width, h), r.stdout[: width * h * 3])


def _font(size: int):
    for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
              "/System/Library/Fonts/Helvetica.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


def contact_sheet(c: ClipInfo, path: Path, n: int = 6) -> None:
    """Klipten zaman etiketli 6 karelik bir özet görsel (AI'nın 'görmesi' için)."""
    tw = 220 if c.orientation == "dikey" else 300
    times = [round(0.15 + (c.duration - 0.3) * i / (n - 1), 2) for i in range(n)]
    c.sheet_times = times
    frames = [grab_frame(c, t, tw) for t in times]
    fh = frames[0].height
    cols = 3
    rows = math.ceil(n / cols)
    pad, head = 6, 34
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, head + rows * fh + (rows + 1) * pad), (15, 15, 15))
    d = ImageDraw.Draw(sheet)
    c.sig = frame_signature(frames)
    # klip numarası değil dosya adı yazılır: numaralar klasör değişince kayar, önbellekteki görsel kaymaz
    d.text((pad, 6), f"{Path(c.path).name}  ({c.duration:.1f}s, {c.orientation})", fill=(255, 220, 0),
           font=_font(20))
    f_small = _font(16)
    for i, (im, t) in enumerate(zip(frames, times)):
        x = pad + (i % cols) * (tw + pad)
        y = head + pad + (i // cols) * (fh + pad)
        sheet.paste(im, (x, y))
        d.rectangle([x, y, x + 62, y + 22], fill=(0, 0, 0))
        d.text((x + 4, y + 2), f"{t:.1f}s", fill=(255, 255, 255), font=f_small)
    sheet.save(path, "JPEG", quality=80)


def cache_key(p: Path) -> str:
    st = p.stat()
    return hashlib.sha1(f"{p.resolve()}|{st.st_size}|{st.st_mtime}|v6".encode()).hexdigest()[:16]


CACHE_FIELDS = ("sharp", "motion", "bright", "quality", "best_in", "best_out", "sheet_times",
                "focus_x", "focus_y", "faces", "sig")


def analyze_all(clips: list[ClipInfo], cache_dir: Path, quiet: bool = False) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)

    def work(c: ClipInfo):
        key = cache_key(Path(c.path))
        jf = cache_dir / f"{key}.json"
        sheet = cache_dir / f"{key}.jpg"
        if jf.exists() and sheet.exists():
            d = json.loads(jf.read_text())
            for k in CACHE_FIELDS:
                setattr(c, k, d[k])
            for k in ("shift", "resid"):          # eski önbelleklerde yok: motion_pass tamamlar
                setattr(c, k, d.get(k, []))
        else:
            analyze_clip(c)
            contact_sheet(c, sheet)
            jf.write_text(json.dumps({k: getattr(c, k) for k in CACHE_FIELDS + ("shift", "resid")}))
        return c

    # 4K klip çözme bellek ister: 8 GB'ta aynı anda 2 klip, 16 GB'ta 4
    workers = max(1, min(6, (os.cpu_count() or 4) // 2, int(total_ram_gb() // 4)))
    done = 0
    if not quiet:
        gui("analiz", done=0, total=len(clips))
    with cf.ThreadPoolExecutor(workers) as ex:
        for fut in cf.as_completed([ex.submit(work, c) for c in clips]):
            c = fut.result()
            done += 1
            if quiet:
                continue
            gui("analiz", done=done, total=len(clips))
            log(f"  [{done:>2}/{len(clips)}] {c.id} {Path(c.path).name:<28} kalite {c.quality:5.1f}  "
                f"en iyi an {c.best_in:.1f}-{c.best_out:.1f}s")


# --------------------------------------------------------------------------- kurgu planı

@dataclass
class Segment:
    clip_id: str
    src_in: float                # kaynak klipte başlangıç (sn)
    src_out: float               # kaynak klipte bitiş (sn)
    role: str = "body"
    reason: str = ""
    transition: str = "cut"      # bir SONRAKİ klibe geçiş
    transition_dur: float = 0.0
    speed: float = 1.0           # 0.5 = yarı hızda ağır çekim, 2 = iki kat hızlı
    shot: str = ""               # çekimde ne var (rapor için)
    focus_x: float | None = None # kırpma merkezi (0=sol, 1=sağ); boş = otomatik konu takibi
    focus_y: float | None = None # (0=üst, 1=alt)
    zoom: float = 0.0            # hafif yakınlaştırma (+0.06 = %6 yakınlaş, -0.06 = uzaklaş)
    reverse: bool = False        # ters oynat (kaydırma yönünü çevirmek için)
    punch: float = 1.0           # yakın plan: 1.6 = görüntünün içine 1,6 kat girilir (4K kaynaktan detay)
    ramp: bool = False           # hız rampası: normal başlar, ortada hızlanır, normal biter (ortalama = speed)

    @property
    def dur(self) -> float:
        """Videoda ekranda kalma süresi."""
        return (self.src_out - self.src_in) / self.speed


def min_speed(c: ClipInfo) -> float:
    """Kare tekrarına düşmeden yapılabilecek en yavaş ağır çekim (60fps → 0.5, 120fps → 0.25)."""
    if c.fps < OUT_FPS * 1.5:
        return 1.0
    return round(max(0.25, OUT_FPS / c.fps), 2)


EDIT_TOOL = {
    "name": "submit_edit",
    "description": "Kurgu planını gönder.",
    "input_schema": {
        "type": "object",
        "properties": {
            "clip_notes": {
                "type": "array",
                "description": "Her klip için kısa gözlem (kurgudan ÖNCE doldur)",
                "items": {
                    "type": "object",
                    "properties": {
                        "clip_id": {"type": "string"},
                        "shot": {"type": "string", "enum": ["wide", "medium", "close", "detail"]},
                        "movement": {"type": "string",
                                     "enum": ["static", "slow_pan", "travelling", "subject_moves", "handheld_action"]},
                        "people": {"type": "string", "enum": ["none", "background", "featured"]},
                        "time": {"type": "string", "enum": ["day", "golden_hour", "night", "indoor"]},
                        "subject": {"type": "string", "description": "Kısa konu: mimari, deniz/tekne, insan, yemek…"},
                        "energy": {"type": "integer", "description": "1 sakin – 5 çok enerjik"},
                    },
                    "required": ["clip_id", "shot", "movement", "people", "time", "subject", "energy"],
                },
            },
            "detected_style": {"type": "string", "enum": [k for k in STYLES if k != "otomatik"],
                               "description": "Görüntülere göre hangi kurgu tipi uygulandı"},
            "story": {"type": "string", "description": "Kurgunun kısa hikâye mantığı (Türkçe, 2-3 cümle)."},
            "segments": {
                "type": "array",
                "description": "Videoda görünme sırasına göre parçalar.",
                "items": {
                    "type": "object",
                    "properties": {
                        "clip_id": {"type": "string"},
                        "in": {"type": "number", "description": "Kaynak klipte başlangıç saniyesi"},
                        "out": {"type": "number", "description": "Kaynak klipte bitiş saniyesi"},
                        "speed": {"type": "number",
                                  "description": "1 = normal; <1 ağır çekim (min_speed altına inme); >1 hızlandırma (max 4)"},
                        "role": {"type": "string", "enum": ["hook", "intro", "body", "build", "climax", "outro"]},
                        "shot": {"type": "string", "description": "Çekimde ne görünüyor (Türkçe, 3-8 kelime)"},
                        "reason": {"type": "string", "description": "Neden bu klip/bu an/bu sıra (Türkçe, kısa)"},
                        "transition_to_next": {"type": "string", "enum": list(TRANSITIONS.keys())},
                        "transition_duration": {"type": "number", "description": "Saniye; cut için 0"},
                        "subject_x": {"type": "number",
                                      "description": "Ana konunun yatay konumu 0-1 (0 sol, 1 sağ). Kırpma bunu kadrajda tutar."},
                        "subject_y": {"type": "number",
                                      "description": "Ana konunun dikey konumu 0-1 (0 üst, 1 alt)."},
                    },
                    "required": ["clip_id", "in", "out", "speed", "role", "shot", "reason",
                                 "transition_to_next", "transition_duration"],
                },
            },
            "dropped": {
                "type": "array",
                "items": {"type": "object",
                          "properties": {"clip_id": {"type": "string"}, "reason": {"type": "string"}},
                          "required": ["clip_id", "reason"]},
            },
            "cover": {
                "type": "object",
                "description": "Kapak / küçük resim için en iyi tek kare",
                "properties": {
                    "clip_id": {"type": "string"},
                    "time": {"type": "number", "description": "Kaynak klipte saniye (karelerdeki zaman etiketlerinden)"},
                    "subject_x": {"type": "number", "description": "O karede ana konunun yatay konumu 0-1"},
                    "subject_y": {"type": "number", "description": "O karede ana konunun dikey konumu 0-1"},
                    "title": {"type": "string", "description": "Kapak yazısı (Türkçe, en fazla 5 kelime, çarpıcı)"},
                },
                "required": ["clip_id", "time", "title"],
            },
            "hook_text": {"type": "string", "description": "İlk saniyelere yazılabilecek kısa ekran metni (Türkçe)"},
            "caption": {"type": "string", "description": "Platforma uygun açıklama / YouTube'da başlık+açıklama (Türkçe, hashtagli)"},
            "music_mood": {"type": "string", "description": "Uygun müzik tarzı/temposu (BPM aralığıyla) önerisi (Türkçe)"},
        },
        "required": ["clip_notes", "detected_style", "story", "segments", "dropped", "cover", "hook_text", "caption",
                     "music_mood"],
    },
}

SYSTEM_PROMPT = """You are a senior video editor who cuts viral Instagram Reels / TikToks and engaging YouTube videos
for every genre (food, travel, venues, vlogs, products, events, action, real estate).
You receive many short raw clips (each shown as a contact sheet of 6 timestamped frames, plus measured metrics).
Build the best possible video for the PLATFORM and the GENRE described in the request. The genre's structure and
the platform's pacing override the general principles below when they conflict.

WORK IN TWO STEPS (both go into the submit_edit call):
1. clip_notes: for EVERY clip, note what it is — shot size, movement, people, time of day, subject, energy (1-5).
   Use the contact sheet AND the metrics: camera_travel_per_s = how far the camera moves (fraction of frame width
   per second; <0.04 static, 0.04-0.25 slow pan/travel, >0.25 fast); subject_motion_per_s = movement inside the
   frame after removing camera motion (<0.9 calm, >1.5 lively); shake = handheld shake; brightness < 70 = dark/night.
   Be precise about people and movement: the program plays some empty-scenery pans in reverse so that consecutive
   pans do not all sweep the same way, and it relies on people="none" and movement="slow_pan"/"static" to know
   which shots look natural backwards (anyone walking, water flowing toward camera, a vehicle moving = not reversible).
2. segments: build the edit from those notes.

Editing rules:
- HOOK: open with the most striking, curiosity-provoking moment for this genre (energy 4-5). Never open with a
  blurry shot, a static boring frame or a slow empty pan (unless you speed it up). The first transition is a cut.
- STORY: follow the genre's structure. Use capture time as a hint for chronology, but structure beats chronology.
- TAKES: clips with the same "scene" id are alternative takes of the same shot (takes_of_scene > 1). Use AT MOST
  ONE take per scene — normally the best_take, or another take if it clearly has the better moment.
- RHYTHM (most important for a professional feel): never a row of equal-length shots. Mix short and long, e.g.
  short-short-long. Static shots: at most ~1.2 s (they feel frozen if longer). Slow pans / slow travelling shots:
  speed them up (speed 1.5–2) so the movement reads, or keep them short. Lively shots with people/action and the
  hero moment may run 2.5–3.5 s. No three consecutive shots within ±0.3 s of the same length.
- VARIETY / ORDER: never put two shots of the same kind of subject back to back (e.g. two architecture shots, two
  sea-from-boat shots) — interleave them with people, details or action. Alternate wide / close and calm /
  energetic. Spread the shots with people across the video. Drop duplicates, blurry, badly exposed or boring
  clips — it is fine to drop many clips.
- DAY / NIGHT: never go day → night → day. Keep daytime shots together and night shots together (one chapter
  change only); a night section works well near the end.
- CUT POINTS: choose the in/out range where something happens (use the per-second metrics); avoid the first/last
  0.3 s of a clip. Cut on motion or right after an action completes.
- SPEED: 'speed' 1 is normal. Slow motion (<1) only on clips whose min_speed is below 1 and never below min_speed;
  use it for 1-2 special moments (water, hair, jumps, pours). Speed-up 1.5–2 for slow pans / travelling.
  On-screen duration = (out − in) / speed.
- TRANSITIONS: hard cuts almost everywhere — that is what makes reels feel modern. A "dissolve" only at a real
  change of place or time (at most 2 per 30 s). "fadeblack" at most once: before the final shot or at the
  day→night chapter change — never elsewhere in the middle. Never a soft transition right after the hook.
  Only use the allowed transitions for the genre. The last segment's transition must be "cut".
- FRAMING: clips whose orientation differs from the output frame are cropped or put on a blurred background;
  prefer clips that match the output frame. For every segment set subject_x / subject_y (0–1) to where the main
  subject is in that part of the clip, so the automatic crop keeps it.
- ENDING: a strong or satisfying final shot (a hero view, a smile, a moment that loops well).
- COVER: choose the single best frame for the cover / thumbnail and write a short punchy cover title.
- The total on-screen duration must be close to the target. Use each clip at most once.

Write all human-readable fields (story, shot, reason, subject, hook_text, caption, music_mood) in Turkish.
Call the submit_edit tool exactly once."""


_SHARED: dict = {}


def camera_per_second(c: ClipInfo) -> list[float]:
    out = []
    for sec in range(int(math.ceil(c.duration))):
        sh = c.shift[sec * ANALYSIS_FPS:(sec + 1) * ANALYSIS_FPS]
        out.append(round(float(np.linalg.norm(np.sum(sh, axis=0))), 3) if sh else 0.0)
    return out


def build_shared_payload(clips: list[ClipInfo], cache_dir: Path) -> list[dict]:
    """Platformdan bağımsız kısım: klip bilgileri + özet görseller. Bütün platformlar ve versiyonlar bunu
    aynen kullanır, böylece görüntüler bir kez ücretlendirilir, sonraki isteklerde önbellekten okunur."""
    key = tuple(c.id for c in clips)
    if key in _SHARED:
        return _SHARED[key]
    content: list[dict] = [{
        "type": "text",
        "text": (f"Raw clips: {len(clips)}. Each clip is shown as JSON metadata followed by a contact sheet of 6 "
                 "timestamped frames.\nMetrics: quality_rank = sharpness/exposure rank within this folder (40-100); "
                 "camera_travel_per_s, subject_motion_per_s, shake, brightness: see instructions; "
                 "suggested_in_out = auto-detected best window; "
                 "scene/takes_of_scene/best_take = takes of the same shot. The platform, genre and target duration "
                 "come after the clips."),
    }]
    for c in clips:
        meta = {
            "clip_id": c.id, "file": Path(c.path).name, "duration": round(c.duration, 2),
            "fps": round(c.fps, 2), "orientation": c.orientation,
            "captured": c.creation_time, "quality_rank": c.quality,
            "scene": c.scene, "takes_of_scene": c.takes, "best_take": c.best_take,
            "suggested_in_out": [c.best_in, c.best_out],
            "brightness": round(float(np.mean(c.bright)), 0) if c.bright else None,
            "camera_travel_per_s": camera_per_second(c),
            "subject_motion_per_s": per_second([0.0] + list(c.resid), c.duration),
            "shake": window_motion(c, 0, c.duration)["jit"],
        }
        content.append({"type": "text", "text": json.dumps(meta, ensure_ascii=False)})
        img = (cache_dir / f"{cache_key(Path(c.path))}.jpg").read_bytes()
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                     "data": base64.b64encode(img).decode()}})
    content[-1] = {**content[-1], "cache_control": {"type": "ephemeral"}}
    _SHARED[key] = content
    return content


def build_platform_text(clips: list[ClipInfo], target: float, brief: str) -> str:
    """Platforma özel kısım (önbellek noktasından sonra gelir)."""
    st = STYLES[STYLE]
    a, b, hero = shot_range(FORMAT, STYLE)
    per_clip = "\n".join(f"- {c.id}: matches_output_frame={str(c.matches_output()).lower()}, "
                         f"min_speed={min_speed(c)}" for c in clips)
    return (f"PLATFORM: {PLATFORMS[FORMAT]['guide']}\n"
            f"Output frame: {OUT_W}x{OUT_H}, {OUT_FPS} fps. Target duration: {target:.0f} seconds.\n\n"
            f"GENRE: {st['guide']}\n\n"
            f"Shot length for this platform + genre: typically {a}–{b} s, hero shots up to {hero} s.\n"
            f"Allowed transitions: {', '.join(st['transitions'])}.\n"
            + (f"Creator's brief (highest priority): {brief}\n" if brief else "")
            + (f"OPENING CHOSEN BY THE CREATOR: segment 1 MUST be clip {OPENING} (role hook) in EVERY version; "
               f"pick its strongest moment and build the rest of the story to follow from it.\n" if OPENING else "")
            + "\nPer clip for this output (min_speed = slowest allowed slow motion, 1 = none possible):\n" + per_clip)


def build_ai_payload(clips: list[ClipInfo], cache_dir: Path, target: float, brief: str) -> list[dict]:
    return build_shared_payload(clips, cache_dir) + [{"type": "text", "text": build_platform_text(clips, target, brief)}]


VARIANTS = [
    {"key": "A", "name": "klasik", "label": "Klasik",
     "guide": "Make the strongest, most natural edit for this genre and platform."},
    {"key": "B", "name": "dinamik", "label": "Farklı giriş, daha dinamik",
     "guide": ("Make a clearly DIFFERENT edit from the previous version(s): open with a DIFFERENT hook clip, lean to "
               "the short end of the shot-length range for a more energetic rhythm, and use speed changes more boldly "
               "where the clips allow it.")},
    {"key": "C", "name": "hikaye", "label": "Farklı hikâye anlatımı",
     "guide": ("Make a clearly DIFFERENT edit from the previous version(s): tell the story from another angle — a "
               "different opening AND ending (e.g. save the best reveal for the end, thematic grouping instead of "
               "chronology, or a teaser structure), calmer rhythm with longer hero shots, and a different clip "
               "selection where possible.")},
]


def _extract_plan(resp) -> dict | None:
    """Yanıttan kurgu planını al: önce araç çağrısı, yoksa metin içindeki JSON."""
    for b in resp.content:
        if getattr(b, "type", "") == "tool_use" and getattr(b, "name", "") == "submit_edit":
            return b.input
    text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
    start = text.find("{")
    while start >= 0:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        if isinstance(obj, dict) and isinstance(obj.get("segments"), list):
                            return obj
                    except ValueError:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


def _api_error_text(e, model: str) -> str:
    msg = str(getattr(e, "message", "") or e)
    status = getattr(e, "status_code", None)
    low = msg.lower()
    if status == 401 or "authentication" in low or "x-api-key" in low:
        return "API anahtarı geçersiz. Uygulamada Ayarlar'dan anahtarı kontrol et (console.anthropic.com → API Keys)."
    if "credit balance" in low or "billing" in low:
        return ("Anthropic hesabında kredi yok ya da bitmiş. console.anthropic.com → Billing bölümünden kredi yükle, "
                "sonra tekrar dene.")
    if status == 404 or "model" in low and "not found" in low:
        return f"Model bulunamadı: {model}. Kurgu sayfasında başka bir model seç."
    if status == 403:
        return f"Bu API anahtarının bu işleme izni yok: {msg[:300]}"
    return f"Claude isteği reddetti ({status}): {msg[:400]}"


def _summarize_plan(p: dict) -> str:
    segs = p.get("segments", [])
    order = " → ".join(str(s.get("clip_id", "?")) for s in segs)
    hook = segs[0]["clip_id"] if segs else "?"
    return f"hook {hook}; order {order}; story: {p.get('story', '')}"


def ai_plan(clips: list[ClipInfo], cache_dir: Path, target: float, brief: str, model: str,
            n_variants: int = 1) -> list[dict]:
    try:
        import anthropic
    except ImportError:
        die("anthropic paketi yok. Kurulum: pip install anthropic")
    client = anthropic.Anthropic()
    # görüntüler önbellekte: sonraki platform/versiyon istekleri aynı görüntüleri ~%90 daha ucuza okur
    content = build_ai_payload(clips, cache_dir, target, brief)
    plans: list[dict] = []
    for v in VARIANTS[:n_variants]:
        instr = f"VERSION {v['key']} — {v['guide']}"
        if plans:
            instr += "\nPrevious versions (do not repeat them):\n" + "\n".join(
                f"- Version {VARIANTS[i]['key']}: {_summarize_plan(p)}" for i, p in enumerate(plans))
        instr += "\nNow plan the edit. Respond ONLY by calling the submit_edit tool (no other text)."
        label = f" — versiyon {v['key']} ({v['label']})" if n_variants > 1 else ""
        log(f"  Claude ({model}) kurguyu planlıyor{label}…")
        gui("plan", key=v["key"], label=v["label"], i=len(plans), n=n_variants, platform=FORMAT)
        last_err, result = None, None
        extra = ""
        for attempt in range(3):
            try:
                # not: tool_choice ile aracı zorunlu kılmak yeni modellerde desteklenmiyor; talimatla istenir
                resp = client.messages.create(
                    model=model, max_tokens=16000, system=SYSTEM_PROMPT, tools=[EDIT_TOOL],
                    messages=[{"role": "user", "content": content + [{"type": "text", "text": instr + extra}]}],
                )
                result = _extract_plan(resp)
                if result:
                    break
                last_err = "model kurgu planını göndermedi"
                extra = ("\n\nIMPORTANT: your previous answer did not call the tool. You must answer by calling "
                         "submit_edit with the complete plan.")
            except Exception as e:  # noqa: BLE001
                status = getattr(e, "status_code", None)
                if status in (400, 401, 403, 404):
                    die(_api_error_text(e, model))          # kalıcı hata: tekrar denemenin anlamı yok
                last_err = e                                 # ağ / yoğunluk: biraz bekleyip tekrar dene
                time.sleep(4 * (attempt + 1))
        if not result:
            if plans:
                log(f"  ! Versiyon {v['key']} alınamadı ({last_err}); mevcut versiyonlarla devam ediliyor.")
                break
            die(f"Claude API hatası: {last_err}")
        result["_variant"] = v
        plans.append(result)
    return plans


def local_plan(clips: list[ClipInfo], target: float, variant: int = 0, avoid: set | None = None) -> dict:
    """API olmadan kurgu: kurgu tipine göre giriş seçimi ve tempo, gerisi çekim sırasına göre.
    (Görüntünün içeriğini 'anlamaz'; içerik mantığı için yapay zekâ modu gerekir.)
    variant 0 = klasik, 1 = başka giriş + hızlı, 2 = en iyi an sona saklanır + sakin."""
    st = STYLES[STYLE]
    lo, hi, hero = shot_range(FORMAT, STYLE)
    pace = (1.0, 0.8, 1.25)[variant]
    lo, hi, hero = lo * pace, hi * pace, hero * pace
    mid_len = (lo + hi) / 2
    alt_takes = [c for c in clips if ONE_TAKE_PER_SCENE and not c.best_take]
    pool = [c for c in clips if c not in alt_takes]
    usable = sorted(pool, key=lambda c: c.quality + (8 if c.matches_output() else 0), reverse=True)
    n = max(min(3, len(usable)), min(len(usable), int(round(target / mid_len))))
    chosen = usable[:n]
    dropped = [{"clip_id": c.id, "reason": "Düşük kalite puanı / süre hedefi"} for c in usable[n:]]
    dropped += [{"clip_id": c.id, "reason": "Aynı sahnenin daha iyi bir çekimi seçildi"} for c in alt_takes]
    chrono = lambda c: (c.creation_time or "", Path(c.path).name)
    rule = st["hook"] if variant != 2 else "quality"
    if rule == "last":
        ranked = sorted(chosen, key=chrono, reverse=True)
        why = "En son çekilen klip (genelde bitmiş sonuç) → merak uyandıran giriş"
    elif rule == "quality":
        ranked = sorted(chosen, key=lambda c: c.quality, reverse=True)
        why = "En net ve kaliteli görüntü → giriş"
    else:
        ranked = sorted(chosen, key=lambda c: c.quality + 0.4 * float(np.mean(c.motion)), reverse=True)
        why = "En hareketli ve net an → giriş"
    avoid = avoid or set()
    if variant and len(ranked) > 1:
        # önceki versiyonların giriş klipleri ve (C'de) finale saklanan en iyi an dışındaki en güçlü klip
        skip = avoid | ({ranked[0].id} if variant == 2 else set())
        hook = next((c for c in ranked if c.id not in skip), ranked[1])
        why = ("Başka bir güçlü an → farklı giriş, hızlı tempo" if variant == 1
               else "Farklı bir açılış → en iyi an sona saklandı")
    else:
        hook = ranked[0]
    rest = sorted((c for c in chosen if c is not hook), key=chrono)
    if variant == 2 and ranked[0] in rest:          # en iyi an finale
        rest.remove(ranked[0])
        rest.append(ranked[0])
    order = [hook] + rest
    lens = []
    for i, c in enumerate(order):
        if i == 0:
            L = lo * 1.3 if FORMAT != "youtube" else hi * 0.7
        elif i == len(order) - 1:
            L = hero * 0.8
        else:
            L = lo + (hi - lo) * (c.quality / 100)
        lens.append(L)
    scale = target / sum(lens)
    segs = []
    calm = STYLE in ("emlak", "mekan") or variant == 2
    for i, (c, L) in enumerate(zip(order, lens)):
        L = max(0.6, min(L * scale, c.duration - 0.4))
        mid = (c.best_in + c.best_out) / 2
        a = max(0.0, min(mid - L / 2, c.duration - L))
        tr, td = "cut", 0.0
        if calm and i % 3 == 2 and i < len(order) - 1 and "dissolve" in st["transitions"]:
            tr, td = "dissolve", 0.6
        if i == len(order) - 2:
            tr, td = ("fadeblack", 0.6) if "fadeblack" in st["transitions"] else ("dissolve", 0.4)
        segs.append({"clip_id": c.id, "in": round(a, 2), "out": round(a + L, 2), "speed": 1.0,
                     "role": "hook" if i == 0 else ("outro" if i == len(order) - 1 else "body"),
                     "reason": why if i == 0 else ("En iyi an — final" if (variant == 2 and i == len(order) - 1)
                                                   else "Çekim sırasına göre"), "shot": "",
                     "transition_to_next": tr, "transition_duration": td})
    return {"story": f"Yerel analiz ({st['label']}). Giriş: {why}. Ardından çekim sırası.",
            "segments": segs, "dropped": dropped, "hook_text": "", "caption": "", "music_mood": "",
            "_variant": VARIANTS[variant]}


def snap(t: float) -> float:
    return round(t * OUT_FPS) / OUT_FPS


def normalize_segment(s: Segment, c: ClipInfo) -> None:
    """Hızı ve sınırları güvenli hale getirir; ekrandaki süreyi tam kareye hizalar."""
    s.speed = float(min(4.0, max(min_speed(c), s.speed or 1.0)))
    if abs(s.speed - 1) < 0.05:
        s.speed = 1.0
    a = max(0.0, min(float(s.src_in), c.duration - 0.2))
    b = min(c.duration - 1 / OUT_FPS, float(s.src_out))
    tl = snap(max(0.5, (b - a) / s.speed))
    if a + tl * s.speed > c.duration - 1 / OUT_FPS:       # kaynak yetmiyorsa geriye kaydır
        a = max(0.0, c.duration - 1 / OUT_FPS - tl * s.speed)
        if a + tl * s.speed > c.duration:                 # hâlâ yetmiyorsa kısalt
            tl = math.floor((c.duration - a) / s.speed * OUT_FPS) / OUT_FPS
    s.src_in = round(a, 4)
    s.src_out = round(a + tl * s.speed, 6)


def _unit(v) -> float | None:
    try:
        return None if v is None else round(min(1.0, max(0.0, float(v))), 3)
    except (TypeError, ValueError):
        return None


ONE_TAKE_PER_SCENE = True
OPENING: str | None = None   # kullanıcının seçtiği açılış klibi (clip_id)


def enforce_opening(segs: list["Segment"], clips: dict) -> bool:
    """Kullanıcı açılış klibi seçtiyse ilk parça o olur. Değişiklik yapıldıysa True."""
    if not OPENING or OPENING not in clips:
        return False
    c = clips[OPENING]
    idx = next((i for i, s in enumerate(segs) if s.clip_id == OPENING), None)
    if idx == 0:
        segs[0].role = "hook"
        return False
    if idx is not None:
        seg = segs.pop(idx)
    else:
        lo, hi, hero = shot_range(FORMAT, STYLE)
        a = c.best_in
        b = min(c.best_out, a + max(lo, min(hi, 2.5)))
        seg = Segment(c.id, a, b, "hook", "Açılış olarak sen seçtin", "cut", 0.0, 1.0, "")
        normalize_segment(seg, c)
        if c.scene and ONE_TAKE_PER_SCENE:      # aynı sahnenin başka çekimi varsa onu çıkar
            segs[:] = [x for x in segs if clips[x.clip_id].scene != c.scene]
    for x in segs:
        if x.role == "hook":
            x.role = "body"
    seg.role = "hook"
    if not seg.reason:
        seg.reason = "Açılış olarak sen seçtin"
    segs.insert(0, seg)
    segs[-1].transition, segs[-1].transition_dur = "cut", 0.0
    return True
CILA = True          # kurgu cilası (ritim, sıra, geçiş kuralları)
LOOP = False         # döngü sonu: son çekim ilk kareye erir, video başa sorunsuz bağlanır
LOOP_DUR = 0.45
AUDIO = True         # ortam sesi (kliplerin kendi sesi, yumuşak geçişlerle)


def punch_max(c: "ClipInfo") -> float:
    """Kaynağın çözünürlüğü izin verdiği ölçüde ne kadar yakına girilebilir (en fazla %15 büyütme payıyla)."""
    s0 = max(OUT_W / max(1, c.width), OUT_H / max(1, c.height))       # kadrajı doldurmak için ölçek
    return round(min(2.0, 1.15 / s0), 2)


def ramp_a(speed: float) -> float:
    """Rampa eğrisinin derinliği. Ekran zamanı: out(u) = u - a(u/2 - sin(2πu)/(4π)); ortalama hız = 1/(1-a/2).
    Kenarlarda 1x, ortada 1/(1-a) kat."""
    return max(0.0, min(0.75, 2 * (1 - 1 / max(1.0, speed))))


def ramp_out(u: float, a: float) -> float:
    return u - a * (u / 2 - math.sin(2 * math.pi * u) / (4 * math.pi))


# --------------------------------------------------------------------------- kurgu cilası
#  Yapay zekânın (ya da yerel planın) kurgusunu profesyonel kurallara göre düzeltir: ritim, durağan/yavaş
#  çekimler, benzer çekimlerin art arda gelmesi, gündüz/gece sıçramaları ve geçiş kullanımı.

def _notes_by_clip(plan: dict) -> dict:
    return {n.get("clip_id"): n for n in (plan.get("clip_notes") or []) if isinstance(n, dict)}


def _is_dark(c: "ClipInfo", note: dict | None) -> bool:
    if note and note.get("time") in ("night",):
        return True
    if note and note.get("time") in ("day", "golden_hour", "indoor"):
        return False
    # gündüz dış çekimleri ~150-210, gece (sahne ışıkları dahil) ~50-100 parlaklıkta ölçülüyor
    return bool(c.bright) and float(np.mean(c.bright)) < 110


def _subject_key(note: dict | None) -> str:
    if not note:
        return ""
    s = (note.get("subject") or "").strip().lower()
    return s.split()[0].strip(",.-/") if s else ""


def _similar(c1: "ClipInfo", c2: "ClipInfo", n1: dict | None, n2: dict | None) -> bool:
    if c1.id == c2.id:
        return True
    if take_similarity(c1, c2) >= 0.55:
        return True
    k1, k2 = _subject_key(n1), _subject_key(n2)
    if k1 and k1 == k2 and (n1 or {}).get("people") != "featured" and (n2 or {}).get("people") != "featured":
        return True
    return False


def _kind(c: "ClipInfo", s: "Segment", note: dict | None) -> str:
    wm = window_motion(c, s.src_in, s.src_out, 1.0)
    mv = (note or {}).get("movement")
    if mv == "static" and wm["kind"] != "dynamic":
        return "static"
    if mv in ("slow_pan", "travelling") and wm["kind"] != "dynamic":
        return "slow"
    if mv in ("subject_moves", "handheld_action"):
        return "dynamic"
    kind = wm["kind"] if wm["kind"] != "unknown" else "dynamic"
    if kind == "slow" and not mv:
        # karede insan var ve bir şey hareket ediyorsa (dans, yürüyüş) canlı çekimdir; hızlandırılmaz
        i0, i1 = int(s.src_in * ANALYSIS_FPS), int(math.ceil(s.src_out * ANALYSIS_FPS)) + 1
        faces = c.faces[i0:i1] if c.faces else []
        if faces and max(faces) > 0 and wm["subj"] >= 0.9 and (note or {}).get("people") != "none":
            kind = "dynamic"
    return kind


def _set_len(s: "Segment", c: "ClipInfo", screen_len: float) -> None:
    """Parçanın ekrandaki süresini değiştirir; kaynak aralığı mevcut aralığın ortasına göre ayarlanır."""
    src_len = screen_len * s.speed
    mid = (s.src_in + s.src_out) / 2
    a = max(0.1, min(mid - src_len / 2, c.duration - 0.05 - src_len))
    b = min(c.duration - 0.05, a + src_len)
    s.src_in, s.src_out = round(max(0.0, a), 3), round(b, 3)


def motion_range(c: "ClipInfo") -> tuple[float, float] | None:
    """Kaydırma çekiminde kameranın gerçekten hareket ettiği aralık (kaynak sn). Hareket yoksa None."""
    if not c.shift or len(c.shift) < 6:
        return None
    sp = np.linalg.norm(np.array(c.shift, dtype=float), axis=1)
    sp = np.convolve(np.pad(sp, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    moving = sp[sp > 0.004]
    if len(moving) < 4:
        return None
    med = float(np.median(moving))
    if med * ANALYSIS_FPS < 0.04:          # saniyede kare genişliğinin %4'ünden yavaş: kaydırma sayılmaz
        return None
    idx = np.nonzero(sp >= 0.45 * med)[0]
    ts = (idx[0] + 0.5) / ANALYSIS_FPS
    te = min(c.duration - 0.05, (idx[-1] + 1.5) / ANALYSIS_FPS)
    if te - ts < 0.8:
        return None
    return ts, te


def pan_dir(c: "ClipInfo", s: "Segment") -> int:
    """Yatay kaydırma yönü: +1 = kamera sağa dönüyor (görüntü sola akıyor), -1 = sola, 0 = belirgin yatay kaydırma yok.
    Ters oynatılan parçada ekranda görünen yön döner."""
    wm = window_motion(c, s.src_in, s.src_out, 1.0)
    dx, dy = wm["dx"], wm["dy"]
    if abs(dx) < 0.025 or abs(dx) < 2 * abs(dy) or wm["jit"] > 0.2:
        return 0
    d = -1 if dx > 0 else 1          # görüntü sola akıyorsa (dx<0) kamera sağa dönüyor
    return -d if s.reverse else d


REVERSE_MAX_SEC = 4.5          # ters oynatma kareleri bellekte tutar; uzun parçalar çevrilmez


# yapay zekâ etiketi yoksa çekim açıklamasında bu kelimeler geçiyorsa ters oynatılmaz
_NO_REVERSE_WORDS = ("insan", "kişi", "kadın", "adam", "erkek", "kız", "çocuk", "bebek", "yolcu", "turist", "kalabalık",
                     "arkadaş", "aile", "selfie", "yürü", "yüzen", "koş", "dans", "yüz", "oyna", "iç", "ye", "konser", "sahne",
                     "araba", "araç", "otobüs", "tren", "tramvay", "uçak", "bisiklet", "motor", "koster", "teleferik",
                     "tekneyle", "dalga", "şelale", "çeşme", "kuş", "köpek", "kedi", "hayvan",
                     "people", "person", "man", "woman", "girl", "boy", "child", "crowd", "walk", "dance", "selfie",
                     "car", "train", "bus", "plane", "bike", "wave", "waterfall", "bird", "dog")


def _mentions_motion(text: str) -> bool:
    words = re.findall(r"\w+", (text or "").replace("İ", "i").replace("I", "ı").lower())
    return any(w.startswith(k) for w in words for k in _NO_REVERSE_WORDS if len(k) > 3 or w == k)


def can_reverse(c: "ClipInfo", s: "Segment", note: dict | None) -> tuple[bool, str]:
    """Ters oynatınca doğal görünür mü? İnsan, yürüyen/akan özne, ileri giden araç varsa hayır."""
    n = note or {}
    if not n and _mentions_motion(f"{s.shot} {s.reason}"):
        return False, "açıklamada insan/araç var"
    if s.dur > REVERSE_MAX_SEC:
        return False, "uzun"
    if n.get("people") not in (None, "", "none"):
        return False, "insan var"
    if n.get("movement") in ("travelling", "subject_moves", "handheld_action"):
        return False, "hareketli özne / ilerleme"
    i0, i1 = int(s.src_in * ANALYSIS_FPS), int(math.ceil(s.src_out * ANALYSIS_FPS)) + 1
    faces = c.faces[i0:i1] if c.faces else []
    if faces and sum(1 for f in faces if f > 0) / len(faces) > 0.35:   # ara sıra çıkan yüz: mimaride yanlış alarm
        return False, "yüz var"
    wm = window_motion(c, s.src_in, s.src_out, 1.0)
    clean_text = bool(n) or (bool(s.shot) and not _mentions_motion(f"{s.shot} {s.reason}"))
    if wm["subj"] >= (1.0 if clean_text else 0.8):            # sahnede kamera dışında bir şey hareket ediyor (insan, araç, dalga)
        return False, "hareketli özne"
    return True, ""


def balance_pans(segs: list["Segment"], clips: dict, notes: dict) -> tuple[int, int]:
    """Art arda aynı yöne kaydırma varsa önce uygun olanı ters oynatır (sıra bozulmaz); olmuyorsa yakındaki
    yönsüz / ters yönlü bir çekimle yer değiştirir. (ters çevrilen, yer değiştiren) sayısını döndürür."""
    dirs = lambda: [pan_dir(clips[x.clip_id], x) for x in segs]
    dark = [_is_dark(clips[x.clip_id], notes.get(x.clip_id)) for x in segs]
    flipped = swapped = 0

    def conflicts(d: list) -> int:
        return sum(1 for x, y in zip(d, d[1:]) if x and x == y)

    for i in range(1, len(segs)):
        d = dirs()
        if not d[i] or d[i] != d[i - 1]:
            continue
        # 1) bu parçayı ya da bir öncekini ters oynat (komşularla yeni çakışma yaratmayanı)
        done = False
        for k in (i, i - 1):
            if k == 0 or segs[k].reverse:
                continue
            ok, _ = can_reverse(clips[segs[k].clip_id], segs[k], notes.get(segs[k].clip_id))
            if not ok:
                continue
            before = conflicts(d)
            segs[k].reverse = True
            if conflicts(dirs()) < before:
                flipped += 1
                done = True
                break
            segs[k].reverse = False
        if done:
            continue
        # 2) yakındaki bir çekimle yer değiştir (aynı gündüz/gece bölümünde, son parça ve açılış hariç)
        before = conflicts(d)
        for j in range(i + 1, min(len(segs) - 1, i + 4)):
            if dark[j] != dark[i]:
                continue
            segs[i], segs[j] = segs[j], segs[i]
            dark[i], dark[j] = dark[j], dark[i]
            if conflicts(dirs()) < before:
                swapped += 1
                break
            segs[i], segs[j] = segs[j], segs[i]
            dark[i], dark[j] = dark[j], dark[i]
    return flipped, swapped


def polish(segs: list["Segment"], clips: dict, plan: dict) -> list[str]:
    """Kurguyu kurallara göre düzeltir; yapılan değişikliklerin listesini döndürür."""
    if len(segs) < 3:
        return []
    notes = _notes_by_clip(plan)
    note = lambda s: notes.get(s.clip_id)
    lo, hi, hero = shot_range(FORMAT, STYLE)
    allowed = STYLES.get(STYLE, STYLES["genel"])["transitions"]
    changes: list[str] = []

    # 1) gündüz / gece: tek bölüm geçişi
    dark = [_is_dark(clips[s.clip_id], note(s)) for s in segs]
    body = list(range(1, len(segs)))
    seq = [dark[i] for i in body]
    chapter_at = None
    if sum(1 for x, y in zip(seq, seq[1:]) if x != y) > 1:
        day = [i for i in body if not dark[i]]
        night = [i for i in body if dark[i]]
        segs[:] = [segs[0]] + [segs[i] for i in day] + [segs[i] for i in night]
        chapter_at = 1 + len(day) if day and night else None
        changes.append("Gündüz ve gece çekimleri ayrı bölümlere toplandı (gündüz → gece → gündüz sıçraması vardı)")
    else:
        for i in range(1, len(segs)):
            if dark[i] != dark[i - 1] and i > 1:
                chapter_at = i
                break

    # 2) benzer çekimler art arda gelmesin (ilk ve son parça yerinde kalır)
    swaps = 0
    for _ in range(2):
        for i in range(2, len(segs) - 1):
            a, b = segs[i - 1], segs[i]
            if not _similar(clips[a.clip_id], clips[b.clip_id], note(a), note(b)):
                continue
            for j in range(i + 1, min(len(segs) - 1, i + 4)):     # sadece yakın parçalar: hikâye dağılmasın
                cand = segs[j]
                if _is_dark(clips[cand.clip_id], note(cand)) != _is_dark(clips[b.clip_id], note(b)):
                    continue
                nxt = segs[i + 1] if i + 1 < len(segs) else None
                if _similar(clips[a.clip_id], clips[cand.clip_id], note(a), note(cand)):
                    continue
                if nxt is not None and nxt is not cand and _similar(clips[cand.clip_id], clips[nxt.clip_id],
                                                                     note(cand), note(nxt)):
                    continue
                segs[i], segs[j] = segs[j], segs[i]
                swaps += 1
                break
    if swaps:
        changes.append(f"Birbirine benzeyen art arda çekimler ayrıldı ({swaps} yer değişikliği)")

    # 3) ritim: durağan kısa + hafif yakınlaşma, yavaş hareket hızlandırılır, canlı anlar uzun kalabilir
    static_max = max(0.9, lo * 1.4)
    n_static = n_slow = 0
    zdir = 1
    # hızlandırma sadece en yavaş çekimlere ve sınırlı sayıda (hepsi hızlanınca video "ileri sarılmış" görünür)
    kinds = {id(s): _kind(clips[s.clip_id], s, note(s)) for s in segs}
    slow = [s for s in segs if kinds[id(s)] == "slow" and abs(s.speed - 1) < 0.01]
    slow.sort(key=lambda s: (lambda w: w["cam"] + 0.1 * w["subj"])(
        window_motion(clips[s.clip_id], s.src_in, s.src_out, 1.0)))
    speed_up = {id(s) for s in slow[:max(1, int(math.ceil(len(segs) * 0.4)))]}
    for i, s in enumerate(segs):
        c = clips[s.clip_id]
        if s.speed < 1:                      # ağır çekim: dokunma
            continue
        kind = kinds[id(s)]
        if kind == "slow" and id(s) not in speed_up:
            continue
        if kind == "static":
            if s.dur > static_max + 0.05:
                _set_len(s, c, static_max)
            if not s.zoom:
                s.zoom = 0.06 * zdir
                zdir = -zdir
            n_static += 1
        elif kind == "slow" and abs(s.speed - 1) < 0.01:
            wm = window_motion(c, s.src_in, s.src_out, 1.0)
            want = 1.6 if wm["cam"] < 0.04 else min(1.8, max(1.4, 0.22 / max(wm["cam"], 0.02)))
            screen = min(s.dur, hi)
            src_needed = screen * want
            avail = c.duration - 0.15
            if src_needed > avail:
                screen = avail / want
            s.speed = round(want, 2)
            _set_len(s, c, max(lo, screen))
            n_slow += 1
    if n_static:
        changes.append(f"{n_static} durağan çekim kısaltıldı ve hafif yakınlaştırma eklendi")
    if n_slow:
        changes.append(f"{n_slow} yavaş kaydırma / ilerleme çekimi 1,4–1,8 kat hızlandırıldı")

    # 3a) hız rampası: hızlandırılan kaydırmaların yarısı sabit hız yerine normal→hızlı→normal akar
    n_ramp = 0
    alt = False
    for s in segs:
        if id(s) in speed_up and s.speed > 1.25 and not s.ramp and s.dur >= 1.5:
            alt = not alt
            if alt:
                s.speed = min(s.speed, 1.6)        # ortada en fazla ~4x
                _set_len(s, clips[s.clip_id], s.dur)
                s.ramp = True
                n_ramp += 1
    if n_ramp:
        changes.append(f"{n_ramp} kaydırma çekimine hız rampası eklendi (normal başlar, ortada hızlanır, normal biter)")

    # 3b) yön: art arda hep aynı yöne dönen kaydırmalar — uygun olanlar ters oynatılır
    nf, ns = balance_pans(segs, clips, notes)
    if nf or ns:
        parts = ([f"{nf} manzara çekimi ters oynatıldı"] if nf else []) + ([f"{ns} yer değişikliği"] if ns else [])
        changes.append("Art arda aynı yöne dönen kaydırmalar dengelendi (" + ", ".join(parts) +
                       "; insanlı / hareketli çekimler ters çevrilmedi)")

    # 4) tekdüzelik: art arda üç benzer süre olmasın
    fixes = 0
    for i in range(1, len(segs) - 1):
        d = [segs[k].dur for k in (i - 1, i, i + 1)]
        if max(d) - min(d) <= 0.3:
            s = segs[i]
            c = clips[s.clip_id]
            kind = _kind(c, s, note(s))
            target = min(hero, s.dur * 1.6) if kind == "dynamic" else max(lo, s.dur * 0.6)
            if kind == "dynamic" and target * s.speed > c.duration - 0.15:
                target = max(lo, s.dur * 0.6)
            _set_len(s, c, target)
            fixes += 1
    if fixes:
        changes.append(f"Ritim çeşitlendirildi ({fixes} parçanın süresi değişti)")

    # 4b) hareket sırasında kes: kaydırmanın başladığı / durduğu anlar atılır, kesme hareketin içinde olur
    n_mc = 0
    for s in segs:
        c = clips[s.clip_id]
        rng = motion_range(c)
        if not rng:
            continue
        ts, te = rng
        a, b = s.src_in, s.src_out
        if a >= ts - 0.05 and b <= te + 0.05:
            continue
        L = b - a
        if L <= te - ts:
            na = min(max(a, ts), te - L)
            nb = na + L
        elif (te - ts) / s.speed >= lo:
            na, nb = ts, te
        else:
            continue
        if abs(na - a) + abs(nb - b) > 0.12:
            s.src_in, s.src_out = round(na, 3), round(nb, 3)
            n_mc += 1
    if n_mc:
        changes.append(f"{n_mc} kaydırmada kesme, kameranın durduğu/kalktığı an yerine hareketin içine alındı")

    # 4c) yakın plan: geniş çekim üst üste gelmesin — 4K kaynaktan detay kadrajı (her 3 parçada ~1)
    n_punch = 0
    last = -9
    for i, s in enumerate(segs):
        if s.punch > 1.01:
            last = i
            continue
        if i == 0 or i == len(segs) - 1 or i - last < 3:
            continue
        c = clips[s.clip_id]
        n = note(s) or {}
        pm = punch_max(c)
        if pm < 1.4 or n.get("shot") in ("close", "detail") or (not c.matches_output() and PLATFORMS[FORMAT]["fit"] == "blur"):
            continue
        wm = window_motion(c, s.src_in, s.src_out, s.speed)
        if wm["jit"] > 0.15 or _is_dark(c, n):
            continue
        p = min(pm, 1.7)
        if wm["cam"] * p > 0.6:                 # yakına girince kaydırma çok hızlı akmasın
            continue
        s.punch = round(p, 2)
        s.zoom = 0.0
        n_punch += 1
        last = i
    if n_punch:
        changes.append(f"{n_punch} geniş çekimden yakın plan (detay) kadrajı üretildi; geniş-yakın ritmi oluştu")

    # 5) geçişler: varsayılan kesme; siyaha geçiş tek; yumuşak geçiş sadece yer/zaman değişiminde ve sınırlı
    total = sum(s.dur for s in segs)
    max_dissolve = max(1, int(round(total / 30 * 2)))
    changed_tr = 0
    segs[0].transition, segs[0].transition_dur = "cut", 0.0
    fade_at = None
    if "fadeblack" in allowed:
        fade_at = (chapter_at - 1) if chapter_at else None
    n_dis = 0
    for i, s in enumerate(segs[:-1]):
        if i == 0:
            continue
        nxt = segs[i + 1]
        want = s.transition
        if i == fade_at:
            want, s.transition_dur = "fadeblack", 0.6
        elif want == "fadeblack":
            want = "dissolve" if "dissolve" in allowed else "cut"
        if want in ("dissolve", "fadewhite"):
            place_change = not _similar(clips[s.clip_id], clips[nxt.clip_id], note(s), note(nxt)) and (
                _subject_key(note(s)) != _subject_key(note(nxt)) or not notes)
            if n_dis >= max_dissolve or not place_change:
                want = "cut"
            else:
                n_dis += 1
        elif want not in ("cut", "fadeblack"):
            want = "cut" if any(x.transition == want for x in segs[:i]) else want      # efektli geçiş en fazla 1
        if want != s.transition:
            changed_tr += 1
            s.transition = want
            if want == "cut":
                s.transition_dur = 0.0
            elif not s.transition_dur:
                s.transition_dur = 0.4
    segs[-1].transition, segs[-1].transition_dur = "cut", 0.0
    if changed_tr:
        changes.append(f"Geçişler sadeleştirildi ({changed_tr} geçiş değişti; çoğu düz kesme)")

    # 6) süre hedefin çok altına düştüyse canlı çekimleri uzat
    target_total = float(plan.get("_target") or 0)
    total = sum(s.dur for s in segs)
    if target_total and total < target_total * 0.85:
        before_total = total
        for s in sorted(segs, key=lambda x: -((note(x) or {}).get("energy") or 3)):
            c = clips[s.clip_id]
            if _kind(c, s, note(s)) != "dynamic" or s.speed < 1:
                continue
            room = min(hero, (c.duration - 0.15) / s.speed) - s.dur
            if room > 0.1:
                add = min(room, target_total - total)
                _set_len(s, c, s.dur + add)
                total += add
            if total >= target_total * 0.95:
                break
        if total > before_total + 0.5:
            changes.append(f"Canlı çekimler uzatıldı: {before_total:.1f} → {total:.1f} sn (hedef {target_total:.0f} sn)")
        if total < target_total * 0.85:
            changes.append(f"Süre hedefin altında kaldı ({total:.1f} sn): kullanılabilir çekim yetmedi")

    for s in segs:
        normalize_segment(s, clips[s.clip_id])
    return changes


def sanitize(plan: dict, clips: dict[str, ClipInfo]) -> list[Segment]:
    """AI çıktısını güvenli hale getirir: süre sınırları, hız, izinli geçişler, geçiş payları."""
    allowed = STYLES[STYLE]["transitions"] if STYLE != "otomatik" else \
        STYLES.get(plan.get("detected_style") or "genel", STYLES["genel"])["transitions"]
    segs: list[Segment] = []
    used = set()
    used_scenes: dict[str, str] = {}
    for s in plan["segments"]:
        if not isinstance(s, dict):
            continue
        c = clips.get(s.get("clip_id"))
        if not c or c.id in used:
            continue
        if ONE_TAKE_PER_SCENE and c.scene and c.takes > 1 and c.scene in used_scenes:
            # aynı sahnenin ikinci çekimi: kurguya alınmaz
            plan.setdefault("dropped", []).append(
                {"clip_id": c.id, "reason": f"Aynı sahnenin başka bir çekimi zaten kullanıldı "
                                            f"({Path(clips[used_scenes[c.scene]].path).name})"})
            log(f"  · {Path(c.path).name}: aynı sahnenin ikinci çekimi, çıkarıldı")
            continue
        used.add(c.id)
        if c.scene:
            used_scenes[c.scene] = c.id
        tr = s.get("transition_to_next", "cut")
        if tr not in TRANSITIONS or tr not in allowed:
            tr = "dissolve" if (tr != "cut" and "dissolve" in allowed) else "cut"
        try:
            a_in = float(s.get("in", c.best_in))
            a_out = float(s.get("out", c.best_out))
        except (TypeError, ValueError):
            a_in, a_out = c.best_in, c.best_out
        seg = Segment(c.id, a_in, a_out, s.get("role") or "body", s.get("reason") or "",
                      tr, float(s.get("transition_duration") or 0), float(s.get("speed") or 1.0),
                      s.get("shot", ""), _unit(s.get("subject_x")), _unit(s.get("subject_y")))
        normalize_segment(seg, c)
        segs.append(seg)
    if not segs:
        die("Plan boş çıktı.")
    segs[-1].transition, segs[-1].transition_dur = "cut", 0.0
    if enforce_opening(segs, clips):
        log(f"  · Açılış: {Path(clips[OPENING].path).name} (senin seçimin) başa alındı")
    if CILA:
        changes = polish(segs, clips, plan)
        plan["_cila"] = changes
        for ch in changes:
            log(f"  · Kurgu düzeltmesi: {ch}")
    fix_transitions(segs, clips)
    return segs


def fix_transitions(segs: list[Segment], clips: dict[str, ClipInfo]) -> None:
    """Geçişler kesim noktasında ortalanır (Resolve mantığı): A'nın sonundan ve B'nin başından
    yarım geçiş süresi kadar ek görüntü (handle) gerekir. Yoksa geçiş kısaltılır ya da kesme olur."""
    for i, s in enumerate(segs[:-1]):
        if s.transition == "cut":
            s.transition_dur = 0.0
            continue
        nxt = segs[i + 1]
        d = s.transition_dur if s.transition_dur > 0 else 0.4
        d = min(d, 1.0, s.dur * 0.6, nxt.dur * 0.6)
        tail = (clips[s.clip_id].duration - s.src_out) / s.speed     # ekran saniyesi cinsinden
        head = nxt.src_in / nxt.speed
        half = min(d / 2, tail, head)
        half = math.floor(half * OUT_FPS) / OUT_FPS
        if half < 2 / OUT_FPS:
            s.transition, s.transition_dur = "cut", 0.0
        else:
            s.transition_dur = round(2 * half, 4)


# --------------------------------------------------------------------------- MP4 render

def frame_filter(c: ClipInfo, fit: str, k: int = 0, fxe: str = "0.5", fye: str = "0.5",
                 zoom: float = 0.0, nframes: int = 0, fxc: float = 0.5, fyc: float = 0.5,
                 punch: float = 1.0) -> str:
    """Her klibi 1080x1920 30fps'e normalize eder. Yatay klipler: crop (kırp) veya blur (bulanık arka plan)."""
    # önce çıktı boyutuna küçült, sonra HDR→SDR dönüşümü (4K'da yapmak çok bellek ister)
    hdr = ("," + hdr_filter(c)) if (c.hdr and hdr_filter(c)) else ""
    if punch > 1.01 and not (fit == "blur" and not c.matches_output()):
        # yakın plan: büyük ölçekle, sonra konunun etrafından çıktı boyutunda kes
        PW, PH = int(round(OUT_W * punch / 2)) * 2, int(round(OUT_H * punch / 2)) * 2
        if fit == "orta":
            fxe = fye = "0.5"
        return (f"fps={OUT_FPS},scale={PW}:{PH}:force_original_aspect_ratio=increase:flags=lanczos{hdr},setsar=1,"
                f"crop=w={OUT_W}:h={OUT_H}:x='clip(({fxe})*iw-ow/2,0,iw-ow)':y='clip(({fye})*ih-oh/2,0,ih-oh)',"
                f"setsar=1,format=yuv420p")
    base = (f"fps={OUT_FPS},scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase:flags=lanczos"
            f"{hdr},setsar=1")
    if zoom and not (fit == "blur" and not c.matches_output()):
        # hafif yakınlaşma/uzaklaşma: 2 kat çözünürlükte çalışılır, böylece yavaş yakınlaşmada titreme olmaz
        W2, H2 = OUT_W * 2, OUT_H * 2
        z = min(0.15, abs(zoom))
        n = max(1, nframes - 1)
        zexpr = f"1+{z}*on/{n}" if zoom > 0 else f"{1 + z}-{z}*on/{n}"
        if fit == "orta":
            fxc = fyc = 0.5
        return (f"fps={OUT_FPS},scale={W2}:{H2}:force_original_aspect_ratio=increase:flags=lanczos{hdr},setsar=1,"
                f"crop={W2}:{H2}:x='clip({fxc}*iw-ow/2,0,iw-ow)':y='clip({fyc}*ih-oh/2,0,ih-oh)',"
                f"zoompan=z='{zexpr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={OUT_W}x{OUT_H}:fps={OUT_FPS},"
                f"setsar=1,format=yuv420p")
    if fit == "blur" and not c.matches_output():
        return (f"{base},split=2[bg{k}][fg{k}];"
                f"[bg{k}]crop={OUT_W}:{OUT_H},"
                f"boxblur={max(20, OUT_W // 27)}:5,eq=brightness=-0.08[bgb{k}];"
                f"[fg{k}]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease[fgs{k}];"
                f"[bgb{k}][fgs{k}]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p")
    if fit == "orta":
        fxe = fye = "0.5"
    return (f"{base},"
            f"crop=w={OUT_W}:h={OUT_H}:x='clip(({fxe})*iw-ow/2,0,iw-ow)':y='clip(({fye})*ih-oh/2,0,ih-oh)',"
            f"setsar=1,format=yuv420p")


def total_ram_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError, AttributeError):
        return 8.0


def _encoder_args(hw: bool) -> tuple[list[str], str]:
    q = QUALITIES[QUALITY]
    # donanım bitrate'i çözünürlük ve kare hızıyla ölçeklenir
    mbps = max(4, round(q["mbps"] * (OUT_W * OUT_H) / (1080 * 1920) * (OUT_FPS / 30) ** 0.7))
    pix = "yuv422p10le" if CODEC == "prores" else "yuv420p"
    if CODEC == "prores":
        enc = ["-c:v", "prores_ks", "-profile:v", str(q["prores"]), "-vendor", "apl0"]
    elif CODEC == "hevc":
        if hw and IS_MAC:
            enc = ["-c:v", "hevc_videotoolbox", "-b:v", f"{round(mbps * 0.7)}M", "-tag:v", "hvc1"]
        else:
            enc = ["-c:v", "libx265", "-preset", q["preset"], "-crf", str(q["crf265"]), "-tag:v", "hvc1",
                   "-x265-params", "log-level=error"]
    elif hw and IS_MAC:
        enc = ["-c:v", "h264_videotoolbox", "-b:v", f"{mbps}M", "-profile:v", "high"]
    else:
        enc = ["-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-profile:v", "high"]
    return enc, pix


def _render_part(i: int, s: Segment, c: ClipInfo, a: float, b: float, L: float, fit: str,
                 out: Path) -> None:
    """Tek bir parçayı ara dosyaya üretir. Aynı anda tek kaynak klip açık olduğu için bellek düşük kalır."""
    frames = max(1, int(round(L * OUT_FPS)))
    punch = float(getattr(s, "punch", 1.0) or 1.0)
    if fit in ("crop", "akilli"):
        fxe = piecewise_expr(focus_keyframes(c, a, b, s.speed, "x", s.focus_x))
        fye = piecewise_expr(focus_keyframes(c, a, b, s.speed, "y", s.focus_y))
    else:
        fxe = fye = "0.5"
    fxc = focus_keyframes(c, a, b, s.speed, "x", s.focus_x)[0][1] if fit in ("crop", "akilli") else 0.5
    fyc = focus_keyframes(c, a, b, s.speed, "y", s.focus_y)[0][1] if fit in ("crop", "akilli") else 0.5
    ff = frame_filter(c, fit, 0, fxe, fye, zoom=0.0 if punch > 1.01 else getattr(s, "zoom", 0.0),
                      nframes=frames, fxc=fxc, fyc=fyc, punch=punch)
    if getattr(s, "ramp", False) and s.speed > 1.01:
        D, ra = b - a, ramp_a(s.speed)
        u = f"((PTS-STARTPTS)*TB/{D:.4f})"
        sp = f"setpts='{D:.4f}*({u}-{ra:.4f}*({u}/2-sin(2*PI*{u})/(4*PI)))/TB',"
    else:
        sp = f"setpts=(PTS-STARTPTS)/{s.speed:.4f}," if s.speed != 1.0 else ""
    # ters oynatma: önce tam parça süresine kırpılır (fazladan okunan kareler başa geçmesin), sonra çevrilir.
    # Çıktı boyutunda yapılır: 1080p'de ~3 MB/kare, 4,5 sn ≈ 400 MB.
    rv = f",trim=duration={L:.4f},setpts=PTS-STARTPTS,reverse" if getattr(s, "reverse", False) else ""
    graph = (f"[0:v]{sp}{ff}{rv},tpad=stop_mode=clone:stop_duration=1,"
             f"trim=duration={L + 0.5:.4f},setpts=PTS-STARTPTS[v]")
    # not: filtre doğrudan komuta yazılır; -filter_complex_script ffmpeg 8'de kaldırıldı
    # ara format: neredeyse kayıpsız (x264 CRF 10) — son kodlamada kalite kaybı olmasın
    inter = (["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"] if CODEC == "prores"
             else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p"])
    base = ["ffmpeg", "-y", "-v", "error", "-threads", "4"]
    tail = ["-ss", f"{a:.4f}", "-t", f"{(b - a) + 0.3:.4f}", "-i", c.path,
            "-filter_complex", graph, "-map", "[v]", "-an", "-frames:v", str(frames),
            "-r", str(OUT_FPS), *inter, str(out)]
    r = subprocess.run(base + hwaccel_args() + tail, capture_output=True, text=True)
    if r.returncode != 0 and hwaccel_args():
        r = subprocess.run(base + tail, capture_output=True, text=True)
    if r.returncode != 0:
        die(f"Parça {i + 1} üretilemedi ({Path(c.path).name}):\n{r.stderr[-1500:]}")
    if AUDIO and c.has_audio:
        _render_audio(s, c, a, b, L, out.with_suffix(".wav"))


def _atempo(speed: float) -> str:
    parts, sp = [], speed
    while sp > 2.0:
        parts.append("atempo=2.0"); sp /= 2.0
    while sp < 0.5:
        parts.append("atempo=0.5"); sp /= 0.5
    if abs(sp - 1) > 1e-3:
        parts.append(f"atempo={sp:.4f}")
    return ",".join(parts)


def _render_audio(s: Segment, c: ClipInfo, a: float, b: float, L: float, out: Path) -> None:
    """Parçanın ortam sesi: hızlıysa perdesi korunarak hızlandırılır, ters ise ters çevrilir."""
    af = [x for x in (_atempo(s.speed), "areverse" if s.reverse else "") if x]
    af += [f"atrim=duration={L:.4f}", "apad", f"atrim=duration={L:.4f}"]
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.4f}", "-t", f"{(b - a) + 0.1:.4f}", "-i", c.path,
                        "-vn", "-map", "0:a:0", "-af", ",".join(af), "-ac", "2", "-ar", "48000", str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        out.unlink(missing_ok=True)


def mix_audio(parts: list[tuple[Path, float, float, float, float]], total: float, out: Path,
              loop: bool = False) -> bool:
    """parts: (wav, başlangıç, süre, giriş yumuşatma, çıkış yumuşatma). Hepsi zaman çizelgesine yerleştirilir."""
    parts = [p for p in parts if p[0].exists()]
    if not parts:
        return False
    inputs, chains = [], []
    for k, (f, st, L, fi, fo) in enumerate(parts):
        inputs += ["-i", str(f)]
        ms = int(round(st * 1000))
        chains.append(f"[{k}:a]afade=t=in:d={max(0.03, fi):.3f},"
                      f"afade=t=out:st={max(0.0, L - max(0.03, fo)):.3f}:d={max(0.03, fo):.3f},"
                      f"adelay={ms}|{ms}[a{k}]")
    mix = "".join(f"[a{k}]" for k in range(len(parts)))
    chains.append(f"{mix}amix=inputs={len(parts)}:normalize=0:dropout_transition=0,apad,"
                  f"atrim=duration={total:.4f},loudnorm=I=-20:TP=-1.5:LRA=11,aresample=48000"
                  + (f",afade=t=in:d=0.12,afade=t=out:st={max(0.0, total - LOOP_DUR - 0.1):.3f}:d={LOOP_DUR:.3f}"
                     if loop else "") + "[aout]")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(chains),
                        "-map", "[aout]", "-ac", "2", "-ar", "48000", str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        log("  ! Ortam sesi karıştırılamadı, video sessiz üretilecek.")
        return False
    return True


def _count_inputs(args: list[str]) -> int:
    return sum(1 for x in args if x == "-i")


def render_mp4(segs: list[Segment], clips: dict[str, ClipInfo], out: Path, fit: str, hw: bool,
               brand: dict | None = None) -> None:
    """İki aşama: (1) her parça sırayla ara dosyaya, (2) ara dosyalar geçişlerle birleştirilir.
    Böylece 40 tane 4K klip bile 8 GB'lık bir Mac'te bellek taşırmadan işlenir."""
    tmp = out.parent / ".reelcut_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    jobs = []
    lens = []
    for i, s in enumerate(segs):
        c = clips[s.clip_id]
        head = segs[i - 1].transition_dur / 2 if i > 0 else 0.0
        tail = s.transition_dur / 2
        a = max(0.0, s.src_in - head * s.speed)
        b = min(c.duration, s.src_out + tail * s.speed)
        L = round((b - a) / s.speed * OUT_FPS) / OUT_FPS          # ekrandaki süre (geçiş payları dahil)
        lens.append(L)
        ext = "mov" if CODEC == "prores" else "mp4"
        jobs.append((i, s, c, a, b, L, fit, tmp / f"p{i:03d}.{ext}"))

    ram = total_ram_gb()
    workers = 1 if ram < 12 else (2 if ram < 24 else 3)
    done = 0
    with cf.ThreadPoolExecutor(workers) as ex:
        for _ in ex.map(lambda j: _render_part(*j), jobs):
            done += 1
            print(f"\r  parçalar hazırlanıyor: {done}/{len(jobs)}", end="", flush=True)
            if os.environ.get("REELCUT_GUI"):
                print()
                gui("parca", done=done, total=len(jobs))
    print()

    brand = brand or {}
    card = brand.get("kapanis") or {}
    files = [j[-1] for j in jobs]
    if LOOP and card:
        log("  · Döngü sonu açık: kapanış kartı eklenmedi (ikisi birlikte olmaz).")
        card = {}
    if card.get("baslik") or card.get("alt") or (card and brand.get("logo")):
        # kapanış kartı: ayrı bir parça olarak sona eklenir, yumuşak geçişle
        png = tmp / "kapanis.png"
        make_end_card(files[-1], brand, png)
        dur = max(1.0, min(6.0, float(card.get("sure", 2.5))))
        endf = tmp / f"kapanis.{'mov' if CODEC == 'prores' else 'mp4'}"
        inter = (["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"] if CODEC == "prores"
                 else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p"])
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(OUT_FPS), "-i", str(png),
                            "-frames:v", str(int(round(dur * OUT_FPS))), *inter, str(endf)], capture_output=True)
        if r.returncode == 0:
            files.append(endf)
            lens.append(round(dur * OUT_FPS) / OUT_FPS)
        else:
            log("  ! Kapanış kartı üretilemedi, atlanıyor.")
    has_card = len(files) > len(jobs)

    inputs, chains = [], []
    for i, f in enumerate(files):
        inputs += ["-threads", "2", "-i", str(f)]     # çok sayıda girdi: çözücü başına az bellek
        chains.append(f"[{i}:v]setpts=PTS-STARTPTS,settb=1/{OUT_FPS}[v{i}]")
    acc, acc_len = "v0", lens[0]
    card_start = None
    starts = [0.0]
    for i in range(1, len(files)):
        outl = f"x{i}"
        starts.append(acc_len if (i < len(segs) and segs[i - 1].transition == "cut")
                      else acc_len - (segs[i - 1].transition_dur if i < len(segs) else min(0.5, lens[i - 1] * 0.5)))
        if i >= len(segs):                                   # kapanış kartına yumuşak geçiş
            d = min(0.5, lens[i - 1] * 0.5)
            off = acc_len - d
            card_start = off
            chains.append(f"[{acc}][v{i}]xfade=transition=fade:duration={d:.4f}:offset={off:.4f}[{outl}]")
            acc_len = off + lens[i]
        elif segs[i - 1].transition == "cut":
            chains.append(f"[{acc}][v{i}]concat=n=2:v=1:a=0,settb=1/{OUT_FPS}[{outl}]")
            acc_len += lens[i]
        else:
            prev = segs[i - 1]
            d = prev.transition_dur
            xf = TRANSITIONS[prev.transition][0]
            off = acc_len - d
            chains.append(f"[{acc}][v{i}]xfade=transition={xf}:duration={d:.4f}:offset={off:.4f}[{outl}]")
            acc_len = off + lens[i]
        acc = outl
    if LOOP and not has_card and lens[-1] > LOOP_DUR * 2:
        # açılışın ilk karesi sona eklenir; son çekim ona erir → Instagram başa sardığında atlama olmaz
        k = len(files)
        inputs += ["-threads", "2", "-i", str(files[0])]
        chains.append(f"[{k}:v]trim=end_frame=1,setpts=PTS-STARTPTS,"
                      f"tpad=stop_mode=clone:stop_duration={LOOP_DUR + 0.2:.3f},fps={OUT_FPS},settb=1/{OUT_FPS}[lp]")
        chains.append(f"[{acc}][lp]xfade=transition=fade:duration={LOOP_DUR:.3f}:"
                      f"offset={acc_len - LOOP_DUR - 2 / OUT_FPS:.4f}[xl]")      # son kareler tamamen ilk kare
        acc = "xl"
        files_for_logo = len(files) + 1
    else:
        files_for_logo = len(files)
    if brand.get("logo") and Path(brand["logo"]).exists():
        idx = files_for_logo
        inputs += ["-loop", "1", "-framerate", str(OUT_FPS), "-i", str(brand["logo"])]
        chain, acc = logo_overlay_chain(idx, acc, brand, card_start if has_card else None)
        chains.append(chain)
    enc, pix = _encoder_args(hw)
    chains.append(f"[{acc}]format={pix}[vout]")
    graph = ";".join(chains)
    amap: list[str] = []
    if AUDIO:
        aparts = []
        for i in range(len(jobs)):
            fi = segs[i - 1].transition_dur if i > 0 and segs[i - 1].transition != "cut" else 0.03
            fo = segs[i].transition_dur if segs[i].transition != "cut" else 0.03
            if i == len(jobs) - 1 and has_card:
                fo = max(fo, min(0.5, lens[i] * 0.5))
            if LOOP and not has_card:
                if i == len(jobs) - 1:
                    fo = max(fo, LOOP_DUR + 0.1)
                if i == 0:
                    fi = max(fi, 0.12)
            aparts.append((files[i].with_suffix(".wav"), starts[i], lens[i], fi, fo))
        wav = tmp / "ses.wav"
        if mix_audio(aparts, acc_len, wav, loop=LOOP and not has_card):
            inputs += ["-i", str(wav)]
            amap = ["-map", f"{_count_inputs(inputs) - 1}:a", "-c:a", "aac", "-b:a", "192k"]
    print("  birleştiriliyor…", flush=True)
    gui("birlestir")
    cmd = ["ffmpeg", "-y", "-v", "error", "-stats", *inputs,
           "-filter_complex", graph, "-map", "[vout]", *(amap or ["-an"]),
           *enc, "-pix_fmt", pix, "-r", str(OUT_FPS), "-frames:v", str(int(round(acc_len * OUT_FPS))),
           "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
           "-movflags", "+faststart", str(out)]
    r = subprocess.run(cmd)
    if r.returncode != 0:
        die("ffmpeg birleştirme başarısız (yukarıdaki hataya bakın).")
    shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- DaVinci Resolve FCPXML

def rt(seconds: float, fps: int | None = None) -> str:
    """FCPXML rasyonel zaman (kare hizalı)."""
    fps = fps or OUT_FPS
    frames = int(round(seconds * fps))
    if frames == 0:
        return "0s"
    f = Fraction(frames, fps)
    return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"


def rt_src(seconds: float, c: ClipInfo) -> str:
    """Kaynak klibin kare hızında rasyonel zaman (timecode ofseti için)."""
    num, den = (int(x) for x in c.fps_rational.split("/"))
    frames = int(round(seconds * num / den))
    if frames == 0:
        return "0s"
    f = Fraction(frames * den, num)
    return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"


def rfrac(seconds: float) -> str:
    f = Fraction(seconds).limit_denominator(120000)
    if f == 0:
        return "0s"
    return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"


def write_fcpxml(segs: list[Segment], clips: dict[str, ClipInfo], out: Path, name: str, fit: str = "crop") -> None:
    res, fmt_ids, asset_ids = [], {}, {}
    rid = 1
    seq_fmt = f"r{rid}"; rid += 1
    res.append(f'<format id="{seq_fmt}" name="FFVideoFormat{OUT_W}x{OUT_H}p{OUT_FPS}" frameDuration="1/{OUT_FPS}s" '
               f'width="{OUT_W}" height="{OUT_H}" colorSpace="1-1-1 (Rec. 709)"/>')
    for s in segs:
        c = clips[s.clip_id]
        key = (c.width, c.height, c.fps_rational)
        if key not in fmt_ids:
            fmt_ids[key] = f"r{rid}"; rid += 1
            num, den = c.fps_rational.split("/")
            res.append(f'<format id="{fmt_ids[key]}" frameDuration="{den}/{num}s" '
                       f'width="{c.width}" height="{c.height}"/>')
        if c.id not in asset_ids:
            asset_ids[c.id] = f"r{rid}"; rid += 1
            src = "file://" + quote(c.path)
            audio = ' hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000"' if c.has_audio else ""
            res.append(
                f'<asset id="{asset_ids[c.id]}" name="{xml_escape(Path(c.path).stem)}" start="{rt_src(c.tc_start, c)}" '
                f'duration="{rt(c.duration)}" hasVideo="1" format="{fmt_ids[key]}"{audio}>'
                f'<media-rep kind="original-media" src="{xml_escape(src)}"/></asset>')
    fx = {}
    for s in segs:
        if s.transition != "cut":
            rname = TRANSITIONS[s.transition][1]
            if rname not in fx:
                fx[rname] = f"r{rid}"; rid += 1
    uids = {"Cross Dissolve": "FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265",
            "Dip to Color Dissolve": "FxPlug:21A8D6C3-1A36-4D5D-96B3-1DC1ED5AF4E4"}
    for rname, i in fx.items():
        res.append(f'<effect id="{i}" name="{rname}" uid="{uids[rname]}"/>')

    spine, t = [], 0.0
    for i, s in enumerate(segs):
        c = clips[s.clip_id]
        conform = "" if c.matches_output() else f'<adjust-conform type="{"fit" if fit == "blur" else "fill"}"/>'
        key = (c.width, c.height, c.fps_rational)
        if s.reverse or s.ramp or s.speed != 1.0:
            # klip yerel zamanı (time) → kaynak zamanı (value). Rampa: 9 noktalı eğri; ters: değerler azalır.
            t0 = c.tc_start + s.src_in
            D = s.src_out - s.src_in
            start = rfrac(t0)
            ra = ramp_a(s.speed) if s.ramp else 0.0
            n = 8 if s.ramp else 1
            pts = []
            for k in range(n + 1):
                u = k / n
                tl = t0 + (ramp_out(u, ra) * D if s.ramp else u * D / s.speed)
                val = t0 + (D * (1 - u) if s.reverse else D * u)
                pts.append(f'<timept time="{rfrac(tl)}" value="{rfrac(val)}" interp="linear"/>')
            retime = "<timeMap>" + "".join(pts) + "</timeMap>"
        else:
            start, retime = rt_src(c.tc_start + s.src_in, c), ""
        spine.append(
            f'<asset-clip ref="{asset_ids[c.id]}" name="{xml_escape(Path(c.path).stem)}" offset="{rt(t)}" '
            f'start="{start}" duration="{rt(s.dur)}" format="{fmt_ids[key]}" tcFormat="NDF">'
            f'{retime}{conform}</asset-clip>')
        t += s.dur
        if s.transition != "cut" and i < len(segs) - 1:
            rname = TRANSITIONS[s.transition][1]
            spine.append(
                f'<transition name="{rname}" offset="{rt(t - s.transition_dur / 2)}" '
                f'duration="{rt(s.transition_dur)}"><filter-video ref="{fx[rname]}" name="{rname}"/></transition>')
    total = sum(s.dur for s in segs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9">\n'
        "  <resources>\n    " + "\n    ".join(res) + "\n  </resources>\n"
        f'  <library>\n    <event name="ReelCut">\n      <project name="{xml_escape(name)}">\n'
        f'        <sequence format="{seq_fmt}" duration="{rt(total)}" tcStart="0s" tcFormat="NDF">\n'
        "          <spine>\n            " + "\n            ".join(spine) + "\n          </spine>\n"
        "        </sequence>\n      </project>\n    </event>\n  </library>\n</fcpxml>\n")
    out.write_text(xml, encoding="utf-8")


# --------------------------------------------------------------------------- kapak önerisi

def cover_size() -> tuple[int, int]:
    if FORMAT == "youtube":
        return 1280, 720                 # YouTube küçük resim standardı
    if FORMAT == "kare":
        return 1080, 1080
    return 1080, 1920


def frame_scores(c: ClipInfo) -> np.ndarray:
    """Kapak için kare puanı: net, iyi pozlanmış, hareket bulanıklığı yok, yüz varsa bonus."""
    sharp = np.array(c.sharp, float)
    n = len(sharp)
    motion = np.array(c.motion[:n] + [0.0] * (n - len(c.motion)), float)
    bright = np.array(c.bright[:n] + [125.0] * (n - len(c.bright)), float)
    faces = np.array((c.faces or [0] * n)[:n] + [0] * max(0, n - len(c.faces or [])), float)
    s_norm = np.clip(np.log1p(sharp) / 7.0, 0, 1.2)
    expo = 1 - np.clip(np.abs(bright - 130) / 125, 0, 1) ** 2
    still = 1 - np.clip(motion / 25.0, 0, 1)
    score = 0.45 * s_norm + 0.2 * expo + 0.2 * still + 0.15 * np.clip(faces, 0, 2) / 2
    edge = int(0.3 * ANALYSIS_FPS)
    score[:edge] -= 0.3
    if edge:
        score[-edge:] -= 0.3
    return score


def _tr_upper(t: str) -> str:
    return t.replace("i", "İ").replace("ı", "I").upper()


def _title_font(size: int):
    for p in ("/System/Library/Fonts/Supplemental/Arial Black.ttf",
              "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
              "/Library/Fonts/Arial Unicode.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _wrap(draw, text: str, font, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _attention_map(img: Image.Image) -> np.ndarray:
    """Kapak görüntüsünde yüz + görsel dikkat haritası (yazı nereye konmasın)."""
    W, H = img.size
    sw = 96
    sh = max(8, int(sw * H / W))
    small = np.asarray(img.convert("L").resize((sw, sh), Image.BILINEAR), np.float32) / 255
    m = _saliency(small)
    det = _face_detector()
    if det is not None:
        fw = 640
        fh = int(fw * H / W)
        g = np.asarray(img.convert("L").resize((fw, fh)), np.uint8)
        try:
            faces = det.detectMultiScale(g, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24))
        except Exception:
            faces = []
        for (x, y, w, h) in faces:
            x1, y1 = int(x / fw * sw), int(y / fh * sh)
            x2, y2 = int((x + w) / fw * sw) + 1, int((y + h * 1.3) / fh * sh) + 1
            m[max(0, y1 - 2):y2 + 2, max(0, x1 - 2):x2 + 2] += 3.0
    return m


def draw_title(img: Image.Image, text: str) -> Image.Image:
    """Kapak yazısı: kalın, beyaz, siyah konturlu. Dikeyde Instagram grid kırpmasına (3:4) göre güvenli
    bölgede, YouTube'da sol altta büyük."""
    img = img.copy().convert("RGB")
    W, H = img.size
    text = _tr_upper(text.strip())
    d = ImageDraw.Draw(img)
    yt = FORMAT == "youtube"
    max_w = int(W * (0.62 if yt else 0.86))
    size = int(H * (0.15 if yt else 0.065))
    while size > 24:
        font = _title_font(size)
        lines = _wrap(d, text, font, max_w)
        if len(lines) <= 3 and all(d.textlength(l, font=font) <= max_w for l in lines):
            break
        size = int(size * 0.92)
    line_h = int(size * 1.12)
    block_h = line_h * len(lines)
    stroke = max(3, size // 11)
    # yazıyı konunun (yüz / dikkat çeken bölge) üstüne değil, en boş banda koy
    wmap = _attention_map(img)
    if yt:
        options = [("alt", int(H * 0.92) - block_h), ("ust", int(H * 0.08))]
        x0 = int(W * 0.05)
        box = lambda y: (x0, y, x0 + max_w, y + block_h)
    else:
        # dikey: Instagram grid'i ortadaki 3:4'ü gösterir, altta arayüz var → güvenli bantlar
        if FORMAT == "kare":
            centers = [0.2, 0.8]
        else:
            centers = [0.24, 0.68, 0.40]
        options = [(str(c), int(H * c) - block_h // 2) for c in centers]
        x0 = None
        box = lambda y: ((W - max_w) // 2, y, (W + max_w) // 2, y + block_h)
    def cost(y):
        x1, y1, x2, y2 = box(y)
        h, w = wmap.shape
        return float(wmap[int(y1 / H * h):max(int(y1 / H * h) + 1, int(y2 / H * h)),
                          int(x1 / W * w):max(int(x1 / W * w) + 1, int(x2 / W * w))].mean())
    y0 = min(options, key=lambda o: cost(o[1]))[1]
    # yazının arkasına hafif karartma (okunurluk)
    shade = Image.new("L", img.size, 0)
    sd = ImageDraw.Draw(shade)
    pad = int(size * 0.5)
    if yt:
        sd.rectangle([0, y0 - pad, int(W * 0.75), H], fill=110)
    else:
        sd.rectangle([0, y0 - pad, W, y0 + block_h + pad], fill=90)
    from PIL import ImageFilter
    shade = shade.filter(ImageFilter.GaussianBlur(pad))
    img = Image.composite(Image.new("RGB", img.size, (0, 0, 0)), img, shade)
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        lw = d.textlength(line, font=font)
        x = x0 if yt else int((W - lw) / 2)
        y = y0 + i * line_h
        d.text((x, y), line, font=font, fill=(255, 255, 255), stroke_width=stroke, stroke_fill=(0, 0, 0))
    return img


def render_cover_frame(c: ClipInfo, t: float, fx: float, fy: float) -> Image.Image:
    W, H = cover_size()
    vf = [f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos",
          f"crop=w={W}:h={H}:x='clip({fx}*iw-ow/2,0,iw-ow)':y='clip({fy}*ih-oh/2,0,ih-oh)'"]
    if c.hdr and hdr_filter(c):
        vf.append(hdr_filter(c))
    vf += ["format=rgb24"]
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", c.path, "-frames:v", "1",
                        "-vf", ",".join(vf), "-f", "rawvideo", "-"], capture_output=True)
    if len(r.stdout) < W * H * 3:
        return Image.new("RGB", (W, H), (30, 30, 30))
    return Image.frombuffer("RGB", (W, H), r.stdout[: W * H * 3]).copy()


def face_aware_focus(c: ClipInfo, t: float, fx: float, fy: float) -> tuple[float, float]:
    """Kapakta yüz varsa kırpmayı yüze göre ayarla: yüz yatayda ortada, dikeyde üst üçte birde (baş kesilmesin)."""
    det = _face_detector()
    if det is None:
        return fx, fy
    im = grab_frame(c, t, 640)
    g = np.asarray(im.convert("L"), np.uint8)
    try:
        faces = det.detectMultiScale(g, scaleFactor=1.1, minNeighbors=5, minSize=(28, 28))
    except Exception:
        return fx, fy
    if len(faces) == 0:
        return fx, fy
    x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
    W, H = im.size
    cx, cy = (x + w / 2) / W, (y + h / 2) / H
    CW, CH = cover_size()
    src_ar, out_ar = W / H, CW / CH
    if src_ar < out_ar:                       # kaynak daha "uzun": dikey kırpılıyor
        ch = src_ar / out_ar                  # kırpma yüksekliği / kaynak yüksekliği
        fy = min(1.0, max(0.0, cy + 0.12 * ch))
        fx = cx
    else:
        fx = cx
    return round(fx, 3), round(fy, 3)


def make_covers(segs: list[Segment], clips: dict[str, ClipInfo], plan: dict, outdir: Path) -> list[dict]:
    """3 kapak adayı: yapay zekânın seçtiği kare (varsa) + kurgudaki kliplerin en iyi kareleri."""
    cdir = outdir / "kapak"
    cdir.mkdir(exist_ok=True)
    for old in cdir.glob("kapak_*.jpg"):
        old.unlink()
    cands: list[dict] = []
    cv = plan.get("cover") or {}
    if cv.get("clip_id") in clips:
        c = clips[cv["clip_id"]]
        sc = frame_scores(c)
        i0 = int(float(cv.get("time", 0)) * ANALYSIS_FPS)
        lo_i, hi_i = max(0, i0 - 2), min(len(sc), i0 + 3)        # ±0.5 sn içinde en net kare
        bi = lo_i + int(np.argmax(sc[lo_i:hi_i])) if hi_i > lo_i else min(i0, len(sc) - 1)
        fx = _unit(cv.get("subject_x"))
        fy = _unit(cv.get("subject_y"))
        cands.append({"clip": c, "t": bi / ANALYSIS_FPS,
                      "fx": fx if fx is not None else (c.focus_x[bi] if bi < len(c.focus_x) else 0.5),
                      "fy": fy if fy is not None else (c.focus_y[bi] if bi < len(c.focus_y) else 0.5),
                      "why": "Yapay zekânın seçtiği kare"})
    pool = []
    for s in segs:
        c = clips[s.clip_id]
        sc = frame_scores(c)
        i0 = max(0, int((s.src_in - 0.5) * ANALYSIS_FPS))
        i1 = min(len(sc), int((s.src_out + 0.5) * ANALYSIS_FPS) + 1)
        if i1 <= i0:
            continue
        bi = i0 + int(np.argmax(sc[i0:i1]))
        pool.append((float(sc[bi]), c, bi))
    pool.sort(key=lambda x: x[0], reverse=True)
    used = {x["clip"].id for x in cands}
    for score, c, bi in pool:
        if len(cands) >= 3:
            break
        if c.id in used:
            continue
        used.add(c.id)
        has_face = bi < len(c.faces) and c.faces[bi] > 0
        cands.append({"clip": c, "t": bi / ANALYSIS_FPS,
                      "fx": c.focus_x[bi] if bi < len(c.focus_x) else 0.5,
                      "fy": c.focus_y[bi] if bi < len(c.focus_y) else 0.5,
                      "why": "En net, iyi ışıklı kare" + (" (yüz var)" if has_face else "")})
    title = (cv.get("title") or plan.get("hook_text") or "").strip()
    thumbs = []
    for k, cd in enumerate(cands, 1):
        cd["fx"], cd["fy"] = face_aware_focus(cd["clip"], cd["t"], cd["fx"], cd["fy"])
        img = render_cover_frame(cd["clip"], cd["t"], cd["fx"], cd["fy"])
        img.save(cdir / f"kapak_{k}.jpg", "JPEG", quality=92)
        shown = img
        if title:
            shown = draw_title(img, title)
            shown.save(cdir / f"kapak_{k}_yazili.jpg", "JPEG", quality=92)
        cd["file"] = f"kapak_{k}.jpg"
        thumbs.append(shown)
    # hepsini yan yana gösteren özet
    if thumbs:
        tw = 360 if FORMAT == "youtube" else 240
        th = int(tw * thumbs[0].height / thumbs[0].width)
        sheet = Image.new("RGB", (len(thumbs) * (tw + 12) + 12, th + 54), (18, 18, 18))
        dd = ImageDraw.Draw(sheet)
        for k, im in enumerate(thumbs):
            x = 12 + k * (tw + 12)
            sheet.paste(im.resize((tw, th), Image.LANCZOS), (x, 12))
            dd.text((x, th + 20), f"{k + 1}: {Path(cands[k]['clip'].path).name} @ {cands[k]['t']:.1f}s",
                    fill=(230, 230, 230), font=_font(15))
        sheet.save(cdir / "kapaklar_ozet.jpg", "JPEG", quality=88)
    return [{"file": cd["file"], "clip": Path(cd["clip"].path).name, "t": round(cd["t"], 2), "why": cd["why"]}
            for cd in cands] + ([{"title": title}] if title else [])


# --------------------------------------------------------------------------- marka: logo ve kapanış kartı

def _load_logo(path: str) -> Image.Image | None:
    try:
        return Image.open(path).convert("RGBA")
    except Exception:
        log(f"  ! Logo açılamadı: {path}")
        return None


def make_end_card(last_part: Path, brand: dict, out_png: Path) -> None:
    """Kapanış kartı: son karenin bulanık hâli üzerinde logo + başlık + alt satır (adres, @hesap vb.)."""
    W, H = OUT_W, OUT_H
    r = subprocess.run(["ffmpeg", "-v", "error", "-sseof", "-0.3", "-i", str(last_part), "-frames:v", "1",
                        "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
    if len(r.stdout) >= W * H * 3:
        bg = Image.frombuffer("RGB", (W, H), r.stdout[: W * H * 3]).copy()
    else:
        bg = Image.new("RGB", (W, H), (25, 25, 28))
    from PIL import ImageEnhance, ImageFilter
    bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(max(12, W // 30)))).enhance(0.42)
    card = brand.get("kapanis") or {}
    title, sub = (card.get("baslik") or "").strip(), (card.get("alt") or "").strip()
    d = ImageDraw.Draw(bg)
    vertical = H > W
    items = []          # (yükseklik, çizim fonksiyonu)
    logo = _load_logo(brand["logo"]) if brand.get("logo") else None
    if logo:
        lw = int(W * (0.42 if vertical else 0.2))
        lh = int(logo.height * lw / logo.width)
        if lh > H * 0.3:
            lh = int(H * 0.3)
            lw = int(logo.width * lh / logo.height)
        logo = logo.resize((lw, lh), Image.LANCZOS)
        items.append((lh, lambda y, lg=logo: bg.paste(lg, ((W - lg.width) // 2, y), lg)))
    for text, scale, color in ((title, 0.075 if vertical else 0.055, (255, 255, 255)),
                               (sub, 0.042 if vertical else 0.03, (225, 225, 228))):
        if not text:
            continue
        size = int(W * scale) if vertical else int(H * scale * 1.9)
        font = _title_font(size)
        lines = _wrap(d, text, font, int(W * 0.84))
        lh = int(size * 1.25)
        def draw(y, lines=lines, font=font, lh=lh, color=color, size=size):
            for i, ln in enumerate(lines):
                x = (W - d.textlength(ln, font=font)) / 2
                d.text((x, y + i * lh), ln, font=font, fill=color, stroke_width=max(1, size // 18),
                       stroke_fill=(0, 0, 0))
        items.append((lh * len(lines), draw))
    gap = int(H * 0.035)
    total = sum(h for h, _ in items) + gap * max(0, len(items) - 1)
    y = int(H * (0.44 if vertical else 0.5)) - total // 2
    for h, fn in items:
        fn(y)
        y += h + gap
    bg.save(out_png)


def logo_overlay_chain(idx: int, acc: str, brand: dict, end_at: float | None) -> tuple[str, str]:
    """Logoyu köşeye bindirir. Dikeyde Instagram/TikTok arayüzünün kapladığı üst ve alt bantlardan uzak durur."""
    pct = max(4, min(35, float(brand.get("logo_boyut", 14))))
    lw = int(OUT_W * pct / 100) // 2 * 2
    op = max(0.2, min(1.0, float(brand.get("logo_opaklik", 0.92))))
    m = int(OUT_W * 0.04)
    vertical = OUT_H > OUT_W
    top = int(OUT_H * 0.09) if vertical else m
    bottom = int(OUT_H * 0.22) if vertical else m
    pos = {"sag-ust": (f"W-w-{m}", f"{top}"), "sol-ust": (f"{m}", f"{top}"),
           "sag-alt": (f"W-w-{m}", f"H-h-{bottom}"), "sol-alt": (f"{m}", f"H-h-{bottom}")}
    x, y = pos.get(brand.get("logo_konum", "sag-ust"), pos["sag-ust"])
    enable = f":enable='lt(t,{end_at:.3f})'" if end_at is not None else ""
    chain = (f"[{idx}:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={op}[lg];"
             f"[{acc}][lg]overlay=x={x}:y={y}{enable}:shortest=1[lgo]")
    return chain, "lgo"


# --------------------------------------------------------------------------- rapor

def write_report(segs: list[Segment], clips: dict[str, ClipInfo], plan: dict, out: Path, mode: str,
                 covers: list[dict] | None = None) -> None:
    total = sum(s.dur for s in segs)
    style_line = STYLES[STYLE]["label"]
    if STYLE == "otomatik" and plan.get("detected_style") in STYLES:
        style_line += f" → yapay zekânın seçtiği: **{STYLES[plan['detected_style']]['label']}**"
    L = [f"# Kurgu raporu\n",
         f"- Platform: **{PLATFORMS[FORMAT]['label']}**, {OUT_W}×{OUT_H}, {OUT_FPS} fps, "
         f"{CODEC.upper()}, kalite: {QUALITY}",
         f"- Kurgu tipi: {style_line}",
         f"- Toplam süre: **{total:.1f} sn**, {len(segs)} parça, {len(clips)} klipten",
         f"- Planlayan: {mode}"
         + (f" · versiyon {plan['_variant']['key']} ({plan['_variant']['label']})" if plan.get("_variant") else "")
         + "\n"]
    if plan.get("story"):
        L.append(f"**Hikâye:** {plan['story']}\n")
    if plan.get("hook_text"):
        L.append(f"**Hook metni önerisi:** {plan['hook_text']}\n")
    if plan.get("music_mood"):
        L.append(f"**Müzik önerisi:** {plan['music_mood']}\n")
    if plan.get("caption"):
        L.append(f"**Açıklama önerisi:**\n\n> {plan['caption']}\n")
    L.append("## Sıra\n\n| # | Videoda | Klip | Kullanılan an | Hız | Rol | Çekim | Sonraki geçiş | Neden |\n"
             "|---|---|---|---|---|---|---|---|---|")
    t = 0.0
    for i, s in enumerate(segs, 1):
        tr = "kesme" if s.transition == "cut" else f"{s.transition} {s.transition_dur:.2f}s"
        hiz = "normal" if s.speed == 1 else (f"ağır çekim ×{s.speed:g}" if s.speed < 1 else f"hızlı ×{s.speed:g}")
        if s.zoom:
            hiz += " · yakınlaş" if s.zoom > 0 else " · uzaklaş"
        if s.reverse:
            hiz += " · ters"
        if s.ramp:
            hiz += " · hız rampası"
        if s.punch > 1.01:
            hiz += f" · yakın plan ×{s.punch:g}"
        L.append(f"| {i} | {t:.1f}–{t + s.dur:.1f}s | {Path(clips[s.clip_id].path).name} | "
                 f"{s.src_in:.2f}–{s.src_out:.2f}s | {hiz} | {s.role} | {s.shot} | {tr} | {s.reason} |")
        t += s.dur
    if plan.get("_cila"):
        L.append("\n## Programın kurguda yaptığı düzeltmeler\n")
        for ch in plan["_cila"]:
            L.append(f"- {ch}")
    if covers:
        L.append("\n## Kapak önerileri (kapak/ klasöründe)\n")
        for cv in covers:
            if "title" in cv:
                L.append(f"\nKapak yazısı: **{cv['title']}** (yazılı hâlleri `_yazili.jpg`)")
            else:
                L.append(f"- `{cv['file']}`: {cv['clip']} @ {cv['t']:.1f} sn · {cv['why']}")
    groups: dict[str, list] = {}
    for c in clips.values():
        if c.scene and c.takes > 1:
            groups.setdefault(c.scene, []).append(c)
    if groups:
        used_ids = {s.clip_id for s in segs}
        L.append("\n## Aynı sahnenin tekrar çekimleri\n")
        L.append("Her sahneden en fazla bir çekim kullanıldı. ★ = en iyi bulunan çekim.\n")
        for sc, members in sorted(groups.items()):
            names = []
            for c in members:
                nm = Path(c.path).name + (" ★" if c.best_take else "")
                names.append(f"**{nm} (kullanıldı)**" if c.id in used_ids else nm)
            L.append(f"- Sahne {sc[1:]}: " + ", ".join(names))
    if plan.get("dropped"):
        L.append("\n## Kullanılmayanlar\n")
        for d in plan["dropped"]:
            if not isinstance(d, dict):
                continue
            c = clips.get(d.get("clip_id"))
            L.append(f"- {Path(c.path).name if c else d.get('clip_id', '?')}: {d.get('reason') or '—'}")
    out.write_text("\n".join(L) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- ana akış

def save_plan(path: Path, segs: list[Segment], clips: dict[str, ClipInfo], plan: dict, settings: dict) -> None:
    used = {s.clip_id for s in segs}
    data = {
        "_aciklama": "Bu dosyayı düzenleyip `python3 reelcut.py --render plan.json` ile yeniden üretebilirsin. "
                     "Sırayı değiştirmek için segments içindeki blokların yerini değiştir; "
                     "src_in/src_out kaynak klipteki saniye; speed 0.5 = ağır çekim, 2 = hızlı; transition: " + ", ".join(TRANSITIONS),
        "settings": settings,
        "clips": {cid: {"path": c.path} for cid, c in clips.items() if cid in used},
        "segments": [asdict(s) for s in segs],
        "meta": {k: plan.get(k) for k in ("detected_style", "story", "hook_text", "caption", "music_mood", "dropped",
                                           "cover", "_variant", "_duzenlendi", "clip_notes", "_cila")},
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def produce(segs, clips, plan, outdir: Path, settings: dict, mode: str) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    save_plan(outdir / "plan.json", segs, clips, plan, settings)
    stem = FORMAT
    write_fcpxml(segs, clips, outdir / f"{stem}.fcpxml", settings.get("name", "Reel"), settings.get("fit", "crop"))
    covers = []
    try:
        covers = make_covers(segs, clips, plan, outdir)
    except Exception as e:      # kapak hatası videoyu engellemesin
        log(f"  ! Kapak üretilemedi: {e}")
    write_report(segs, clips, plan, outdir / "rapor.md", mode, covers)
    total = sum(s.dur for s in segs)
    log(f"\n▶ Video oluşturuluyor ({len(segs)} parça, {total:.1f} sn, {OUT_W}x{OUT_H} {OUT_FPS}fps "
        f"{CODEC.upper()} / {QUALITY})…")
    ext = CODECS[CODEC]["ext"]
    render_mp4(segs, clips, outdir / f"{stem}.{ext}", settings.get("fit", "crop"), settings.get("hw", False),
               settings.get("marka"))
    log(f"\n✓ Bitti → {outdir}")
    v = plan.get("_variant") or {}
    gui("versiyon", dir=str(outdir), video=str(outdir / f"{stem}.{ext}"), key=v.get("key", ""),
        platform=FORMAT, platform_label=PLATFORMS[FORMAT]["label"],
        label=v.get("label", ""), sure=round(total, 1), parca=len(segs), hikaye=plan.get("story", ""))
    log(f"   {stem}.{ext}     → {PLATFORMS[FORMAT]['label']}, {OUT_W}x{OUT_H}, {OUT_FPS}fps, "
        f"{CODEC.upper()}, kalite: {QUALITY}")
    log(f"   {stem}.fcpxml  → DaVinci Resolve: File > Import > Timeline")
    log("   kapak/       → 3 kapak önerisi (yazılı + yazısız), kapaklar_ozet.jpg")
    log("   rapor.md     → hangi klip neden seçildi, hook/açıklama önerisi")
    log("   plan.json    → elle düzenleyip --render ile yeniden üretebilirsin")


def write_comparison(summary, clips: dict[str, ClipInfo], outdir: Path) -> None:
    L = ["# Alternatif kurgular\n",
         "| Versiyon | Klasör | Açılış | Parça | Süre | Hikâye |", "|---|---|---|---|---|---|"]
    for v, segs, plan, vdir in summary:
        h = segs[0]
        opening = f"{Path(clips[h.clip_id].path).name}" + (f" — {h.shot}" if h.shot else "")
        total = sum(s.dur for s in segs)
        L.append(f"| **{v['key']}** {v['label']} | `{vdir.name}/` | {opening} | {len(segs)} | {total:.1f} sn | "
                 f"{(plan.get('story') or '').replace('|', '/')} |")
    L.append("\nHer klasörde video, Resolve dosyası, kapak önerileri ve ayrıntılı rapor var.")
    (outdir / "karsilastirma.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def cmd_render(plan_path: Path, args) -> None:
    check_tools()
    plan_path = plan_path.resolve()
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    clips = {}
    for cid, v in data["clips"].items():
        c = probe(Path(v["path"]), cid)
        if not c:
            die(f"Klip bulunamadı: {v['path']}")
        clips[cid] = c
    # analizleri (netlik, konu konumu) önbellekten yükle — akıllı kırpma ve kapak için gerekli
    by_dir: dict[Path, list[ClipInfo]] = {}
    for c in clips.values():
        by_dir.setdefault(Path(c.path).parent, []).append(c)
    for d, cl in by_dir.items():
        analyze_all(cl, d / ".reelcut_cache", quiet=True)
    settings = data.get("settings", {})
    if args.format:
        if args.format not in PLATFORMS:
            die(f"--render ile tek platform verilebilir: {', '.join(PLATFORMS)}")
        settings["format"] = args.format
        settings["fit"] = PLATFORMS[args.format]["fit"]
    if args.k4:
        settings["k4"] = True
    for key, val in (("fps", args.fps), ("kalite", args.kalite), ("codec", args.codec)):
        if val:
            settings[key] = val
    set_format(settings.get("format", "reel"), settings.get("k4", False), settings.get("style", "otomatik"))
    fps = settings.get("fps", 30)
    if fps == "otomatik":
        fps = pick_auto_fps(clips.values())
    set_output(int(fps), settings.get("kalite", "yuksek"), settings.get("codec", "h264"))
    global AUDIO, LOOP
    if args.dongu or args.dongusuz:
        settings["dongu"] = bool(args.dongu) and not args.dongusuz
    LOOP = bool(settings.get("dongu", False))
    if args.ses:
        settings["ses"] = args.ses
    AUDIO = settings.get("ses", "ortam") == "ortam"
    fields = set(Segment.__dataclass_fields__)
    segs = [Segment(**{k: v for k, v in s.items() if k in fields}) for s in data["segments"]]
    for s in segs:
        normalize_segment(s, clips[s.clip_id])
    segs[-1].transition, segs[-1].transition_dur = "cut", 0.0
    if args.cila:
        for d, cl in by_dir.items():
            motion_pass(cl, d / ".reelcut_cache")
        group_takes(list(clips.values()))
        meta0 = data.get("meta", {})
        changes = polish(segs, clips, {"clip_notes": meta0.get("clip_notes"),
                                       "_target": settings.get("target_duration", 0)})
        meta0["_cila"] = (meta0.get("_cila") or []) + changes
        data["meta"] = meta0
        for ch in changes:
            log(f"  · Kurgu düzeltmesi: {ch}")
        if not changes:
            log("  · Kurgu zaten kurallara uygun, değişiklik yapılmadı.")
    fix_transitions(segs, clips)
    if args.fit:
        settings["fit"] = args.fit
    if args.hw:
        settings["hw"] = True
    if args.logo:
        settings.setdefault("marka", {}).update({"logo": str(Path(args.logo).expanduser().resolve()),
                                                 "logo_konum": args.logo_konum, "logo_boyut": args.logo_boyut})
    if args.kapanis_baslik or args.kapanis_alt:
        settings.setdefault("marka", {})["kapanis"] = {"baslik": args.kapanis_baslik, "alt": args.kapanis_alt,
                                                       "sure": args.kapanis_sure}
    if args.onizleme:
        # hızlı taslak: yarım çözünürlük, en hızlı kodlama, sadece video
        global OUT_W, OUT_H
        OUT_W, OUT_H = OUT_W // 4 * 2, OUT_H // 4 * 2
        set_output(OUT_FPS, "taslak", "h264")
        out = plan_path.parent / "onizleme.mp4"
        log(f"▶ Hızlı önizleme ({OUT_W}x{OUT_H})…")
        render_mp4(segs, clips, out, settings.get("fit", "akilli"), settings.get("hw", False), settings.get("marka"))
        gui("onizleme", video=str(out))
        log(f"✓ Önizleme hazır → {out}")
        return
    meta = data.get("meta", {})
    produce(segs, clips, meta, plan_path.parent, settings, "plan.json (elle düzenlenmiş)")
    gui("bitti", dir=str(plan_path.parent))


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Kısa kliplerden otomatik Reel / TikTok / YouTube kurgusu",
        epilog="Kurgu tipleri: " + "; ".join(f"{k} = {v['label']}" for k, v in STYLES.items())
               + ".  Platformlar: " + "; ".join(f"{k} = {v['label']}" for k, v in PLATFORMS.items()))
    ap.add_argument("folder", nargs="?", help="Kliplerin olduğu klasör")
    ap.add_argument("-f", "--format", default=None,
                    help="Platform: reel (varsayılan), tiktok, shorts, youtube, kare. Birden çok platform için "
                         "virgülle: reel,tiktok,youtube (analiz bir kez yapılır, her platform ayrı kurgulanır)")
    ap.add_argument("-t", "--tip", choices=list(STYLES), default="otomatik",
                    help="Kurgu tipi: otomatik (varsayılan), yemek, mekan, gezi, vlog, urun, etkinlik, aksiyon, emlak, genel")
    ap.add_argument("--4k", dest="k4", action="store_true", help="4K çıktı (youtube 3840x2160, reel 2160x3840)")
    ap.add_argument("--fps", choices=[str(f) for f in FPS_CHOICES] + ["otomatik"], default=None,
                    help="Kare hızı: 24 (sinematik), 25, 30 (varsayılan), 50, 60 (akıcı), otomatik (kliplere göre)")
    ap.add_argument("-k", "--kalite", choices=list(QUALITIES), default=None,
                    help="taslak, standart, yuksek (varsayılan), maksimum")
    ap.add_argument("-c", "--codec", choices=list(CODECS), default=None,
                    help="h264 (varsayılan), hevc (daha küçük dosya), prores (Resolve master, .mov)")
    ap.add_argument("-o", "--out", help="Çıktı klasörü (varsayılan: <klasör>/ReelCut_<format>)")
    ap.add_argument("-d", "--duration", type=float, default=None,
                    help="Hedef süre (sn); varsayılan platforma ve kurgu tipine göre (ör. reel 30, tiktok 20, youtube 60)")
    ap.add_argument("-b", "--brief", default="", help='Ne anlatsın? ör. "Kapadokya gezisi, enerjik, gün doğumu ile bitsin"')
    ap.add_argument("--fit", choices=["akilli", "orta", "blur", "crop"], default=None,
                    help="Formata uymayan klipler: akilli = konuyu takip ederek kırp, orta = ortadan kırp, "
                         "blur = bulanık arka planla sığdır (varsayılan: reel/tiktok/kare akilli, youtube blur)")
    ap.add_argument("-a", "--alternatif", type=int, choices=[1, 2, 3], default=1,
                    help="Kaç farklı kurgu üretilsin (1-3). Her biri ayrı klasöre: A_klasik, B_dinamik, C_hikaye")
    ap.add_argument("--no-ai", action="store_true", help="Claude API kullanmadan yerel kurgu")
    ap.add_argument("--model", default=os.environ.get("REELCUT_MODEL", DEFAULT_MODEL))
    ap.add_argument("--hw", action="store_true", help="Mac donanım encoder'ı (daha hızlı, biraz daha büyük dosya)")
    ap.add_argument("--tum-cekimler", action="store_true",
                    help="Aynı sahnenin birden çok çekimine izin ver (varsayılan: her sahneden en iyi tek çekim)")
    ap.add_argument("--haric", action="append", default=[], metavar="DOSYA_ADI",
                    help="Bu klibi kurguya katma (birden çok kez yazılabilir)")
    ap.add_argument("--logo", help="Logo görseli (şeffaf PNG önerilir)")
    ap.add_argument("--logo-konum", choices=["sag-ust", "sol-ust", "sag-alt", "sol-alt"], default="sag-ust")
    ap.add_argument("--logo-boyut", type=float, default=14, help="Logo genişliği, video genişliğinin yüzdesi")
    ap.add_argument("--kapanis-baslik", default="", help="Kapanış kartı başlığı (ör. işletme adı)")
    ap.add_argument("--kapanis-alt", default="", help="Kapanış kartı alt satırı (adres, telefon, @hesap)")
    ap.add_argument("--kapanis-sure", type=float, default=2.5, help="Kapanış kartı süresi (sn)")
    ap.add_argument("--cila", action="store_true",
                    help="--render ile: kayıtlı plana kurgu kurallarını (ritim, sıra, geçiş) uygula, yapay zekâ çağrılmaz")
    ap.add_argument("--acilis", metavar="DOSYA_ADI", default=None,
                    help="Açılış (ilk) videosu bu dosya olsun, ör. IMG_0906.MOV")
    ap.add_argument("--dongu", action="store_true", help="Döngü sonu: video sonunda ilk kareye erir, başa sorunsuz bağlanır")
    ap.add_argument("--dongusuz", action="store_true", help="Plandaki döngü sonu ayarını kapat (--render ile)")
    ap.add_argument("--ses", choices=["ortam", "kapali"], default=None,
                    help="ortam: kliplerin kendi sesi videoda kalır (varsayılan); kapali: sessiz video")
    ap.add_argument("--cilasiz", action="store_true", help="Kurgu kurallarını uygulama (yapay zekânın planı aynen)")
    ap.add_argument("--onizleme", action="store_true",
                    help="--render ile: yarım çözünürlükte hızlı taslak (onizleme.mp4), başka dosya üretmez")
    ap.add_argument("--render", metavar="PLAN_JSON", help="Düzenlenmiş plan.json'dan yeniden üret")
    args = ap.parse_args()

    if args.render:
        return cmd_render(Path(args.render).expanduser(), args)
    if not args.folder:
        ap.print_help()
        sys.exit(1)

    check_tools()
    formats = [f.strip() for f in (args.format or "reel").split(",") if f.strip()]
    for f in formats:
        if f not in PLATFORMS:
            die(f"Bilinmeyen platform: {f} (seçenekler: {', '.join(PLATFORMS)})")
    formats = list(dict.fromkeys(formats))
    multi_platform = len(formats) > 1
    style = args.tip
    set_format(formats[0], args.k4, style)
    folder = Path(args.folder).expanduser().resolve()
    if not folder.is_dir():
        die(f"Klasör yok: {folder}")
    excluded = set(args.haric)
    files = sorted(p for p in folder.iterdir()
                   if p.suffix.lower() in VIDEO_EXTS and not p.name.startswith(".") and p.name not in excluded)
    # numaralar klasördeki tüm kliplere göre verilir (hariç tutma numaraları kaydırmasın)
    all_files = sorted(p.name for p in folder.iterdir()
                       if p.suffix.lower() in VIDEO_EXTS and not p.name.startswith("."))
    num = {n: i + 1 for i, n in enumerate(all_files)}
    if excluded:
        log(f"  {len(excluded)} klip kurgu dışı bırakıldı.")
    if not files:
        die("Klasörde video bulunamadı (.mov/.mp4/.m4v).")

    take_lock(folder)
    log(f"▶ {len(files)} video okunuyor…")
    clips_list = [c for p in files if (c := probe(p, f"C{num[p.name]:02d}"))]
    if any(c.hdr for c in clips_list) and not hdr_filter():
        log("  ! HDR klip var ama ffmpeg renk dönüşümü yapamıyor; renkler soluk çıkabilir.")
    fps_setting = args.fps or "30"
    out_fps = pick_auto_fps(clips_list) if fps_setting == "otomatik" else int(fps_setting)
    set_output(out_fps, args.kalite or "yuksek", args.codec or "h264")
    slow_src = sum(1 for c in clips_list if c.fps < out_fps * 0.9)
    if slow_src > len(clips_list) / 2:
        log(f"  ! Kliplerin çoğu {out_fps}fps'ten düşük; {out_fps}fps çıktı ek akıcılık getirmez (kareler tekrarlanır).")
    log("▶ Kliplerin analiz ediliyor (netlik, hareket, ışık)…")
    analyze_all(clips_list, folder / ".reelcut_cache")
    motion_pass(clips_list, folder / ".reelcut_cache")
    rank_quality(clips_list)
    clips = {c.id: c for c in clips_list}
    global ONE_TAKE_PER_SCENE, CILA, AUDIO, LOOP
    LOOP = bool(args.dongu)
    ONE_TAKE_PER_SCENE = not args.tum_cekimler
    CILA = not args.cilasiz
    AUDIO = (args.ses or "ortam") == "ortam"
    groups = group_takes(clips_list)
    global OPENING
    if args.acilis:
        oc = next((c for c in clips_list if Path(c.path).name.lower() == args.acilis.lower()), None)
        if not oc:
            log(f"  ! Açılış videosu bulunamadı ya da kurgu dışında: {args.acilis}")
        else:
            OPENING = oc.id
            for g in groups:                  # senin seçtiğin çekim, sahnesinin kullanılan çekimi olur
                if any(c is oc for c in g):
                    for c in g:
                        c.best_take = c is oc
            log(f"▶ Açılış videosu: {Path(oc.path).name}")
    multi = [g for g in groups if len(g) > 1]
    if multi:
        extra = sum(len(g) - 1 for g in multi)
        log(f"▶ Aynı sahnenin tekrar çekimleri: {len(clips_list)} klip → {len(groups)} sahne "
            f"({len(multi)} sahnede toplam {extra} tekrar çekim)"
            + ("; her sahneden en fazla bir çekim kullanılacak." if ONE_TAKE_PER_SCENE else "."))
        for g in multi:
            log(f"    Sahne {g[0].scene[1:]}: " + ", ".join(Path(c.path).name + ("★" if c.best_take else "") for c in g))

    use_ai = not args.no_ai and bool(os.environ.get("ANTHROPIC_API_KEY"))
    if not args.no_ai and not use_ai:
        log("  ! ANTHROPIC_API_KEY tanımlı değil → yapay zekâsız (yerel) kurgu yapılıyor.")
    if not use_ai and style == "otomatik":
        log("  ! Otomatik tip seçimi yapay zekâ ister; yerel modda 'genel' kurgu uygulanıyor.")
        style = "genel"
    brand = {}
    if args.logo:
        brand.update({"logo": str(Path(args.logo).expanduser().resolve()), "logo_konum": args.logo_konum,
                      "logo_boyut": args.logo_boyut})
    if args.kapanis_baslik or args.kapanis_alt:
        brand["kapanis"] = {"baslik": args.kapanis_baslik, "alt": args.kapanis_alt, "sure": args.kapanis_sure}
    mode = f"Claude ({args.model})" if use_ai else "yerel analiz"
    nv = args.alternatif
    last_out = None
    for pi, fmt in enumerate(formats):
        # 4K sadece YouTube'a uygulanır (çoklu platformda dikey 4K gereksiz büyük dosya)
        set_format(fmt, args.k4 and (fmt == "youtube" or not multi_platform), style)
        duration = args.duration or default_duration(fmt, style)
        fit = args.fit or PLATFORMS[fmt]["fit"]
        if multi_platform:
            log(f"\n════ Platform {pi + 1}/{len(formats)}: {PLATFORMS[fmt]['label']} ════")
            gui("platform", i=pi, n=len(formats), platform=fmt, label=PLATFORMS[fmt]["label"])
        log(f"▶ Kurgu planlanıyor: {PLATFORMS[fmt]['label']} · {STYLES[style]['label']} · hedef {duration:.0f} sn…")
        if use_ai:
            plans = ai_plan(clips_list, folder / ".reelcut_cache", duration, args.brief, args.model, nv)
        else:
            gui("plan", key="A", label="yerel analiz", i=0, n=nv, platform=fmt)
            plans = []
            for i in range(nv):
                plans.append(local_plan(clips_list, duration, i, {p["segments"][0]["clip_id"] for p in plans}))
        if args.out:
            outdir = Path(args.out).expanduser().resolve()
            if multi_platform:
                outdir = outdir / f"{fmt}_{style}"
        else:
            outdir = folder / f"ReelCut_{fmt}_{style}"
        summary = []
        for plan in plans:
            v = plan["_variant"]
            plan["_target"] = duration
            segs = sanitize(plan, clips)
            vdir = outdir if len(plans) == 1 else outdir / f"{v['key']}_{v['name']}"
            settings = {"name": f"{folder.name} {fmt} {style}" + (f" {v['key']}" if len(plans) > 1 else ""),
                        "format": fmt, "style": style, "k4": args.k4 and (fmt == "youtube" or not multi_platform),
                        "fps": fps_setting, "kalite": QUALITY, "codec": CODEC,
                        "fit": fit, "hw": args.hw, "marka": brand, "ses": "ortam" if AUDIO else "kapali", "dongu": LOOP,
                        "target_duration": duration, "brief": args.brief}
            if len(plans) > 1:
                log(f"\n━━ Versiyon {v['key']}: {v['label']} ━━")
            produce(segs, clips, plan, vdir, settings, mode)
            summary.append((v, segs, plan, vdir))
        if len(summary) > 1:
            write_comparison(summary, clips, outdir)
            log(f"\n✓ {len(summary)} versiyon hazır → {outdir}  (karşılaştırma: karsilastirma.md)")
        last_out = outdir
    if multi_platform:
        log(f"\n✓ {len(formats)} platform hazır: " + ", ".join(f"ReelCut_{f}_{style}" for f in formats))
    gui("bitti", dir=str(last_out))


if __name__ == "__main__":
    main()
