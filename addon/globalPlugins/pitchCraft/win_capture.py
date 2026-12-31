# -*- coding: utf-8 -*-
"""Windows x64 capture and window utilities for Melodyne Access.

All Win32 ctypes calls declare explicit argtypes and restype for 64-bit safety
in NVDA 2026.1+ (x64). Pure standard library — zero external image libraries.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import struct
import time
import zlib
from typing import List, Optional, Tuple

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

# Explicit x64 Win32 signatures
_ENUM_CHILD_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = [wintypes.HWND, _ENUM_CHILD_PROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_size_t),
]
user32.SendMessageTimeoutW.restype = ctypes.c_size_t
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_u", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

# Virtual-key table for numeric text entry (Celemony GNEmbedded ignores VK_PACKET / KEYEVENTF_UNICODE)
_CHAR_TO_VK = {
    "0": 0x30,
    "1": 0x31,
    "2": 0x32,
    "3": 0x33,
    "4": 0x34,
    "5": 0x35,
    "6": 0x36,
    "7": 0x37,
    "8": 0x38,
    "9": 0x39,
    "-": 0xBD,  # VK_OEM_MINUS
    "+": 0xBB,  # VK_OEM_PLUS
    ".": 0xBE,  # VK_OEM_PERIOD
}

try:
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
    _HAS_GET_DPI = True
except AttributeError:
    _HAS_GET_DPI = False

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.BitBlt.argtypes = [
    wintypes.HDC,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HDC,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.DWORD,
]
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


gdi32.GetDIBits.argtypes = [
    wintypes.HDC,
    wintypes.HBITMAP,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    ctypes.POINTER(_BITMAPINFOHEADER),
    wintypes.UINT,
]
gdi32.GetDIBits.restype = ctypes.c_int

SRCCOPY = 0x00CC0020
PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002
SMTO_ABORTIFHUNG = 0x0002
WM_NULL = 0x0000


@dataclass
class Frame:
    """Top-down RGB24 frame of a window client area."""

    width: int
    height: int
    rgb: bytes
    method: str = "bitblt"
    capture_ms: float = 0.0

    def gray_at(self, x: int, y: int) -> int:
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return 0
        off = (y * self.width + x) * 3
        return (self.rgb[off] + self.rgb[off + 1] + self.rgb[off + 2]) // 3

    def crop_upscaled_rgb(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        scale: int = 3,
        pad: int = 16,
        stretch_contrast: bool = True,
        bilinear: bool = True,
    ) -> Tuple[int, int, bytes]:
        """Crop [x1:x2, y1:y2), contrast-stretch, upscale (bilinear or nearest) and white-pad.

        Bilinear 3x preserves anti-aliased UI font curves at ~24px cap-height (Tesseract 5 LSTM
        sweet spot), preventing nearest-neighbor staircase glitches ('Do 3' -> 'Dia 3', 'Sol#' -> 'Sal4').
        Returns (out_width, out_height, rgb24_bytes) ready for libtesseract-5.
        """
        x1 = max(0, min(self.width, x1))
        x2 = max(x1, min(self.width, x2))
        y1 = max(0, min(self.height, y1))
        y2 = max(y1, min(self.height, y2))
        cw = x2 - x1
        ch = y2 - y1
        if cw <= 0 or ch <= 0:
            return 0, 0, b""

        # Extract grayscale crop
        g_rows: List[List[int]] = []
        lo = 255
        hi = 0
        rgb = self.rgb
        row_stride = self.width * 3
        for y in range(y1, y2):
            base = y * row_stride + x1 * 3
            row_vals: List[int] = []
            for i in range(cw):
                off = base + i * 3
                v = (rgb[off] + rgb[off + 1] + rgb[off + 2]) // 3
                row_vals.append(v)
                if v < lo:
                    lo = v
                if v > hi:
                    hi = v
            g_rows.append(row_vals)

        sw = cw * scale
        sh = ch * scale
        out_w = sw + pad * 2
        out_h = sh + pad * 2
        white_row = b"\xff" * (out_w * 3)
        pad_bytes = b"\xff" * (pad * 3)
        out = bytearray(white_row * pad)

        span = hi - lo
        use_stretch = stretch_contrast and span >= 12

        if bilinear and scale > 1 and cw >= 2 and ch >= 2:
            if use_stretch:
                inv = 255.0 / span
                gn = [[(v - lo) * inv for v in row] for row in g_rows]
            else:
                gn = [[float(v) for v in row] for row in g_rows]

            x_map = []
            for sx in range(sw):
                fx = (sx + 0.5) / scale - 0.5
                if fx <= 0.0:
                    x_map.append((0, 0, 0.0))
                elif fx >= cw - 1:
                    x_map.append((cw - 1, cw - 1, 0.0))
                else:
                    x0 = int(fx)
                    x_map.append((x0, x0 + 1, fx - x0))

            for sy in range(sh):
                fy = (sy + 0.5) / scale - 0.5
                if fy <= 0.0:
                    y0, y1i, wy = 0, 0, 0.0
                elif fy >= ch - 1:
                    y0, y1i, wy = ch - 1, ch - 1, 0.0
                else:
                    y0 = int(fy)
                    y1i = y0 + 1
                    wy = fy - y0
                r0 = gn[y0]
                r1 = gn[y1i]
                omy = 1.0 - wy
                line = bytearray(pad_bytes)
                for x0, x1i, wx in x_map:
                    v0 = r0[x0] + (r0[x1i] - r0[x0]) * wx
                    v1 = r1[x0] + (r1[x1i] - r1[x0]) * wx
                    iv = int(v0 * omy + v1 * wy + 0.5)
                    if iv < 0:
                        iv = 0
                    elif iv > 255:
                        iv = 255
                    line.append(iv)
                    line.append(iv)
                    line.append(iv)
                line.extend(pad_bytes)
                out.extend(line)
        else:
            for row_vals in g_rows:
                line = bytearray(pad_bytes)
                if use_stretch:
                    inv = 255.0 / span
                    for v in row_vals:
                        sv = int((v - lo) * inv)
                        if sv < 0:
                            sv = 0
                        elif sv > 255:
                            sv = 255
                        px = bytes((sv, sv, sv)) * scale
                        line.extend(px)
                else:
                    for v in row_vals:
                        px = bytes((v, v, v)) * scale
                        line.extend(px)
                line.extend(pad_bytes)
                bline = bytes(line)
                for _ in range(scale):
                    out.extend(bline)

        out.extend(white_row * pad)
        return out_w, out_h, bytes(out)

    def has_ink_in_rect(self, x1: int, y1: int, x2: int, y2: int, delta: int = 35) -> bool:
        """Fast check whether a box has any dark text strokes (avoids OCR on empty fields)."""
        x1 = max(0, min(self.width, x1))
        x2 = max(x1, min(self.width, x2))
        y1 = max(0, min(self.height, y1))
        y2 = max(y1, min(self.height, y2))
        if x2 <= x1 or y2 <= y1:
            return False
        lo = 255
        hi = 0
        rgb = self.rgb
        row_stride = self.width * 3
        for y in range(y1, y2):
            base = y * row_stride + x1 * 3
            for i in range(x2 - x1):
                off = base + i * 3
                v = (rgb[off] + rgb[off + 1] + rgb[off + 2]) // 3
                if v < lo:
                    lo = v
                if v > hi:
                    hi = v
        return (hi - lo) >= delta

    def save_png(self, path: str) -> None:
        save_rgb_png(path, self.width, self.height, self.rgb)

    @classmethod
    def from_png(cls, path: str) -> "Frame":
        """Load an uncompressed/zlib 8-bit RGB PNG (used for offline testing)."""
        with open(path, "rb") as f:
            data = f.read()
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"Not a PNG file: {path}")
        pos = 8
        idat = bytearray()
        w = h = 0
        while pos < len(data):
            ln, = struct.unpack_from(">I", data, pos)
            pos += 4
            tag = data[pos : pos + 4]
            pos += 4
            chunk = data[pos : pos + ln]
            pos += ln + 4
            if tag == b"IHDR":
                w, h = struct.unpack_from(">II", chunk, 0)
            elif tag == b"IDAT":
                idat.extend(chunk)
        raw = zlib.decompress(bytes(idat))
        stride = 1 + w * 3
        rgb = bytearray(w * h * 3)
        for y in range(h):
            rgb[y * w * 3 : (y + 1) * w * 3] = raw[y * stride + 1 : (y + 1) * stride]
        return cls(width=w, height=h, rgb=bytes(rgb), method="png", capture_ms=0.0)


def save_rgb_png(path: str, width: int, height: int, rgb: bytes) -> None:
    """Write an 8-bit RGB PNG using only Python stdlib."""
    stride = width * 3
    rows = [b"\x00" + rgb[y * stride : (y + 1) * stride] for y in range(height)]
    raw = b"".join(rows)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def is_window_valid(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def get_class_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClassNameW(hwnd, buf, 256)
    return buf.value[:n] if n > 0 else ""


def get_window_text(hwnd: int) -> str:
    if not hwnd:
        return ""
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def get_client_size(hwnd: int) -> Tuple[int, int]:
    r = wintypes.RECT()
    if not hwnd or not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return 0, 0
    return max(0, r.right - r.left), max(0, r.bottom - r.top)


def get_window_dpi(hwnd: int) -> int:
    if _HAS_GET_DPI and hwnd:
        try:
            dpi = int(user32.GetDpiForWindow(hwnd))
            if dpi > 0:
                return dpi
        except Exception:
            pass
    return 96


def is_host_responsive(hwnd: int, timeout_ms: int = 40) -> bool:
    """Quick non-blocking liveness probe so we never stall during heavy audio/project loads."""
    if not is_window_valid(hwnd):
        return False
    res = ctypes.c_size_t(0)
    ok = user32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, timeout_ms, ctypes.byref(res))
    return bool(ok)


def find_gn_child(hwnd: int) -> Optional[int]:
    """Return hwnd itself if it is a Melodyne GNEmbedded/GNWindowDoc canvas,
    otherwise find the largest visible GNEmbedded* descendant.
    """
    if not is_window_valid(hwnd):
        return None
    cls = get_class_name(hwnd)
    if cls.startswith("GNEmbedded") or cls == "GNWindowDoc":
        return hwnd

    candidates: List[Tuple[int, int]] = []

    def _cb(child_hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(child_hwnd):
            ccls = get_class_name(child_hwnd)
            if ccls.startswith("GNEmbedded") or ccls == "GNWindowDoc":
                w, h = get_client_size(child_hwnd)
                if w >= 200 and h >= 200:
                    candidates.append((w * h, child_hwnd))
        return True

    user32.EnumChildWindows(hwnd, _ENUM_CHILD_PROC(_cb), 0)
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def _bgra_to_rgb(bgra: bytes, width: int, height: int) -> bytes:
    n = width * height
    rgb = bytearray(n * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    return bytes(rgb)


def _is_frame_blank(rgb: bytes) -> bool:
    # Fast sample of every ~64th byte
    sample = rgb[::64]
    if not sample:
        return True
    return len(set(sample)) <= 2


def _grab_gdi(hwnd: int, use_print_window: bool, pw_flags: int = PW_CLIENTONLY | PW_RENDERFULLCONTENT) -> Optional[Frame]:
    cw, ch = get_client_size(hwnd)
    if cw <= 0 or ch <= 0:
        return None
    t0 = time.perf_counter()
    hdc_src = user32.GetDC(hwnd)
    if not hdc_src:
        return None
    hdc_mem = None
    hbmp = None
    old_obj = None
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_src)
        if not hdc_mem:
            return None
        hbmp = gdi32.CreateCompatibleBitmap(hdc_src, cw, ch)
        if not hbmp:
            return None
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        if use_print_window:
            ok = bool(user32.PrintWindow(hwnd, hdc_mem, pw_flags))
        else:
            ok = bool(gdi32.BitBlt(hdc_mem, 0, 0, cw, ch, hdc_src, 0, 0, SRCCOPY))
        if not ok:
            return None

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = cw
        bmi.biHeight = -ch  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        buf = (ctypes.c_ubyte * (cw * ch * 4))()
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, ch, buf, ctypes.byref(bmi), 0)
        if lines <= 0:
            return None
        rgb = _bgra_to_rgb(bytes(buf), cw, ch)
    finally:
        if hdc_mem and old_obj:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hwnd, hdc_src)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    method = "printwindow" if use_print_window else "bitblt"
    return Frame(width=cw, height=ch, rgb=rgb, method=method, capture_ms=dt_ms)


def capture_window(hwnd: int) -> Optional[Frame]:
    """Capture Melodyne's client area quickly via BitBlt (~8ms), with PrintWindow fallback."""
    if not is_window_valid(hwnd):
        return None
    if not is_host_responsive(hwnd, timeout_ms=40):
        return None

    frame = _grab_gdi(hwnd, use_print_window=False)
    if frame is not None and not _is_frame_blank(frame.rgb):
        return frame

    # Fallback: PrintWindow works even when another window overlaps the canvas
    frame = _grab_gdi(hwnd, use_print_window=True, pw_flags=PW_CLIENTONLY | PW_RENDERFULLCONTENT)
    if frame is not None and not _is_frame_blank(frame.rgb):
        return frame

    return frame


