# -*- coding: utf-8 -*-
"""
================================================================================
  reddit_hunter.py — محرك هجين متقدم لصيد وخراطة خامات الفيديو الفيروسية
                      من Reddit وتجهيزها لسكربت مونتاج الترتيب (Top 5 Ranking)
================================================================================

  المصمّم: Senior Media & Video Pipeline Engineer
  البيئة المستهدفة: Windows 10/11 — C:\\Users\\Owner\\Desktop\\Ranking_Project
  الترخيص: مجاني 100% (مكتبات مفتوحة المصدر + FFmpeg)

  التثبيت (سطر واحد):
      pip install curl_cffi yt-dlp numpy

  المتطلب الخارجي الوحيد: FFmpeg + FFprobe (مجاني بالكامل)
      winget install --id Gyan.FFmpeg -e
      # أو: scoop install ffmpeg

  التشغيل:
      python reddit_hunter.py
      python reddit_hunter.py --batches 3 --timeframe week
      python reddit_hunter.py --categories Kids_Fails,Animals_Funny --proxy http://127.0.0.1:7890

  الفلسفة المعمارية (Hybrid Engine):
      1) طبقة زحف مرنة: curl_cffi مع تقليد بصمة TLS لمتصفح حقيقي (JA3/JA4)
         + تبديل تلقائي بين نقاط Reddit الرسمية/العامة + دعم OAuth الاختياري
         + عميل yt-dlp كخط دفاع أخير عند تغيّر مسارات الوسائط.
      2) طبقة فحص صارمة: ffprobe للمدة/الأبعاد/الصوت + volumedetect للصمت
         + بصمة بصرية إدراكية (pHash) متعددة الإطارات ضد قاعدة used_hashes.json.
      3) طبقة تحسين قبل المونتاج: قص 0.5ث من الطرفين + تطبيع EBU R128
         (loudnorm بتمريرتين) + توحيد yuv420p / H.264 / AAC / +faststart.
      4) طبقة توزيع ذكية: فلترة كلمات سلبية + دفعات من 5 مقاطع بالضبط
         تُغلق بعلامة [READY] ويُفتح ما بعدها تلقائياً.
      5) طبقة أمان: كل الملفات المؤقتة داخل _temp_downloads وتُنظَّف دائماً
         عبر finally حتى عند الأخطاء أو انقطاع المستخدم (Ctrl+C).

================================================================================
"""

from __future__ import annotations

import argparse
import atexit
import ctypes
import hashlib
import html
import json
import logging
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import numpy as np

# curl_cffi هي العميل الأساسي لتجاوز بصمة TLS؛ نتحمل غيابها ب annexe احتياطي.
try:
    from curl_cffi import requests as cffi_requests
except ImportError:  # pragma: no cover - مسار احتياطي نادر
    cffi_requests = None  # type: ignore[assignment]


# ==============================================================================
# 1) الإعدادات المركزية ومصفوفة المجتمعات الموضوعية
# ==============================================================================

DEFAULT_BASE_DIR = Path(r"C:\Users\Owner\Desktop\Ranking_Project")
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# كلمات سلبية عامة تُطبّق على كل التصنيفات لاستبعاد المحتوى غير الصالح للترتيب.
GLOBAL_NEGATIVE_KEYWORDS: tuple[str, ...] = (
    "nsfw", "porn", "hentai", "gore", "suicide", "murder", "rape", "nazi",
    "racist", "racism", "war", "politics", "political", "election", "trump",
    "biden", "putin", "funeral", "obituary", "giveaway", "sponsor",
    "promo code", "onlyfans", "crypto", "nft", "casino", "gambling",
    "betting", "advertisement", "shooting", "massacre", "terrorist",
)

# مصفوفة موضوعية: كل تصنيف يملك مجتمعاته وكلماته السلبية التي تمنع اختلاط التصنيفات.
THEMES: dict[str, dict[str, Any]] = {
    "Kids_Fails": {
        "subreddits": (
            "kidsarefuckingstupid", "KidsAreFuckingStupid", "funnykids",
            "toddlers", "Parenting", "kids",
        ),
        "negative_keywords": (
            "dog", "cat", "puppy", "kitten", "animal", "pet", "duck", "bird",
            "horse", "cow", "pig", "monkey", "goat", "sheep", "shark",
            "adult", "grown", "drunk", "bar", "beer", "wine", "court",
            "prison", "hospital", "surgery", "pregnant", "pregnancy", "birth",
            "wedding", "sad", "tribute", "gun", "police", "accident", "crash",
            "school shooting", "teacher", "homework", "exam",
        ),
    },
    "Animals_Funny": {
        "subreddits": (
            "AnimalsBeingDerps", "AnimalsBeingBros", "aww", "funnyAnimals",
            "dogvideos", "cats", "duck", "parrots", "AnimalsBeingGeniuses",
        ),
        "negative_keywords": (
            "kid", "child", "toddler", "school", "homework", "classroom",
            "teacher", "student", "graduation", "human baby", "wedding",
            "politician", "president", "court", "lawsuit", "police",
            "hunt", "hunting", "slaughter", "butcher", "roadkill", "dead",
            "died", "euthanized", "vet", "surgery", "sad", "crying", "abuse",
            "dog fight", "human", "man", "woman", "guy", "girl",
        ),
    },
    "Funny_Fails": {
        "subreddits": (
            "funny", "ContagiousLaughter", "therewasanattempt",
            "Whatcouldgowrong", "instantregret", "Fails", "idiotsofreddit",
            "Unexpected", "dankvideos",
        ),
        "negative_keywords": (
            "kid", "child", "toddler", "baby", "dog", "cat", "puppy",
            "kitten", "animal", "pet", "duck", "bird", "horse", "cow",
            "pig", "goat", "sheep", "monkey", "elephant", "lion", "tiger",
            "bear", "shark", "blood", "injury", "injured", "hospital",
            "ambulance", "crash", "accident", "death", "dead", "gun",
            "police", "arrest", "court", "prison",
        ),
    },
}


@dataclass
class Config:
    """كل معاملات التشغيل في مكان واحد لسهولة الضبط دون تعديل المنطق."""

    base_dir: Path = DEFAULT_BASE_DIR
    timeframe: str = "week"                 # week / month / day
    target_batches: int = 3                 # عدد الدفعات الجديدة المطلوبة في هذه الجولة
    posts_per_subreddit: int = 40           # أقوى المنشورات لكل مجتمع
    max_attempts: int = 400                 # سقف أمان يمنع الحلقات اللانهائية
    categories: list[str] = field(default_factory=lambda: list(THEMES))
    batch_size: int = 5
    min_duration: float = 4.0
    max_duration: float = 15.0
    trim_seconds: float = 0.5
    min_max_dimension: int = 720            # max(width, height) >= 720
    phash_frames: int = 8                   # عدد الإطارات المأخوذة من كل مقطع
    phash_threshold: int = 7                # مسافة هامينغ القصوى (من 64 بت)
    phash_match_ratio: float = 0.5          # نسبة الإطارات المطابقة لاعتبار المقطع مكرراً
    loudnorm_i: float = -16.0               # EBU R128: Integrated loudness (LUFS)
    loudnorm_tp: float = -1.5               # True Peak (dBTP)
    loudnorm_lra: float = 11.0              # Loudness Range (LU)
    request_timeout: int = 20
    min_delay: float = 0.35                 # تأخير عشوائي احتراماً لحدود المعدل
    max_delay: float = 0.90
    proxy: Optional[str] = None
    cookie_file: Optional[Path] = None       # ملف Cookie لجلسة متصفح موثّقة
    verbose: bool = False
    use_oauth: bool = True                   # استخدام OAuth عند توفّر تطبيق Reddit

    @property
    def temp_dir(self) -> Path:
        return self.base_dir / "_temp_downloads"

    @property
    def hash_db_path(self) -> Path:
        return self.base_dir / "used_hashes.json"

    @property
    def report_path(self) -> Path:
        return self.base_dir / "latest_report.json"


# ==============================================================================
# 2) تهيئة الطرفية، التسجيل الملون، وأدوات النظام
# ==============================================================================

SUCCESS_LEVEL = 25
logging.addLevelName(SUCCESS_LEVEL, "SUCCESS")


class HunterLogger(logging.Logger):
    def success(self, msg: str, *args: Any, **kwargs: Any) -> None:
        if self.isEnabledFor(SUCCESS_LEVEL):
            self._log(SUCCESS_LEVEL, msg, args, **kwargs)


logging.setLoggerClass(HunterLogger)
log = logging.getLogger("reddit_hunter")


