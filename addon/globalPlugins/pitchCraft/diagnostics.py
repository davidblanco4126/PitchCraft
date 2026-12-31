# -*- coding: utf-8 -*-
"""One-key diagnostic report generator for PitchCraft (NVDA+Shift+D)."""

from __future__ import annotations

import datetime
import json
import os
from typing import Optional

from .inspector import (
    detect_layout,
    dump_debug_crops,
    read_header,
    read_inspector_full,
    read_note_fast,
)
from .ocr_engine import TesseractEngine
from .plist_reader import MelodyneConfig
from .win_capture import (
    capture_window,
    get_class_name,
    get_client_size,
    get_window_dpi,
    get_window_text,
)


def _desktop_dir() -> str:
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010 (handles OneDrive / localized Escritorio!)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and os.path.isdir(buf.value):
            return buf.value
    except Exception:
        pass
    userprofile = os.environ.get("USERPROFILE", os.path.expanduser("~"))
    desktop = os.path.join(userprofile, "Desktop")
    if os.path.isdir(desktop):
        return desktop
    return userprofile


def save_diagnostic_report(
    hwnd: int,
    ocr: TesseractEngine,
    config: Optional[MelodyneConfig] = None,
    base_dir: Optional[str] = None,
) -> str:
    """Capture Melodyne, dump crops + raw OCR + parsed values, and return folder path."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    root = base_dir or _desktop_dir()
    out_dir = os.path.join(root, f"pitchcraft-diag-{stamp}")
    os.makedirs(out_dir, exist_ok=True)

    cw, ch = get_client_size(hwnd)
    report = {
        "timestamp": stamp,
        "hwnd": hex(hwnd) if hwnd else None,
        "window_class": get_class_name(hwnd),
        "window_text": get_window_text(hwnd),
        "client_size": [cw, ch],
        "dpi": get_window_dpi(hwnd),
        "ocr_dir": ocr.tess_dir,
        "ocr_ready": ocr.ensure_ready(),
        "ocr_error": ocr.init_error,
        "plist": {
            "path": config.plist_path if config else "",
            "version": config.version if config else "",
            "notation": config.notation if config else "",
            "shortcut_count": len(config.command_to_gesture) if config else 0,
        },
    }

    frame = capture_window(hwnd)
    if frame is None:
        report["capture"] = {"ok": False}
    else:
        frame.save_png(os.path.join(out_dir, "melodyne_window.png"))
        layout = detect_layout(frame)
        fast = read_note_fast(frame, ocr, layout)
        full = read_inspector_full(frame, ocr, layout)
        header = read_header(frame, ocr, layout)
        crops_raw = dump_debug_crops(frame, ocr, os.path.join(out_dir, "crops"))

        report["capture"] = {
            "ok": True,
            "method": frame.method,
            "capture_ms": round(frame.capture_ms, 2),
            "size": [frame.width, frame.height],
        }
        report["layout"] = {
            "inspector_visible": layout.inspector_visible,
            "inspector_boxes": layout.inspector_boxes,
            "toolbar_y": [layout.toolbar_y1, layout.toolbar_y2],
            "toolbar_boxes": layout.toolbar_boxes,
        }
        report["parsed"] = {
            "fast_short": fast.format_short(),
            "fast_source": fast.source,
            "inspector_full": full.format_inspector(),
            "header": header.format_speech(),
        }
        report["raw_ocr_crops"] = crops_raw

    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    return out_dir