def _send_inputs(items: List[_INPUT]) -> int:
    arr = (_INPUT * len(items))(*items)
    return int(user32.SendInput(len(items), arr, ctypes.sizeof(_INPUT)))


def _mouse_event(flags: int) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_MOUSE
    inp.mi.dwFlags = flags
    return inp


def _key_unicode(ch: str, keyup: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki.wVk = 0
    inp.ki.wScan = ord(ch)
    inp.ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if keyup else 0)
    return inp


def _key_vk(vk: int, keyup: bool = False) -> _INPUT:
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki.wVk = vk
    inp.ki.wScan = user32.MapVirtualKeyW(vk, 0)
    inp.ki.dwFlags = KEYEVENTF_KEYUP if keyup else 0
    return inp


def edit_client_box_value(hwnd: int, cx: int, cy: int, value_text: str) -> bool:
    """Double-click a Melodyne numeric box at client (cx, cy), type value_text and press Enter.

    Uses hardware virtual keys (with scan codes) because Celemony GNEmbedded ignores KEYEVENTF_UNICODE.
    Saves and immediately restores the user's cursor position.
    """
    if not is_window_valid(hwnd):
        return False
    pt = wintypes.POINT(int(cx), int(cy))
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return False
    old_pt = wintypes.POINT()
    has_old = bool(user32.GetCursorPos(ctypes.byref(old_pt)))
    try:
        user32.SetCursorPos(pt.x, pt.y)
        time.sleep(0.020)
        # Double-click opens Melodyne's inline text editor with the current value selected
        _send_inputs([_mouse_event(MOUSEEVENTF_LEFTDOWN), _mouse_event(MOUSEEVENTF_LEFTUP)])
        time.sleep(0.040)
        _send_inputs([_mouse_event(MOUSEEVENTF_LEFTDOWN), _mouse_event(MOUSEEVENTF_LEFTUP)])
        time.sleep(0.110)

        for ch in value_text:
            vk = _CHAR_TO_VK.get(ch)
            if vk is not None:
                _send_inputs([_key_vk(vk, keyup=False), _key_vk(vk, keyup=True)])
            else:
                _send_inputs([_key_unicode(ch, keyup=False), _key_unicode(ch, keyup=True)])
            time.sleep(0.025)
        time.sleep(0.025)
        _send_inputs([_key_vk(VK_RETURN, keyup=False), _key_vk(VK_RETURN, keyup=True)])
        return True
    finally:
        if has_old:
            user32.SetCursorPos(old_pt.x, old_pt.y)