class ColorFormatter(logging.Formatter):
    """منسّق terminal واضح مع ألوان ANSI يعمل على Windows و Linux."""

    COLORS = {
        logging.DEBUG: "\033[90m",
        logging.INFO: "\033[96m",
        SUCCESS_LEVEL: "\033[92m",
        logging.WARNING: "\033[93m",
        logging.ERROR: "\033[91m",
        logging.CRITICAL: "\033[1;91m",
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        ts = time.strftime("%H:%M:%S")
        color = self.COLORS.get(record.levelno, "")
        tag = f"{color}[{record.levelname:<7}]{self.RESET}"
        return f"\033[90m{ts}\033[0m {tag} {record.getMessage()}"


def setup_console(verbose: bool = False) -> None:
    """تفعيل UTF-8 وألوان ANSI في طرفية Windows ومنع نوافذsubprocess المزعجة."""
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleInputCP(65001)
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(ColorFormatter())
    log.handlers.clear()
    log.addHandler(handler)
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    log.propagate = False


def no_window_flags() -> int:
    """يمنع ظهور نافذة سوداء لكل أمر FFmpeg على Windows."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


# ==============================================================================
# 3) أدوات FFmpeg / FFprobe وبصمة pHash الإدراكية
# ==============================================================================

_DCT_MATRIX_CACHE: dict[int, np.ndarray] = {}


def _dct_matrix(size: int = 32) -> np.ndarray:
    """مصفوفة تحويل DCT-II لتحسين سرعة حساب pHash دون الاعتماد على OpenCV."""
    if size not in _DCT_MATRIX_CACHE:
        x = np.arange(size, dtype=np.float64)[:, None]
        u = np.arange(size, dtype=np.float64)[None, :]
        matrix = np.cos(np.pi * (2.0 * x + 1.0) * u / (2.0 * size))
        matrix[0, :] *= 1.0 / np.sqrt(2.0)
        _DCT_MATRIX_CACHE[size] = matrix * np.sqrt(2.0 / size)
    return _DCT_MATRIX_CACHE[size]


def phash_gray_frame(gray: np.ndarray) -> str:
    """
    حساب بصمة pHash (64 بت) لإطار رمادي 32x32:
    n نأخذ معاملات الترددات المنخفضة 8x8 من DCT ونقارنها بوسيطها (باستثناء المعامل الثابت DC)،
    مما يجعل البصمة محصّنة ضد إعادة الترميز، تغيير الحجم، والاختلاف الطفيف في الإضاءة.
    """
    if gray.shape != (32, 32):
        raise ValueError(f"حجم الإطار غير متوقع: {gray.shape}")
    matrix = _dct_matrix(32)
    dct = matrix @ gray.astype(np.float64) @ matrix.T
    low = dct[:8, :8]
    median = float(np.median(low[1:, :].ravel()))
    bits = (low > median).ravel()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return f"{value:016x}"


def phash_distance(hash_a: str, hash_b: str) -> int:
    """مسافة هامينغ بين بصمتين سداسيتين عشريتين (0..64)."""
    return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")


class MediaTools:
    """واجهة موحّدة لـ FFmpeg/FFprobe مع كل عمليات الفحص والتحسين."""

    def __init__(self, ffmpeg: Optional[str] = None, ffprobe: Optional[str] = None):
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg")
        self.ffprobe = ffprobe or shutil.which("ffprobe")
        if not self.ffmpeg or not self.ffprobe:
            raise RuntimeError(
                "لم يتم العثور على FFmpeg/FFprobe في PATH.\n"
                "ثبّته مجاناً ب أحد الأمرين:\n"
                "  winget install --id Gyan.FFmpeg -e\n"
                "  scoop install ffmpeg\n"
                "أو مرّر المسار عبر --ffmpeg-dir"
            )

    def run(self, cmd: list[str], timeout: int = 180, capture: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.PIPE if capture else subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=no_window_flags(),
            check=False,
        )

    def probe(self, path: Path) -> Optional[dict[str, Any]]:
        """جلب ميتاداتا الوسائط كـ JSON (المدة، مسارات الفيديو والصوت، الأبعاد)."""
        result = self.run([
            self.ffprobe, "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(path),
        ], timeout=40)
        if result.returncode != 0:
            return None
        try:
            return json.loads(result.stdout)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def duration(probe_data: dict[str, Any]) -> float:
        try:
            return float(probe_data.get("format", {}).get("duration") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def dimensions(probe_data: dict[str, Any]) -> tuple[int, int]:
        """إرجاع (width, height) بعد مراعاة زاوية الدوران المخزّنة في الميتاداتا."""
        for stream in probe_data.get("streams", []):
            if stream.get("codec_type") != "video":
                continue
            w = int(stream.get("width") or 0)
            h = int(stream.get("height") or 0)
            rotation = 0
            tag = (stream.get("tags") or {}).get("rotate")
            if tag is not None:
                try:
                    rotation = int(float(tag))
                except (TypeError, ValueError):
                    rotation = 0
            for side_data in stream.get("side_data_list") or []:
                if "rotation" in side_data:
                    try:
                        rotation = int(float(side_data["rotation"]))
                    except (TypeError, ValueError):
                        pass
            if abs(rotation) % 180 == 90:
                w, h = h, w
            return w, h
        return 0, 0

    @staticmethod
    def has_audio(probe_data: dict[str, Any]) -> bool:
        return any(s.get("codec_type") == "audio" for s in probe_data.get("streams", []))

    @staticmethod
    def has_video(probe_data: dict[str, Any]) -> bool:
        return any(s.get("codec_type") == "video" for s in probe_data.get("streams", []))

    def is_silent(self, path: Path) -> bool:
        """
        فحص إضافي يكشف المسارات الصوتية الموجودة لكنها صامتة تماماً
        (مثل مسارات صفرية أنتجتها بعض عمليات الرفع).
        """
        result = self.run([
            self.ffmpeg, "-hide_banner", "-i", str(path),
            "-af", "volumedetect", "-vn", "-f", "null", "-",
        ], timeout=90)
        match = re.search(r"max_volume:\s*([-\d.]+)\s*dB", result.stderr)
        if not match:
            return False  # mejor عدم الرفض بسبب تعذّر التحليل؛ فحص المسار يكفي
        try:
            return float(match.group(1)) <= -55.0
        except ValueError:
            return False

    def frame_hashes(self, path: Path, count: int = 8) -> list[str]:
        """
        استخراج إطارات رمادية 32x32 عبر FFmpeg وحساب pHash لكل إطار موزّع
        بالتساوي على طول المقطع (بصمة متعددة الإطارات = مناعة ضد إعادة الرفع).

        نستخدم PipeReader مباشرة لقراءة stdout في دفعات دون تحميل الفيديو
        كاملاً في الذاكرة، مما يحافظ على الاستقرار في التشغيل الطويل.
        """
        frame_size = 32 * 32
        hashes: list[str] = []
        try:
            process = subprocess.Popen(
                [self.ffmpeg, "-v", "error", "-i", str(path), "-an",
                 "-vf", "scale=32:32,format=gray", "-f", "rawvideo", "pipe:1"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=no_window_flags(),
            )
        except OSError:
            return []
        try:
            total_frames = 0
            if process.stdout is not None:
                while True:
                    chunk = process.stdout.read(frame_size * 32)  # 256 إطار في كل قراءة
                    if not chunk:
                        break
                    buffered = chunk
                    frames_in_chunk = len(buffered) // frame_size
                    total_frames += frames_in_chunk
                    for idx in range(frames_in_chunk):
                        image = buffered[idx * frame_size:(idx + 1) * frame_size]
                        frame = np.frombuffer(image, dtype=np.uint8).reshape((32, 32))
                        hashes.append(phash_gray_frame(frame))
            process.wait(timeout=120)
        except Exception:
            return []
        finally:
            try:
                process.kill()
            except Exception:
                pass
        total_frames = len(hashes)
        if total_frames < 2:
            return []
        sample_count = min(count, total_frames)
        indices = [round(i * (total_frames - 1) / max(1, sample_count - 1)) for i in range(sample_count)]
        return [hashes[i] for i in indices]

    def _loudnorm_measure(self, path: Path, config: Config) -> Optional[dict[str, str]]:
        """التمريرة الأولى لـ loudnorm: قياس مستويات الصوت الفعلية للمقطع."""
        af = (
            f"loudnorm=I={config.loudnorm_i}:TP={config.loudnorm_tp}:"
            f"LRA={config.loudnorm_lra}:print_format=json"
        )
        result = self.run([
            self.ffmpeg, "-hide_banner", "-nostats", "-i", str(path),
            "-af", af, "-f", "null", "-",
        ], timeout=120)
        # نبحث عن آخر كائن JSON صالح في مخرجات FFmpeg
        for match in reversed(list(re.finditer(r"\{[^{}]*\"input_i\"[^{}]*\}", result.stderr, re.S))):
            try:
                return json.loads(match.group(0))
            except ValueError:
                continue
        return None

    def optimize_clip(self, src: Path, dst: Path, config: Config) -> tuple[bool, str]:
        """
        تجهيز المقطع قبل المونتاج:
          - قص أول وآخر 0.5 ثانية لرفع وتيرة المشاهدة (Pacing)
          - تطبيع الصوت EBU R128 بتمريرتين (linear=true) مع تراجع آمن لتمريرة واحدة
          - توحيد الأبعاد الزوجية، yuv420p، H.264، AAC، و +faststart
        """
        data = self.probe(src)
        duration = self.duration(data) if data else 0.0
        trim = config.trim_seconds
        trim_len = duration - (2.0 * trim) if duration > (2.0 * trim + 1.0) else duration
        start_args = ["-ss", f"{trim:.3f}"] if trim_len < duration else []

        measured = self._loudnorm_measure(src, config)
        if measured and all(k in measured for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")):
            af = (
                f"loudnorm=I={config.loudnorm_i}:TP={config.loudnorm_tp}:"
                f"LRA={config.loudnorm_lra}:"
                f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
                f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
                f"offset={measured['target_offset']}:linear=true:print_format=summary"
            )
        else:
            # تمريرة واحدة ديناميكية في حال تعذّر قراءة قياسات التمريرة الأولى
            af = f"loudnorm=I={config.loudnorm_i}:TP={config.loudnorm_tp}:LRA={config.loudnorm_lra}"

        vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2:flags=lanczos,format=yuv420p"
        cmd = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            *start_args, "-i", str(src), "-t", f"{trim_len:.3f}",
            "-map", "0:v:0", "-map", "0:a:0", "-sn", "-dn",
            "-vf", vf, "-af", af,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(dst),
        ]
        result = self.run(cmd, timeout=240)
        if result.returncode != 0 or not dst.exists() or dst.stat().st_size < 1024:
            return False, (result.stderr or "خطأ غير معروف من FFmpeg")[-300:]
        return True, ""

    def mux_av(self, video: Path, audio: Path, dst: Path) -> bool:
        """دمج مسار الفيديو المنفصل مع مسار الصوت الأصلي ب-copy سريع دون فقد جودة."""
        result = self.run([
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video), "-i", str(audio),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c", "copy", "-shortest", "-movflags", "+faststart", str(dst),
        ], timeout=120)
        return result.returncode == 0 and dst.exists() and dst.stat().st_size > 1024


# ==============================================================================
# 4) قاعدة بيانات البصمات المحلية (used_hashes.json)
# ==============================================================================

class HashDatabase:
    """
    سجل محلي دائم يمنع تكرار أي مقطع حتى لو أُعيد رفعه بحساب أو عنوان آخر.
    يخزّن معرّف المنشور، معرّف وسائط v.redd.it، وسلسلة بصمات pHash للإطارات.
    """

    def __init__(self, path: Path):
        self.path = path
        self.entries: list[dict[str, Any]] = []
        self._post_ids: set[str] = set()
        self._media_ids: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = list(data.get("entries", []))
            for entry in self.entries:
                if entry.get("post_id"):
                    self._post_ids.add(str(entry["post_id"]))
                if entry.get("media_id"):
                    self._media_ids.add(str(entry["media_id"]))
        except (ValueError, OSError):
            # لا نُفقد السجل أبداً؛ نحتفظ بنسخة تالفة للفحص ونبدأ من جديد
            backup = self.path.with_suffix(".json.corrupt")
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                pass
            log.warning("ملف used_hashes.json تالف؛ تمت إعادة تهيئته وحفظ نسخة احتياطية.")
            self.entries = []

    def known_id(self, post_id: str, media_id: str) -> bool:
        return (bool(post_id) and post_id in self._post_ids) or (
            bool(media_id) and media_id in self._media_ids
        )

    def find_visual_duplicate(self, hashes: list[str], config: Config) -> Optional[str]:
        """مقارنة بصمة الإطارات مع كل المدخلات السابقة باستخدام مسافة هامينغ."""
        if not hashes:
            return None
        needed = max(3, int(np.ceil(len(hashes) * config.phash_match_ratio)))
        for entry in self.entries:
            stored = entry.get("phash") or []
            if not stored:
                continue
            matched = 0
            for candidate_hash in hashes:
                best = min(phash_distance(candidate_hash, old) for old in stored)
                if best <= config.phash_threshold:
                    matched += 1
                    if matched >= needed:
                        return str(entry.get("post_id") or entry.get("media_id") or "مجهول")
        return None

    def add(self, entry: dict[str, Any]) -> None:
        """إضافة آمنة ذرّية (كتابة مؤقتة ثم استبدال) لمنع تلف الملف عند الانقطاع."""
        self.entries.append(entry)
        if entry.get("post_id"):
            self._post_ids.add(str(entry["post_id"]))
        if entry.get("media_id"):
            self._media_ids.add(str(entry["media_id"]))
        payload = {"version": 1, "updated_at": datetime.now(timezone.utc).isoformat(), "entries": self.entries}
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.error("تعذّر حفظ used_hashes.json: %s", exc)


# ==============================================================================
# 5) محرك الزحف المرن (Anti-Bot / TLS Impersonation / Fallback Chain)
# ==============================================================================

@dataclass
class PostInfo:
    """ميتاداتا منشور فيديو مُستخرجة من Reddit."""

    post_id: str
    title: str
    subreddit: str
    author: str
    score: int
    permalink: str
    media_id: str = ""
    fallback_url: str = ""
    dash_url: str = ""
    audio_url: str = ""
    has_audio: bool = True
    duration_hint: float = 0.0

    @property
    def reddit_url(self) -> str:
        return f"https://www.reddit.com/comments/{self.post_id}/"


class RedditHarvester:
    """
    طبقة جلب محصّنة ضد الحظر (اعتباراً من 2026):
      - **الإذن إلزامي**: Reddit أغلقت نهايات `.json` غير الموثّقة (403) في مايو 2026.
        لذلك نستخدم مسارين موثّقين ONLY:
          1) OAuth رسمي عبر تطبيق Reddit (REDDIT_CLIENT_ID/SECRET) — أقصى استقرار.
          2) جلسة متصفح موثّقة عبر ملف Cookie (token_v2) — المسار الوحيد المتاح
             دون تطبيق Reddit جديد (Reddit أغلقت تقديم الطلبات الجديدة في أكتوبر 2026).
      - تقليد بصمة TLS لمتصفح حقيقي عبر curl_cffi (يدعم مسار Cookies بدقة).
      - **فحص ذاتي** عند التشغيل يكشف الحظر ويُبلّغ بوضوح بدل الفشل الصامت.
      - yt-dlp كخط دفاع أخير لاكتشاف المنشورات ومسارات الوسائط عند تغيّر Reddit.
    """

    IMPERSONATE_TARGETS = ("chrome", "chrome124", "safari", "edge101")

    def __init__(self, config: Config):
        self.cfg = config
        self.session = None
        self.impersonate_index = 0
        self.oauth_token: Optional[str] = None
        self.cookie_jar: dict[str, str] = {}
        self._oauth_checked = False
        self._yt_dlp_available: Optional[bool] = None
        self.auth_mode: str = "none"  # "oauth" | "cookie" | "none"
        if cffi_requests is not None:
            try:
                target = self.IMPERSONATE_TARGETS[0]
                self.session = cffi_requests.Session(
                    impersonate=target,
                    headers=self._browser_headers(),
                    timeout=config.request_timeout,
                    proxies=config.proxy,
                )
            except Exception as exc:
                log.warning("تعذّر تهيئة جلسة curl_cffi (%s)؛ سيتم استخدام المسار الاحتياطي.", exc)
        self._load_cookies()

    def _browser_headers(self) -> dict[str, str]:
        return {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://www.reddit.com/",
            "Origin": "https://www.reddit.com",
            "Connection": "keep-alive",
        }

    def _rotate_fingerprint(self) -> None:
        """تغيير بصمة TLS عند تعرّض إحدى النقاط للحظر."""
        self.impersonate_index = (self.impersonate_index + 1) % len(self.IMPERSONATE_TARGETS)
        if cffi_requests is not None:
            try:
                self.session = cffi_requests.Session(
                    impersonate=self.IMPERSONATE_TARGETS[self.impersonate_index],
                    headers=self._browser_headers(),
                    timeout=self.cfg.request_timeout,
                    proxies=self.cfg.proxy,
                )
            except Exception:
                self.session = None

    def _load_cookies(self) -> None:
        """
        قراءة ملف Cookie لجلسة متصفح موثّقة. يدعم تنسيق Netscape (cookies.txt)
        وتنسيق JSON (مستخرج من إضافة EditThisCookie أو Get cookies.txt LOCALLY).
        وجود `token_v2` هو الشرط الأساسي لنجاح الطلبات غير الرسمية الموثّقة.
        """
        source = self.cfg.cookie_file
        if not source:
            return
        source = Path(source)
        if not source.exists():
            log.warning("ملف Cookie غير موجود: %s", source)
            return
        try:
            raw = source.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.warning("تعذّر قراءة ملف Cookie: %s", exc)
            return
        try:
            stripped = raw.lstrip()
            if stripped.startswith("{") or stripped.startswith("["):
                data = json.loads(raw)
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict) and item.get("name"):
                            self.cookie_jar[str(item["name"])] = str(item.get("value", ""))
                elif isinstance(data, dict):
                    self.cookie_jar = {str(k): str(v) for k, v in data.items()}
            else:
                # Netscape format
                for line in raw.splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split("\t")
                    if len(parts) >= 7:
                        self.cookie_jar[parts[5]] = parts[6]
        except (ValueError, IndexError) as exc:
            log.warning("ملف Cookie تالف أو غير مدعوم: %s", exc)
            return
        if self.cookie_jar:
            log.info("تم تحميل %d Cookie من %s", len(self.cookie_jar), source.name)

    def _cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookie_jar.items())

    def _http_get(self, url: str, headers: Optional[dict[str, str]] = None,
                  stream: bool = False, timeout: Optional[int] = None,
                  allow_fingerprint_rotation: bool = True) -> Optional[Any]:
        """
        طلب HTTP موحّد: curl_cffi أولاً (بصمة متصفح)، ثم urllib كمستوى احتياطي.
        يُرجع كائن الاستجابة أو None عند الفشل.
        """
        merged_headers = {**self._browser_headers(), **(headers or {})}
        if self.cookie_jar:
            merged_headers["Cookie"] = self._cookie_header()
        timeout = timeout or self.cfg.request_timeout
        for attempt in range(2 if allow_fingerprint_rotation else 1):
            if self.session is not None:
                try:
                    response = self.session.get(
                        url, headers=merged_headers, timeout=timeout,
                        stream=stream, allow_redirects=True,
                    )
                    if getattr(response, "status_code", 0) == 200:
                        return response
                    if allow_fingerprint_rotation and getattr(response, "status_code", 0) in (403, 429, 503):
                        self._rotate_fingerprint()
                except Exception:
                    if allow_fingerprint_rotation:
                        self._rotate_fingerprint()
            else:
                break
        # المسار الاحتياطي بمكتبة Python القياسية
        try:
            request = Request(url, headers=merged_headers)
            if self.cfg.proxy:
                opener = self._build_proxy_opener()
                return opener.open(request, timeout=timeout)
            return urlopen(request, timeout=timeout)
        except Exception:
            return None

    def _build_proxy_opener(self):
        from urllib.request import ProxyHandler, build_opener
        return build_opener(ProxyHandler({"http": self.cfg.proxy, "https": self.cfg.proxy}))

    def _http_text(self, url: str, headers: Optional[dict[str, str]] = None) -> Optional[str]:
        response = self._http_get(url, headers=headers)
        if response is None:
            return None
        try:
            return response.text
        except Exception:
            return None

    def _http_json(self, url: str, headers: Optional[dict[str, str]] = None) -> Optional[Any]:
        response = self._http_get(url, headers=headers)
        if response is None:
            return None
        try:
            return response.json()
        except Exception:
            return None

    def resolve_auth(self) -> None:
        """
        تفعيل الإذن الموثّق — **إلزامي** منذ مايو 2026. مساران فقط متاحان:
          1) تطبيق Reddit رسمي (OAuth client credentials) إذا وُجد REDDIT_CLIENT_ID/SECRET.
          2) جلسة متصفح موثّقة عبر ملف Cookie (يحتوي token_v2) — المسار الوحيد
             دون تطبيق جديد، لأن Reddit أغلقت تقديم طلبات التطبيقات الجديدة (أكتوبر 2026).
        إذا لم ينجح أي مسار، يُضبط auth_mode="none" ويكشفه self_test بوضوح.
        """
        if self._oauth_checked:
            return
        self._oauth_checked = True
        self.auth_mode = "none"

        # المسار 1: OAuth رسمي عبر تطبيق Reddit
        if self.cfg.use_oauth:
            client_id = os.environ.get("REDDIT_CLIENT_ID", "").strip()
            client_secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
            if client_id and client_secret:
                try:
                    import base64
                    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
                    headers = {
                        "Authorization": f"Basic {basic}",
                        "User-Agent": DEFAULT_USER_AGENT,
                        "Content-Type": "application/x-www-form-urlencoded",
                    }
                    body = b"grant_type=client_credentials"
                    if cffi_requests is not None and self.session is not None:
                        resp = self.session.post(
                            "https://www.reddit.com/api/v1/access_token",
                            data=body, headers=headers, timeout=self.cfg.request_timeout,
                        )
                        payload = resp.json()
                    else:
                        req = Request("https://www.reddit.com/api/v1/access_token",
                                      data=body, headers=headers)
                        with urlopen(req, timeout=self.cfg.request_timeout) as resp:
                            payload = json.loads(resp.read().decode("utf-8"))
                    self.oauth_token = (payload or {}).get("access_token")
                    if self.oauth_token:
                        self.auth_mode = "oauth"
                        log.info("تم تفعيل OAuth الرسمي لـ Reddit (أقصى استقرار).")
                        return
                    log.warning("OAuth مُفعّل لكن لم يصدر رمزاً (تحقق من الـ client_id/secret).")
                except Exception as exc:
                    log.warning("تعذّر الحصول على رمز OAuth (%s).", exc)

        # المسار 2: جلسة متصفح موثّقة عبر Cookies
        if self.cookie_jar.get("token_v2"):
            self.auth_mode = "cookie"
            log.info("تم تفعيل جلسة المتصفح الموثّقة عبر ملف Cookie (token_v2).")
            return
        if self.cookie_jar:
            log.warning("ملف Cookie لا يحتوي على token_v2 — الجلسة ستكون غير موثّقة.")

    def _auth_headers(self) -> dict[str, str]:
        """السطر التنسيقي للطلبات الموجهة إلى oauth.reddit.com."""
        if self.oauth_token:
            return {"Authorization": f"Bearer {self.oauth_token}"}
        if self.cookie_jar.get("token_v2"):
            # token_v2 من جلسة المتصفح يعمل كـ Bearer token على oauth.reddit.com
            return {"Authorization": f"Bearer {self.cookie_jar['token_v2']}"}
        return {}

    def self_test(self) -> bool:
        """
        فحص ذاتي عند التشغيل: يتأكد من أن الإذن الموثّق فاعل ويكشف الحظر بوضوح
        بدل الفشل الصامت. يُرجع True إذا نجح الاتصال وReddit تُرجع بيانات.
        """
        self.resolve_auth()
        if self.auth_mode == "none":
            print()
            log.error("=" * 78)
            log.error("لم يتم تفعيل أي مسار إذن موثّق لـ Reddit.")
            log.error("Reddit أغلقت نهايات .json غير الموثّقة (403) اعتباراً من مايو 2026،")
            log.error("لذا أصبح الإذن إلزامياً. اختر أحد المسارين:")
            log.error("")
            log.error("  الخيار 1 — تطبيق Reddit (OAuth) — الأفضل والأقوى:")
            log.error("    1. افتح https://www.reddit.com/prefs/apps")
            log.error("    2. أنشئ تطبيقاً جديداً (type: script، redirect غير مطلوب)")
            log.error("    3. ضع الـ client id و secret في متغيرات البيئة:")
            log.error("       setx REDDIT_CLIENT_ID \"your-id\"")
            log.error("       setx REDDIT_CLIENT_SECRET \"your-secret\"")
            log.error("")
            log.error("  الخيار 2 — جلسة متصفح (بدون تطبيق):")
            log.error("    1. سجّل الدخول إلى reddit.com في المتصفح")
            log.error("    2. استخرج ملف Cookies (يحتوي token_v2) بواسطة إضافة")
            log.error("       'Get cookies.txt LOCALLY' ثم احفظه")
            log.error("    3. شغِل:  python reddit_hunter.py --cookie-file C:\\path\\cookies.txt")
            log.error("")
            log.error("  الخيار 3 — بروكسي جهاز منزلي إن كان اتصالك من شبكة مركزية.")
            log.error("=" * 78)
            return False

        probe_url = f"https://oauth.reddit.com/api/v1/me"
        response = self._http_get(probe_url, self._auth_headers())
        if response is None:
            log.error("الاتصال بـ Reddit فشل تماماً (تحقق من الإنترنت/البروكسي/DNS).")
            return False
        status = getattr(response, "status_code", 0)
        if status == 200:
            log.info("فحص الإذن الذاتي: ✓ Reddit موثّق ومتصل (الوضع: %s).", self.auth_mode)
            return True
        if status == 401:
            log.error("الإذن غير صالح (401): تحقق من أن الـ token أو ملف Cookie لم ينتهي/غير صحيح.")
        else:
            log.error("فحص الإذن رُفض بـ HTTP %s. Reddit تحظر الطلبات غير الموثّقة الآن.", status)
            try:
                body = (getattr(response, "text", "") or "")[:200]
                log.error("رد Reddit: %s", body)
            except Exception:
                pass
        log.error("راجع المسارين في رسالة 'لم يتم تفعيل أي مسار إذن' أعلاه.")
        return False

    def fetch_listing(self, subreddit: str) -> list[dict[str, Any]]:
        """
        جلب أقوى المنشورات تفاعلاً من مجتمع واحد.
        المسار الأساسي هو oauth.reddit.com الموثّق؛ إذا رُفض (403) يُبلّغ بوضوح
        وينتقل إلى yt-dlp كخط دفاع أخير.
        """
        self.resolve_auth()
        tf = self.cfg.timeframe
        limit = self.cfg.posts_per_subreddit

        # المسار الأساسي: واجهة OAuth الموثّقة (تعمل مع token OAuth أو token_v2 Cookie)
        primary = (
            f"https://oauth.reddit.com/r/{subreddit}/top?t={tf}&limit={limit}&raw_json=1",
            self._auth_headers(),
        )
        payload = self._http_json(primary[0], primary[1])
        children = self._children_from_payload(payload)
        if children:
            return children
        if self.auth_mode != "none":
            log.debug("r/%s: oauth.reddit.com لم يُرجع بيانات (ربما مجتمع خاص/محظور).", subreddit)

        # محاولة أخيرة عبر yt-dlp (يستخدم مسارات اكتشاف مختلفة)
        return self._fetch_listing_via_ytdlp(subreddit)

    @staticmethod
    def _children_from_payload(payload: Any) -> list[dict[str, Any]]:
        if not isinstance(payload, dict):
            return []
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("children"), list):
            return [c.get("data", {}) for c in data["children"] if isinstance(c, dict)]
        return []

    def _ytdlp_available(self) -> bool:
        if self._yt_dlp_available is None:
            try:
                import yt_dlp  # noqa: F401
                self._yt_dlp_available = True
            except ImportError:
                self._yt_dlp_available = False
        return self._yt_dlp_available

    def _fetch_listing_via_ytdlp(self, subreddit: str) -> list[dict[str, Any]]:
        """خط دفاع أخير: yt-dlp يستخرج قائمة المنشورات ثم نجلب تفاصيل كل منشور."""
        if not self._ytdlp_available():
            return []
        import yt_dlp
        url = f"https://www.reddit.com/r/{subreddit}/top/?t={self.cfg.timeframe}"
        opts = {
            "extract_flat": True, "quiet": True, "no_warnings": True,
            "playlistend": self.cfg.posts_per_subreddit, "skip_download": True,
            "socket_timeout": self.cfg.request_timeout,
            "http_headers": {"User-Agent": DEFAULT_USER_AGENT},
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            entries = (info or {}).get("entries") or []
            post_ids: list[str] = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                pid = str(entry.get("id") or "")
                if re.fullmatch(r"[a-z0-9]+", pid):
                    post_ids.append(pid)
            log.debug("yt-dlp وجد %d منشوراً في r/%s", len(post_ids), subreddit)
            result: list[dict[str, Any]] = []
            for pid in post_ids[: self.cfg.posts_per_subreddit]:
                post_data = self._http_json(f"https://www.reddit.com/comments/{pid}.json?raw_json=1", self._auth_headers())
                children = self._children_from_payload(post_data)
                if children:
                    result.append(children[0])
                time.sleep(random.uniform(0.2, 0.5))
            return result
        except Exception as exc:
            log.debug("فشل yt-dlp في جلب قائمة r/%s: %s", subreddit, exc)
            return []

    @staticmethod
    def _extract_media_dict(data: dict[str, Any]) -> tuple[dict[str, Any], str]:
        """استخراج قاموس reddit_video ومعرّف الوسائط مع دعم المنشورات المُعاد نشرها (Crosspost)."""
        candidates = [
            data.get("secure_media"),
            data.get("media"),
            (data.get("preview") or {}).get("reddit_video_preview"),
        ]
        for parent in data.get("crosspost_parent_list") or []:
            if isinstance(parent, dict):
                candidates.extend([parent.get("secure_media"), parent.get("media")])
        for media in candidates:
            if isinstance(media, dict) and isinstance(media.get("reddit_video"), dict):
                rv = media["reddit_video"]
                fallback = str(rv.get("fallback_url") or "")
                media_id = RedditHarvester._media_id_from_url(fallback)
                if media_id:
                    return rv, media_id
        return {}, ""

    @staticmethod
    def _media_id_from_url(url: str) -> str:
        match = re.search(r"v\.redd\.it/([a-z0-9]+)/", url or "", re.I)
        return match.group(1) if match else ""

    def extract_post_info(self, data: dict[str, Any]) -> Optional[PostInfo]:
        """تحويل بيانات منشور Reddit إلى PostInfo، مع تجاهل المنشورات غير الفيديوية."""
        if not isinstance(data, dict):
            return None
        rv, media_id = self._extract_media_dict(data)
        fallback = str(rv.get("fallback_url") or "")
        dash_url = str(rv.get("dash_url") or "")
        if not media_id:
            media_id = self._media_id_from_url(dash_url)
        if not (rv or media_id):
            return None  # منشور نصي أو صورة فقط
        title = html.unescape(str(data.get("title") or "")).strip()
        title = re.sub(r"\s+", " ", title)
        permalink = str(data.get("permalink") or "")
        if permalink and not permalink.startswith("http"):
            permalink = "https://www.reddit.com" + permalink
        try:
            score = int(data.get("score") or 0)
        except (TypeError, ValueError):
            score = 0
        try:
            duration_hint = float(rv.get("duration") or 0.0)
        except (TypeError, ValueError):
            duration_hint = 0.0
        audio_obj = rv.get("audio")
        audio_url = str(audio_obj.get("url") or "") if isinstance(audio_obj, dict) else ""
        if not audio_url and isinstance(data.get("media_metadata"), dict):
            for item in data["media_metadata"].values():
                if isinstance(item, dict) and item.get("e") == "audio":
                    source = item.get("s") or {}
                    if source.get("u"):
                        audio_url = html.unescape(str(source["u"]))
                        break
        return PostInfo(
            post_id=str(data.get("id") or ""),
            title=title,
            subreddit=str(data.get("subreddit") or ""),
            author=str(data.get("author") or ""),
            score=score,
            permalink=permalink,
            media_id=media_id,
            fallback_url=fallback,
            dash_url=dash_url,
            audio_url=audio_url,
            has_audio=bool(rv.get("has_audio", True)),
            duration_hint=duration_hint,
        )

    # --------------------------------------------------------------------------
    # تنزيل الوسائط: DASH MPD + أعلى جودة + الصوت الأصلي + yt-dlp كبديل
    # --------------------------------------------------------------------------

    @staticmethod
    def parse_dash_manifest(xml_text: str, base_url: str) -> tuple[list[str], list[str]]:
        """
        قراءة DASHPlaylist.mpd لاستخراج روابط أعلى دقة فيديو وأعلى جودة صوت
        بأسمائها الفعلية (تختلف بين DASH_AUDIO_128 و DASH_audio حسب عمر المنشور).
        """
        videos: list[tuple[int, str]] = []
        audios: list[tuple[int, str]] = []
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return [], []
        for rep in root.iter():
            if not rep.tag.endswith("Representation"):
                continue
            base_elem = None
            for child in rep:
                if child.tag.endswith("BaseURL") and child.text:
                    base_elem = child.text.strip()
                    break
            if not base_elem:
                continue
            url = urljoin(base_url, base_elem)
            mime = str(rep.attrib.get("mimeType") or "")
            bandwidth = int(rep.attrib.get("bandwidth") or 0)
            height = int(rep.attrib.get("height") or 0)
            if "audio" in mime or "_AUDIO_" in url.upper() or "_audio" in url:
                audios.append((bandwidth, url))
            elif "video" in mime or "DASH_" in url.upper():
                videos.append((height or bandwidth, url))
        videos.sort(key=lambda item: item[0], reverse=True)
        audios.sort(key=lambda item: item[0], reverse=True)
        return [u for _, u in videos], [u for _, u in audios]

    @staticmethod
    def _is_valid_mp4_bytes(head: bytes) -> bool:
        """التحقق من توقيع MP4 (ftyp) لرفض صفحات HTML/XML التي تُرجعها أحياناً HTTP 200."""
        return len(head) >= 12 and head[4:8] == b"ftyp"

    def _download_mp4(self, url: str, dest: Path) -> bool:
        """تنزيل متدفّق مع فحص توقيع الملف قبل حفظه؛ يمنع تخزين صفحات الخطأ كفيديو."""
        response = self._http_get(url, stream=True, allow_fingerprint_rotation=False)
        if response is None:
            return False
        try:
            status = getattr(response, "status_code", 200)
            if status != 200:
                return False
            content_type = ""
            try:
                content_type = str(response.headers.get("Content-Type") or "").lower()
            except Exception:
                pass
            if "text/html" in content_type or "application/xml" in content_type:
                return False
            iterator = getattr(response, "iter_content", None)
            if iterator is None:
                # كائن urllib.response: قراءة دفعات وكتابة تدريجية
                head = response.read(32)
                if not self._is_valid_mp4_bytes(head):
                    return False
                with dest.open("wb") as fh:
                    fh.write(head)
                    while True:
                        chunk = response.read(65536)
                        if not chunk:
                            break
                        fh.write(chunk)
            else:
                # curl_cffi: كتابة تدريجية آمنة للذاكرة مع تحقق التوقيع على أول 32 بتة
                pending = b""
                header_ok = False
                file_open = None
                try:
                    for chunk in iterator(chunk_size=65536):
                        if not chunk:
                            continue
                        if not header_ok:
                            pending += chunk
                            if len(pending) < 32:
                                continue
                            if not self._is_valid_mp4_bytes(pending[:32]):
                                return False
                            header_ok = True
                            data, pending = pending, b""
                        else:
                            data = chunk
                        if file_open is None:
                            file_open = dest.open("wb")
                        file_open.write(data)
                    if pending:
                        if file_open is None:
                            file_open = dest.open("wb")
                        file_open.write(pending)
                finally:
                    if file_open is not None:
                        file_open.close()
            return dest.exists() and dest.stat().st_size > 1024
        except Exception:
            return False
        finally:
            try:
                response.close()
            except Exception:
                pass
            # إعادة التحقق من التوقيع وحجم الملف، مع قراءة 32 بتة فقط (لا نحمّل الفيديو كاملاً)
            if dest.exists():
                try:
                    valid = dest.stat().st_size > 1024 and self._is_valid_mp4_bytes(dest.open("rb").read(32))
                except OSError:
                    valid = False
                if not valid:
                    dest.unlink(missing_ok=True)

    def _video_candidates(self, post: PostInfo) -> list[str]:
        """ترتيب روابط الفيديو من الأعلى دقة إلى الأدنى اعتماداً على MPD و fallback_url."""
        urls: list[str] = []
        if post.dash_url:
            xml_text = self._http_text(post.dash_url)
            if xml_text:
                vids, auds = self.parse_dash_manifest(xml_text, post.dash_url)
                urls.extend(vids)
                if auds and not post.audio_url:
                    post.audio_url = auds[0]
        if post.fallback_url:
            urls.append(post.fallback_url)
            base = re.sub(r"DASH_\d+(?:_\d+)?\.mp4.*$", "", post.fallback_url)
            if base and "v.redd.it" in base:
                for res in (1080, 720, 600, 480, 360, 240):
                    urls.append(f"{base}DASH_{res}.mp4")
        # إزالة التكرار مع الحفاظ على الترتيب
        seen: set[str] = set()
        return [u for u in urls if u and not (u in seen or seen.add(u))]

    def _audio_candidates(self, post: PostInfo) -> list[str]:
        urls: list[str] = []
        if post.audio_url:
            urls.append(post.audio_url)
        base = ""
        for candidate in (post.fallback_url, post.dash_url):
            match = re.search(r"(https://v\.redd\.it/[a-z0-9]+/)", candidate or "", re.I)
            if match:
                base = match.group(1)
                break
        if base:
            urls.extend([
                f"{base}DASH_AUDIO_128.mp4",
                f"{base}DASH_AUDIO_64.mp4",
                f"{base}DASH_audio.mp4",
                f"{base}audio.mp4",
            ])
        if post.dash_url and not urls:
            xml_text = self._http_text(post.dash_url)
            if xml_text:
                _, auds = self.parse_dash_manifest(xml_text, post.dash_url)
                urls.extend(auds)
        seen: set[str] = set()
        return [u for u in urls if u and not (u in seen or seen.add(u))]

    def _download_via_ytdlp(self, post: PostInfo, temp_dir: Path) -> Optional[Path]:
        """الملاذ الأخير: yt-dlp يتولى اكتشاف المسارات ودمج الصوت تلقائياً."""
        if not self._ytdlp_available():
            return None
        import yt_dlp
        outtmpl = str(temp_dir / f"{post.post_id}_ytdlp.%(ext)s")
        opts = {
            "format": "bestvideo[ext=mp4]+bestaudio[ext=mp4]/best[ext=mp4]/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "overwrites": True,
            "noplaylist": True,
            "socket_timeout": self.cfg.request_timeout,
            "http_headers": {"User-Agent": DEFAULT_USER_AGENT},
        }
        if self.cfg.proxy:
            opts["proxy"] = self.cfg.proxy
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(post.reddit_url, download=True)
                if info is None:
                    return None
                path = Path(ydl.prepare_filename(info))
            if path.exists() and path.suffix.lower() == ".mp4":
                return path
            # تحويل الحاوية إلى MP4 عند الحاجة
            target = temp_dir / f"{post.post_id}_ytdlp.mp4"
            result = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                 "-c", "copy", "-movflags", "+faststart", str(target)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
                creationflags=no_window_flags(), check=False,
            )
            return target if result.returncode == 0 and target.exists() else None
        except Exception as exc:
            log.debug("yt-dlp فشل для %s: %s", post.post_id, exc)
            return None

    def download_media(self, post: PostInfo, temp_dir: Path, tools: MediaTools) -> Optional[Path]:
        """
        تنزيل أعلى جودة MP4 مع مسار الصوت الأصلي المدمج:
          DASH MPD ← fallback_url ← تخمين الدقات ← دمج الصوت ← yt-dlp
        """
        video_path: Optional[Path] = None
        for url in self._video_candidates(post):
            candidate = temp_dir / f"{post.post_id}_v.mp4"
            if self._download_mp4(url, candidate):
                video_path = candidate
                break
        if video_path is None:
            return self._download_via_ytdlp(post, temp_dir)

        probe = tools.probe(video_path)
        if probe and tools.has_audio(probe):
            return video_path  # الملف المدمج يحتوي صوتاً أصلاً

        # Reddit يوزّع الفيديو والصوت كمسارين منفصلين (DASH)؛ ندمجهما بلا إعادة ترميز
        for audio_url in self._audio_candidates(post):
            audio_path = temp_dir / f"{post.post_id}_a.mp4"
            if self._download_mp4(audio_url, audio_path):
                merged = temp_dir / f"{post.post_id}_merged.mp4"
                if tools.mux_av(video_path, audio_path, merged):
                    merged_probe = tools.probe(merged)
                    if merged_probe and tools.has_audio(merged_probe):
                        return merged
                audio_path.unlink(missing_ok=True)

        # فشل الصوت المنفصل → نترك لـ yt-dlp محاولة أخيرة شاملة
        return self._download_via_ytdlp(post, temp_dir)


# ==============================================================================
# 6) بوابة الفحص الفني، الفلترة الموضوعية، وإدارة الدفعات
# ==============================================================================

REJECTION_LABELS: dict[str, str] = {
    "duplicate_id": "مكرر (معرّف منشور أو ميديا مستخدم سابقاً)",
    "negative_keyword": "كلمة سلبية / اختلاط تصنيفات",
    "no_video": "المنشور لا يحتوي على فيديو",
    "no_audio": "لا يوجد مسار صوت في المنشور",
    "download_failed": "تعذّر تنزيل الفيديو أو الصوت",
    "invalid_media": "ملف غير صالح أو فشل فحص ffprobe",
    "duration": "المدة خارج النطاق [4.0 - 15.0] ثانية",
    "resolution": "الدقة العظمى أقل من 720p",
    "silent_audio": "المسار الصوتي صامت تماماً",
    "visual_duplicate": "تكرار بصري عبر pHash",
    "optimize_failed": "فشل المعالجة والتطبيع (FFmpeg)",
    "final_check_failed": "فشل التحقق النهائي من المقطع المُجهّز",
}


def build_negative_patterns(category: str) -> list[tuple[str, re.Pattern[str]]]:
    """تجميع الكلمات السلبية العامة + الخاصة بالتصنيف مع حدود كلمة لمنع المطابقة الخاطئة."""
    theme = THEMES.get(category, {})
    words = list(GLOBAL_NEGATIVE_KEYWORDS) + list(theme.get("negative_keywords", ()))
    patterns: list[tuple[str, re.Pattern[str]]] = []
    seen: set[str] = set()
    for word in words:
        key = word.lower().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        patterns.append((key, re.compile(r"(?<!\w)" + re.escape(key) + r"(?!\w)", re.I)))
    return patterns


def match_negative_keyword(title: str, patterns: list[tuple[str, re.Pattern[str]]]) -> Optional[str]:
    for word, pattern in patterns:
        if pattern.search(title):
            return word
    return None


@dataclass
class BatchState:
    category: str
    index: int
    folder: Path
    count: int = 0
    ready: bool = False

    @property
    def name(self) -> str:
        return f"{self.category}_Batch_{self.index:02d}"


class BatchManager:
    """
    إدارة مجلدات الدفعات التسلسلية:
      - كل دفعة تحتوي بالضبط 5 مقاطع (clip_1.mp4 ... clip_5.mp4)
      - عند اكتمالها تُكتب علامة READY و manifest.json، وتُفتح الدفعة التالية فوراً
      - استئناف ذكي للدفعات غير المكتملة عند إعادة تشغيل السكربت
    """

    def __init__(self, base_dir: Path, batch_size: int = 5):
        self.base_dir = base_dir
        self.batch_size = batch_size

    def current_batch(self, category: str) -> BatchState:
        existing = sorted(
            self.base_dir.glob(f"{category}_Batch_*"),
            key=lambda p: int(re.search(r"_Batch_(\d+)$", p.name).group(1))
            if re.search(r"_Batch_(\d+)$", p.name) else 0,
        )
        for folder in reversed(existing):
            if not folder.is_dir():
                continue
            clips = sorted(folder.glob("clip_*.mp4"))
            ready = (folder / "READY").exists() or len(clips) >= self.batch_size
            if not ready:
                return BatchState(category, self._index_of(folder.name), folder, len(clips), False)
        next_index = (self._index_of(existing[-1].name) + 1) if existing else 1
        return BatchState(category, next_index, self.base_dir / f"{category}_Batch_{next_index:02d}", 0, False)

    @staticmethod
    def _index_of(name: str) -> int:
        match = re.search(r"_Batch_(\d+)$", name)
        return int(match.group(1)) if match else 0

    def commit_clip(self, batch: BatchState, optimized_file: Path, post: PostInfo,
                    phash_list: list[str]) -> Path:
        """نقل المقطع المُجهّز إلى الدفعة، تحديث الـ manifest، وإغلاق الدفعة عند اكتمال 5."""
        batch.folder.mkdir(parents=True, exist_ok=True)
        destination = batch.folder / f"clip_{batch.count + 1}.mp4"
        shutil.copy2(optimized_file, destination)
        batch.count += 1

        manifest_path = batch.folder / "manifest.json"
        manifest: dict[str, Any]
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except ValueError:
                manifest = {"category": batch.category, "batch": batch.name, "clips": []}
        else:
            manifest = {"category": batch.category, "batch": batch.name, "clips": []}
        manifest["clips"].append({
            "file": destination.name,
            "post_id": post.post_id,
            "media_id": post.media_id,
            "title": post.title,
            "subreddit": post.subreddit,
            "author": post.author,
            "score": post.score,
            "permalink": post.permalink or post.reddit_url,
            "phash": phash_list,
            "added_at": datetime.now(timezone.utc).isoformat(),
        })
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        if batch.count >= self.batch_size:
            batch.ready = True
            (batch.folder / "READY").write_text(
                f"[READY] {batch.name} — {batch.count} clips — "
                f"{datetime.now(timezone.utc).isoformat()}\n",
                encoding="utf-8",
            )
            log.success("اكتملت الدفعة [%s] وأصبحت جاهزة للمونتاج (5/5).", batch.name)
        else:
            log.info("[%s] [%d/5] %s", batch.name, batch.count, post.title[:72])
        return destination


# ==============================================================================
# 7) منسّق خط الإنتاج الكامل (Pipeline Orchestrator)
# ==============================================================================

@dataclass
class RunReport:
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    discovered: int = 0
    downloaded: int = 0
    accepted: int = 0
    auth_ok: bool = False
    rejected: Counter[str] = field(default_factory=Counter)
    rejection_samples: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    batches_ready: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def reject(self, code: str, detail: str = "") -> None:
        self.rejected[code] += 1
        if detail and len(self.rejection_samples[code]) < 5:
            self.rejection_samples[code].append(detail[:180])

    def to_dict(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at,
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "discovered": self.discovered,
            "downloaded": self.downloaded,
            "accepted": self.accepted,
            "auth_ok": self.auth_ok,
            "rejected_total": sum(self.rejected.values()),
            "rejected_by_reason": dict(self.rejected),
            "rejection_samples": dict(self.rejection_samples),
            "batches_ready": self.batches_ready,
            "errors": self.errors,
        }


class RedditHunterPipeline:
    """القائد المعماري: يربط الزحف ← الفحص ← التحسين ← التوزيع ← التنظيف."""

    def __init__(self, config: Config):
        self.cfg = config
        self.report = RunReport()
        self.tools = MediaTools()
        self.hashes = HashDatabase(config.hash_db_path)
        self.harvester = RedditHarvester(config)
        self.batches = BatchManager(config.base_dir, config.batch_size)
        self.negative_patterns = {
            cat: build_negative_patterns(cat) for cat in config.categories
        }
        self._temp_cleaned = False

    def prepare_workspace(self) -> None:
        self.cfg.base_dir.mkdir(parents=True, exist_ok=True)
        temp = self.cfg.temp_dir
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True, exist_ok=True)
        self._temp_cleaned = False
        atexit.register(self.cleanup_temp)

    def cleanup_temp(self) -> None:
        """مسح _temp_downloads دائماً حتى بعد انقطاع غير متوقع."""
        if self._temp_cleaned:
            return
        self._temp_cleaned = True
        try:
            if self.cfg.temp_dir.exists():
                shutil.rmtree(self.cfg.temp_dir, ignore_errors=True)
            self.cfg.temp_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def gather_category_posts(self, category: str) -> list[PostInfo]:
        """جمع أقوى المنشورات من كل مجتمعات التصنيف وترتيبها تنازلياً حسب التفاعل."""
        subreddits = list(dict.fromkeys(THEMES[category]["subreddits"]))
        raw_by_id: dict[str, dict[str, Any]] = {}
        for sub in subreddits:
            try:
                children = self.harvester.fetch_listing(sub)
                log.debug("r/%s: %d منشوراً", sub, len(children))
                for child in children:
                    pid = str(child.get("id") or "")
                    if pid and pid not in raw_by_id:
                        raw_by_id[pid] = child
                time.sleep(random.uniform(self.cfg.min_delay, self.cfg.max_delay))
            except Exception as exc:
                log.warning("تعذّر جلب r/%s: %s — المتابعة إلى المجتمع التالي.", sub, exc)
                self.report.errors.append(f"fetch r/{sub}: {exc}")
        posts: list[PostInfo] = []
        for data in raw_by_id.values():
            info = self.harvester.extract_post_info(data)
            if info and info.post_id:
                posts.append(info)
        # أقوى المنشورات تفاعلاً أولاً (Top engagement first)
        posts.sort(key=lambda p: p.score, reverse=True)
        log.info("تصنيف %s: تم اكتشاف %d منشور فيديو مرتب حسب التفاعل.", category, len(posts))
        return posts

    def validate_and_accept(self, post: PostInfo, category: str) -> Optional[tuple[list[str], Path]]:
        """
        بوابة الفحص الصارمة: تُرجع (بصمات pHash, الملف المُحسّن) عند النجاح،
        أو None بعد تسجيل سبب الرفض. تُحذف النسخ المؤقتة فور الرفض.
        """
        if not post.has_audio:
            self.report.reject("no_audio", f"{post.post_id} | {post.title}")
            return None
        if self.hashes.known_id(post.post_id, post.media_id):
            self.report.reject("duplicate_id", f"{post.post_id} | {post.title}")
            return None

        kw = match_negative_keyword(post.title, self.negative_patterns[category])
        if kw:
            self.report.reject("negative_keyword", f"'{kw}' | {post.title}")
            return None

        raw = self.harvester.download_media(post, self.cfg.temp_dir, self.tools)
        if raw is None:
            self.report.reject("download_failed", f"{post.post_id} | {post.title}")
            return None
        self.report.downloaded += 1

        probe = self.tools.probe(raw)
        if not probe or not self.tools.has_video(probe):
            self.report.reject("invalid_media", f"{post.post_id}")
            return None

        duration = self.tools.duration(probe)
        if not (self.cfg.min_duration <= duration <= self.cfg.max_duration):
            self.report.reject("duration", f"{post.post_id} | {duration:.2f}s")
            return None

        width, height = self.tools.dimensions(probe)
        if max(width, height) < self.cfg.min_max_dimension:
            self.report.reject("resolution", f"{post.post_id} | {width}x{height}")
            return None

        if not self.tools.has_audio(probe):
            self.report.reject("no_audio", f"{post.post_id} | مسار صوت مفقود بعد الدمج")
            return None
        if self.tools.is_silent(raw):
            self.report.reject("silent_audio", f"{post.post_id} | {post.title}")
            return None

        frame_hashes = self.tools.frame_hashes(raw, self.cfg.phash_frames)
        if not frame_hashes:
            self.report.reject("invalid_media", f"{post.post_id} | تعذّر استخراج الإطارات")
            return None
        duplicate_of = self.hashes.find_visual_duplicate(frame_hashes, self.cfg)
        if duplicate_of:
            self.report.reject("visual_duplicate", f"{post.post_id} ~ {duplicate_of}")
            return None

        optimized = self.cfg.temp_dir / f"{post.post_id}_final.mp4"
        ok, err = self.tools.optimize_clip(raw, optimized, self.cfg)
        if not ok:
            log.debug("فشل تحسين %s: %s", post.post_id, err)
            self.report.reject("optimize_failed", f"{post.post_id} | {err[:100]}")
            return None

        final_probe = self.tools.probe(optimized)
        if (not final_probe or not self.tools.has_video(final_probe)
                or not self.tools.has_audio(final_probe) or self.tools.duration(final_probe) <= 0):
            self.report.reject("final_check_failed", post.post_id)
            return None

        # لا نُسجل البصمة حتى تنجح عملية التخصيص إلى الدفعة، حتى لا يُحذَف
        # مقطع صالح من الجولات اللاحقة بسبب خطأ عابر في الكتابة.
        return frame_hashes, optimized

    def _batch_quota(self) -> dict[str, int]:
        """توزيع الدفعات المطلوبة بالتناوب العادل بين التصنيفات."""
        quotas = {cat: 0 for cat in self.cfg.categories}
        for i in range(self.cfg.target_batches):
            quotas[self.cfg.categories[i % len(self.cfg.categories)]] += 1
        return quotas

    def run(self) -> RunReport:
        self.prepare_workspace()
        self._print_banner()

        # فحص ذاتي إلزامي: يكشف الحظر والإذن قبل محاولة الزحف (لا فشل صامت)
        self.report.auth_ok = self.harvester.self_test()
        if not self.report.auth_ok:
            self._print_report()
            self._save_report()
            return self.report

        quotas = self._batch_quota()
        completed: dict[str, int] = {cat: 0 for cat in self.cfg.categories}
        pools: dict[str, list[PostInfo]] = {}
        attempts = 0
        active_categories = [c for c in self.cfg.categories if quotas.get(c, 0) > 0]

        try:
            # جولة تناوب عادلة: كل تصنيف يملأ دفعته دون أن يحتكر الجولة
            while any(completed[c] < quotas[c] for c in active_categories) and attempts < self.cfg.max_attempts:
                for category in active_categories:
                    while completed[category] < quotas[category] and attempts < self.cfg.max_attempts:
                        attempts += 1
                        if category not in pools:
                            pools[category] = self.gather_category_posts(category)
                        if not pools[category]:
                            log.warning("لا توجد منشورات متاحة لتصنيف %s؛ تخطيه.", category)
                            completed[category] = quotas[category]
                            break
                        post = pools[category].pop(0)
                        self.report.discovered += 1
                        try:
                            accepted = self.validate_and_accept(post, category)
                            if accepted is None:
                                # تسجيل مختصر لسبب الرفض في الطرفية
                                last_code, last_count = self.report.rejected.most_common(1)[0]
                                log.debug("رفض %s (%s)", post.post_id, last_code)
                                continue
                            frame_hashes, optimized_path = accepted
                            batch = self.batches.current_batch(category)
                            self.batches.commit_clip(batch, optimized_path, post, frame_hashes)
                            # تسجيل البصمة فور نجاح التخصيص إلى الدفعة
                            self.hashes.add({
                                "post_id": post.post_id,
                                "media_id": post.media_id,
                                "title": post.title,
                                "category": category,
                                "subreddit": post.subreddit,
                                "duration": round(self.tools.duration(self.tools.probe(optimized_path) or {}), 2),
                                "phash": frame_hashes,
                                "added_at": datetime.now(timezone.utc).isoformat(),
                            })
                            self.report.accepted += 1
                            if batch.ready:
                                completed[category] += 1
                                self.report.batches_ready.append(batch.name)
                        except Exception as exc:
                            # عزل الأخطاء: أي فشل في منشور أو مصدر لا يوقف الخط بأكمله
                            self.report.errors.append(f"{post.post_id}: {exc}")
                            log.warning("خطأ معالج %s: %s — المتابعة.", post.post_id, exc)
                            if self.cfg.verbose:
                                log.debug(traceback.format_exc())
                        finally:
                            time.sleep(random.uniform(self.cfg.min_delay, self.cfg.max_delay))
        except KeyboardInterrupt:
            log.warning("تم إيقاف التشغيل بواسطة المستخدم (Ctrl+C)؛ حفظ التقرير وتنظيف الملفات المؤقتة...")
        except Exception as exc:
            log.critical("خطأ جسيم في خط الإنتاج: %s", exc)
            if self.cfg.verbose:
                log.debug(traceback.format_exc())
        finally:
            self.cleanup_temp()
            self._print_report()
            self._save_report()
        return self.report

    def _print_banner(self) -> None:
        print()
        print("\033[1;96m" + "=" * 78 + "\033[0m")
        print("\033[1;96m   REDDIT HUNTER  |  محرك صيد وخراطة خامات الفيديو الفيروسية\033[0m")
        print("\033[1;96m" + "=" * 78 + "\033[0m")
        log.info("المجلد الأساسي : %s", self.cfg.base_dir)
        log.info("التصنيفات      : %s", ", ".join(self.cfg.categories))
        log.info("النافذة الزمنية: top/%s  |  الدفعات المستهدفة: %d × 5 مقاطع",
                 self.cfg.timeframe, self.cfg.target_batches)
        log.info("معايير القبول  : max(W,H)>=%d | %s-%s ث | صوت إلزامي | pHash فعّال",
                 self.cfg.min_max_dimension, self.cfg.min_duration, self.cfg.max_duration)
        log.info("قاعدة البصمات  : %s (%d مقطع مسجّل)",
                 self.cfg.hash_db_path.name, len(self.hashes.entries))
        # عرض حالة الإذن بوضوح (إلزامي منذ مايو 2026)
        self.harvester.resolve_auth()
        mode_label = {"oauth": "OAuth رسمي ✓", "cookie": "Cookie متصفح موثّق ✓",
                      "none": "✗ غير موثّق (سيُكشف الفحص الذاتي)"}.get(self.harvester.auth_mode, "غير معروف")
        log.info("حالة الإذن     : %s", mode_label)
        if self.cfg.cookie_file:
            log.info("ملف Cookie     : %s", self.cfg.cookie_file)
        print()

    def _print_report(self) -> None:
        print()
        print("\033[1;92m" + "=" * 78 + "\033[0m")
        print("\033[1;92m   التقرير النهائي لخط الإنتاج\033[0m")
        print("\033[1;92m" + "=" * 78 + "\033[0m")
        log.info("المنشورات المكتشفة : %d", self.report.discovered)
        log.info("الوسائط المُنزّلة   : %d", self.report.downloaded)
        auth_state = "\033[92m✓ موثّق\033[0m" if self.report.auth_ok else "\033[91m✗ غير موثّق / محظور\033[0m"
        log.info("حالة الإذن          : %s", auth_state)
        log.success("المقاطع المقبولة   : %d", self.report.accepted)
        log.info("المقاطع المرفوضة   : %d", sum(self.report.rejected.values()))
        for code, count in self.report.rejected.most_common():
            log.info("   ↳ %-28s : %d  (%s)", REJECTION_LABELS.get(code, code), count,
                     ", ".join(self.report.rejection_samples.get(code, [])[:1]))
        if self.report.batches_ready:
            log.success("دفعات جاهزة للمونتاج [%s]:", len(self.report.batches_ready))
            for name in self.report.batches_ready:
                print(f"      \033[92m[READY]\033[0m {self.cfg.base_dir / name}")
        else:
            log.warning("لا توجد دفعات مكتملة في هذه الجولة (قد تكمل الجولة القادمة الدفعات الجارية).")
        if self.report.errors:
            log.warning("أخطاء معزولة تم تجاوزها: %d", len(self.report.errors))
        log.info("مجلد _temp_downloads تم تنظيفه بالكامل ✓")
        print("\033[1;92m" + "=" * 78 + "\033[0m\n")

    def _save_report(self) -> None:
        try:
            self.cfg.report_path.write_text(
                json.dumps(self.report.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            log.debug("تعذّر حفظ التقرير: %s", exc)


# ==============================================================================
# 8) نقطة الدخول وواجهة سطر الأوامر
# ==============================================================================

def parse_args(argv: Optional[Iterable[str]] = None) -> Config:
    parser = argparse.ArgumentParser(
        description="محرك صيد وخراطة خامات فيديو Reddit الفيروسية وتوزيعها في دفعات من 5 مقاطع.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--base-dir", type=Path, default=DEFAULT_BASE_DIR,
                        help="مسار مشروع Ranking_Project على Windows")
    parser.add_argument("--timeframe", choices=("day", "week", "month"), default="week",
                        help="نافذة أقوى المنشورات تفاعلاً")
    parser.add_argument("--batches", type=int, default=3,
                        help="عدد الدفعات الجديدة المطلوبة في هذه الجولة (كل دفعة = 5 مقاطع)")
    parser.add_argument("--posts-per-sub", type=int, default=40,
                        help="عدد المنشورات المرشحة لكل مجتمع")
    parser.add_argument("--max-attempts", type=int, default=400,
                        help="سقف أمان لمحاولات الفحص")
    parser.add_argument("--categories", type=str, default="",
                        help="قائمة تصنيفات مفصولة بفواصل (افتراضي: الكل)")
    parser.add_argument("--proxy", type=str, default=None,
                        help="بروكسي اختياري مثل http://127.0.0.1:7890")
    parser.add_argument("--cookie-file", type=str, default=None,
                        help="مسار ملف Cookie لجلسة متصفح موثّقة (يحتوي token_v2)")
    parser.add_argument("--ffmpeg-dir", type=str, default=None,
                        help="مجلد يحتوي ffmpeg.exe و ffprobe.exe إن لم يكونا في PATH")
    parser.add_argument("--no-oauth", action="store_true",
                        help="تعطيل OAuth حتى لو كانت مفاتيح Reddit مضبوطة في البيئة")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="عرض رسائل التشخيص التفصيلية")
    args = parser.parse_args(list(argv) if argv is not None else None)

    base_dir = args.base_dir
    # نلتزم بالمسار المطلوب (يحدده المستخدم) ونُنشئه تلقائياً إن لم يكن موجوداً،
    # بدلاً من إعادة توجيه المخرجات بعيداً عن Ranking_Project.
    categories = [c.strip() for c in args.categories.split(",") if c.strip()] if args.categories else list(THEMES)
    invalid = [c for c in categories if c not in THEMES]
    if invalid:
        parser.error(f"تصنيفات غير معروفة: {', '.join(invalid)} — المتاح: {', '.join(THEMES)}")

    if args.ffmpeg_dir:
        os.environ["PATH"] = str(Path(args.ffmpeg_dir)) + os.pathsep + os.environ.get("PATH", "")

    return Config(
        base_dir=base_dir,
        timeframe=args.timeframe,
        target_batches=max(1, args.batches),
        posts_per_subreddit=max(1, args.posts_per_sub),
        max_attempts=max(1, args.max_attempts),
        categories=categories,
        proxy=args.proxy,
        cookie_file=Path(args.cookie_file) if args.cookie_file else None,
        verbose=args.verbose,
        use_oauth=not args.no_oauth,
    )


def main(argv: Optional[Iterable[str]] = None) -> int:
    config = parse_args(argv)
    setup_console(config.verbose)
    try:
        pipeline = RedditHunterPipeline(config)
    except RuntimeError as exc:
        log.critical("%s", exc)
        return 1
    # معالجة أنيقة لإشارة الإنهاء على Windows/Linux
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        except (ValueError, OSError):
            pass
    pipeline.run()
    return 0 if pipeline.report.auth_ok else 1


if __name__ == "__main__":
    sys.exit(main())
