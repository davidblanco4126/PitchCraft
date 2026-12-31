# -*- coding: utf-8 -*-
"""In-process libtesseract-5 OCR wrapper via ctypes (x64, thread-safe, LRU cached).

Zero subprocess overhead (~4-8 ms per single-line inspector box) and no OpenCV/SciPy.
"""

from __future__ import annotations

from collections import OrderedDict
import ctypes
import os
import threading
import zlib
from typing import Optional

# Targeted whitelists prevent common OCR confusions (e.g. '0 ct' -> 'Oct', '-1 ct' -> '-ct')
WHITELIST_NOTE = "0123456789#b- DoReMiFaSolLaSiCDEFGAB"
WHITELIST_NUMBER = "0123456789+-."
WHITELIST_NUMERIC = "0123456789+-.,% ctHzdB"
WHITELIST_TEMPO = "0123456789(). "
WHITELIST_TEXT = "0123456789+-#.%()/: ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

PSM_SINGLE_BLOCK = 6
PSM_SINGLE_LINE = 7
PSM_SINGLE_WORD = 8


def find_tesseract_dir() -> Optional[str]:
    """Locate the directory containing libtesseract-5.dll and tessdata/."""
    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(pkg_dir, "tesseract"),
        os.environ.get("PITCHCRAFT_TESSERACT_DIR", ""),
        os.environ.get("MELODYNE_ACCESS_TESSERACT_DIR", ""),
        # Dev-checkout convenience fallback (never relied on in packaged .nvda-addon)
        os.path.abspath(os.path.join(pkg_dir, "..", "..", "..", "..", "AccessSuite", "tesseract")),
    ]
    for path in candidates:
        if path and os.path.isfile(os.path.join(path, "libtesseract-5.dll")):
            return path
    return None


class TesseractEngine:
    """Thread-safe in-process libtesseract-5 engine with bounded LRU cache."""

    def __init__(self, tess_dir: Optional[str] = None, lang: str = "eng", cache_size: int = 512):
        self._tess_dir = tess_dir or find_tesseract_dir()
        self._lang = lang
        self._cache_size = cache_size
        self._cache: "OrderedDict[tuple, str]" = OrderedDict()
        self._lock = threading.Lock()
        self._dll = None
        self._dll_dir_handle = None
        self._api = None
        self._current_psm: Optional[int] = None
        self._current_whitelist: Optional[str] = None
        self._init_error: Optional[str] = None

    @property
    def init_error(self) -> Optional[str]:
        return self._init_error

    @property
    def tess_dir(self) -> Optional[str]:
        return self._tess_dir

    def ensure_ready(self) -> bool:
        with self._lock:
            return self._ensure_ready_locked()

    def _ensure_ready_locked(self) -> bool:
        if self._api is not None:
            return True
        if self._init_error is not None:
            return False
        if not self._tess_dir:
            self._init_error = "No se encontro libtesseract-5.dll"
            return False
        dll_path = os.path.join(self._tess_dir, "libtesseract-5.dll")
        tessdata_dir = os.path.join(self._tess_dir, "tessdata")
        if not os.path.isfile(dll_path) or not os.path.isdir(tessdata_dir):
            self._init_error = f"Falta libtesseract-5.dll o tessdata en {self._tess_dir}"
            return False

        try:
            if hasattr(os, "add_dll_directory"):
                self._dll_dir_handle = os.add_dll_directory(self._tess_dir)
            tess = ctypes.CDLL(dll_path)
            tess.TessBaseAPICreate.argtypes = []
            tess.TessBaseAPICreate.restype = ctypes.c_void_p
            tess.TessBaseAPIDelete.argtypes = [ctypes.c_void_p]
            tess.TessBaseAPIDelete.restype = None
            tess.TessBaseAPIInit3.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
            tess.TessBaseAPIInit3.restype = ctypes.c_int
            tess.TessBaseAPISetPageSegMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
            tess.TessBaseAPISetPageSegMode.restype = None
            tess.TessBaseAPISetVariable.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
            tess.TessBaseAPISetVariable.restype = ctypes.c_int
            tess.TessBaseAPISetImage.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
            ]
            tess.TessBaseAPISetImage.restype = None
            tess.TessBaseAPIGetUTF8Text.argtypes = [ctypes.c_void_p]
            tess.TessBaseAPIGetUTF8Text.restype = ctypes.c_void_p
            tess.TessDeleteText.argtypes = [ctypes.c_void_p]
            tess.TessDeleteText.restype = None

            api = tess.TessBaseAPICreate()
            if not api:
                self._init_error = "TessBaseAPICreate devolvio NULL"
                return False
            rc = tess.TessBaseAPIInit3(api, tessdata_dir.encode("utf-8"), self._lang.encode("ascii"))
            if rc != 0:
                tess.TessBaseAPIDelete(api)
                self._init_error = f"TessBaseAPIInit3 fallo con codigo {rc}"
                return False

            # Keep CPU footprint minimal and disable English dictionary bias (prevents 'Sol' -> 'Sal')
            tess.TessBaseAPISetVariable(api, b"debug_file", b"NUL")
            tess.TessBaseAPISetVariable(api, b"load_system_dawg", b"0")
            tess.TessBaseAPISetVariable(api, b"load_freq_dawg", b"0")
            self._dll = tess
            self._api = api
            return True
        except Exception as exc:
            self._init_error = str(exc)
            return False

    def read_rgb(
        self,
        rgb: bytes,
        width: int,
        height: int,
        psm: int = PSM_SINGLE_LINE,
        whitelist: str = WHITELIST_TEXT,
        use_cache: bool = True,
    ) -> str:
        """Recognize text from an RGB24 buffer."""
        if not rgb or width <= 0 or height <= 0:
            return ""
        cache_key = (psm, whitelist, width, height, zlib.crc32(rgb) & 0xFFFFFFFF)
        with self._lock:
            if use_cache and cache_key in self._cache:
                self._cache.move_to_end(cache_key)
                return self._cache[cache_key]

            if not self._ensure_ready_locked():
                return ""

            if self._current_psm != psm:
                self._dll.TessBaseAPISetPageSegMode(self._api, psm)
                self._current_psm = psm
            if self._current_whitelist != whitelist:
                self._dll.TessBaseAPISetVariable(
                    self._api,
                    b"tessedit_char_whitelist",
                    whitelist.encode("ascii", "ignore"),
                )
                self._current_whitelist = whitelist

            self._dll.TessBaseAPISetImage(self._api, rgb, width, height, 3, width * 3)
            ptr = self._dll.TessBaseAPIGetUTF8Text(self._api)
            if not ptr:
                text = ""
            else:
                try:
                    text = ctypes.string_at(ptr).decode("utf-8", "replace").strip()
                finally:
                    self._dll.TessDeleteText(ptr)

            if use_cache:
                self._cache[cache_key] = text
                if len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
            return text

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def close(self) -> None:
        with self._lock:
            if self._api is not None and self._dll is not None:
                try:
                    self._dll.TessBaseAPIDelete(self._api)
                except Exception:
                    pass
            self._api = None
            self._dll = None
            if self._dll_dir_handle is not None:
                try:
                    self._dll_dir_handle.close()
                except Exception:
                    pass
                self._dll_dir_handle = None
            self._cache.clear()
