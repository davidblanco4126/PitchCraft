# -*- coding: utf-8 -*-
"""Geometry detection and OCR reading for Melodyne 5 Note Inspector and Toolbar.

Auto-detects the 10 Left Note Inspector boxes dynamically from live pixels
(no hardcoded Y coordinates), with automatic fallback to the Toolbar's 2 boxes
when the Left Inspector panel is hidden.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .ocr_engine import (
    PSM_SINGLE_LINE,
    PSM_SINGLE_WORD,
    TesseractEngine,
    WHITELIST_NOTE,
    WHITELIST_NUMBER,
    WHITELIST_NUMERIC,
    WHITELIST_TEMPO,
    WHITELIST_TEXT,
)
from .parsers import (
    HeaderSnapshot,
    NoteSnapshot,
    cents_from_freq,
    note_from_freq_and_cents,
    parse_algorithm_text,
    parse_cents,
    parse_freq_hz,
    parse_key_text,
    parse_note_name,
    parse_tempo_text,
    parse_unit_value,
)
from .win_capture import Frame

Rect = Tuple[int, int, int, int]  # (x1, y1, x2, y2)

# Expected order of the 10 boxes in Melodyne 5's Left Note Inspector
INSPECTOR_BOX_NAMES = (
    "pitch",         # 0: Sib 3
    "cents",         # 1: -41 ct
    "freq_hz",       # 2: 227.6 Hz
    "modulation",    # 3: 100.0 %
    "drift",         # 4: 100.0 %
    "formant",       # 5: 0 ct
    "amplitude",     # 6: 0.00 dB
    "mute_btn",      # 7: Anular nota / Mute note
    "attack_speed",  # 8: 0.0 %
    "sibilance",     # 9: 0 %
)


@dataclass
class DetectedLayout:
    inspector_visible: bool
    inspector_boxes: List[Rect]
    inspector_width: int
    toolbar_y1: int
    toolbar_y2: int
    toolbar_boxes: List[Rect]


def _find_horizontal_box_borders(
    frame: Frame,
    x_scan_start: int,
    x_scan_end: int,
    y_start: int,
    y_end: int,
    bg_gray: int,
) -> List[int]:
    """Find Y rows of uniform horizontal border lines darker than the panel background."""
    borders: List[int] = []
    xs = range(x_scan_start, min(x_scan_end, frame.width))
    n = len(xs)
    if n < 10:
        return borders
    for y in range(max(0, y_start), min(y_end, frame.height)):
        lo = 255
        hi = 0
        total = 0
        for x in xs:
            v = frame.gray_at(x, y)
            total += v
            if v < lo:
                lo = v
            if v > hi:
                hi = v
        mean_v = total / n
        if mean_v < bg_gray - 18 and (hi - lo) < 18:
            borders.append(y)
    return borders


def detect_inspector_boxes(frame: Frame) -> List[Rect]:
    """Auto-detect the Note Inspector field boxes inside Melodyne's left panel."""
    if frame.width < 220 or frame.height < 340:
        return []

    # Sample background of left panel (x=10, y=100 is flat gray ~191 in light theme)
    bg = frame.gray_at(10, 100)
    # Verify a vertical separator exists near x=195..210 (marks Left Inspector right edge)
    sep_found = False
    for sx in range(190, min(225, frame.width)):
        col_dark = sum(1 for sy in range(80, 260, 10) if frame.gray_at(sx, sy) < bg - 25)
        if col_dark >= 14:
            sep_found = True
            break
    if not sep_found:
        return []

    border_ys = _find_horizontal_box_borders(frame, 110, 165, 62, min(330, frame.height), bg)
    boxes: List[Rect] = []
    i = 0
    while i + 1 < len(border_ys):
        y1 = border_ys[i]
        y2 = border_ys[i + 1]
        if 13 <= (y2 - y1) <= 28:
            ym = (y1 + y2) // 2
            xl = 110
            while xl > 75 and frame.gray_at(xl, ym) > bg - 15:
                xl -= 1
            xr = 165
            while xr < 198 and frame.gray_at(xr, ym) > bg - 15:
                xr += 1
            if (xr - xl) >= 40:
                boxes.append((xl, y1, xr, y2))
            i += 2
        else:
            i += 1
    return boxes


def detect_toolbar_boxes(frame: Frame) -> Tuple[int, int, List[Rect]]:
    """Auto-detect rectangular text boxes in Melodyne's main toolbar row (y ~ 26..62)."""
    # Find toolbar background gray around (x=frame.width//2, y=30)
    y_top = 26
    y_bot = min(64, frame.height - 1)
    # Look for horizontal top/bottom borders of toolbar text fields (y ~ 32..56, height ~ 18..24)
    # Toolbar field interiors are ~215-225 gray, borders ~130-150 gray
    bg = frame.gray_at(min(frame.width - 10, 800), 30)
    boxes: List[Rect] = []
    # Scan across X for continuous dark horizontal top border segments of width >= 45
    candidate_y1 = None
    candidate_y2 = None
    for y in range(28, 42):
        # Count runs of border-like gray in [100..750]
        dark_count = sum(1 for x in range(120, min(750, frame.width)) if frame.gray_at(x, y) < bg - 18)
        if dark_count >= 120:
            candidate_y1 = y
            break
    if candidate_y1 is not None:
        for y in range(candidate_y1 + 14, min(candidate_y1 + 28, y_bot)):
            dark_count = sum(1 for x in range(120, min(750, frame.width)) if frame.gray_at(x, y) < bg - 18)
            if dark_count >= 120:
                candidate_y2 = y
                break
    if candidate_y1 is None or candidate_y2 is None:
        # Safe fallback for standard 100% DPI Melodyne 5.4 VST3
        return 33, 54, [
            (127, 33, 187, 54),  # Key
            (194, 33, 265, 54),  # Tempo
            (552, 33, 624, 54),  # Toolbar Edit1
            (632, 33, 704, 54),  # Toolbar Edit2
        ]

    # Segment runs along candidate_y1 that also have a border at candidate_y2
    in_run = False
    run_start = 0
    for x in range(110, min(760, frame.width)):
        is_b = (frame.gray_at(x, candidate_y1) < bg - 16) and (frame.gray_at(x, candidate_y2) < bg - 16)
        if is_b and not in_run:
            in_run = True
            run_start = x
        elif not is_b and in_run:
            in_run = False
            if x - run_start >= 48:
                boxes.append((run_start, candidate_y1, x - 1, candidate_y2))
    if in_run and (min(760, frame.width) - run_start) >= 48:
        boxes.append((run_start, candidate_y1, min(760, frame.width) - 1, candidate_y2))

    return candidate_y1, candidate_y2, boxes


def detect_layout(frame: Frame) -> DetectedLayout:
    insp_boxes = detect_inspector_boxes(frame)
    ty1, ty2, tb_boxes = detect_toolbar_boxes(frame)
    return DetectedLayout(
        inspector_visible=len(insp_boxes) >= 2,
        inspector_boxes=insp_boxes,
        inspector_width=202 if len(insp_boxes) >= 2 else 0,
        toolbar_y1=ty1,
        toolbar_y2=ty2,
        toolbar_boxes=tb_boxes,
    )


def _ocr_box(
    frame: Frame,
    ocr: TesseractEngine,
    rect: Rect,
    whitelist: str,
    inset_x: int = 3,
    inset_top: int = 3,
    inset_bottom: int = 2,
    scale: int = 3,
) -> str:
    x1, y1, x2, y2 = rect
    ix1, iy1, ix2, iy2 = x1 + inset_x, y1 + inset_top, x2 - inset_x, y2 - inset_bottom
    if not frame.has_ink_in_rect(ix1, iy1, ix2, iy2, delta=30):
        return ""
    w, h, rgb = frame.crop_upscaled_rgb(ix1, iy1, ix2, iy2, scale=scale, pad=16, bilinear=True)
    text = ocr.read_rgb(rgb, w, h, psm=PSM_SINGLE_LINE, whitelist=whitelist)
    if not text:
        text = ocr.read_rgb(rgb, w, h, psm=PSM_SINGLE_WORD, whitelist=whitelist)
        if not text:
            wn, hn, rgbn = frame.crop_upscaled_rgb(ix1, iy1, ix2, iy2, scale=3, pad=16, bilinear=False)
            text = ocr.read_rgb(rgbn, wn, hn, psm=PSM_SINGLE_LINE, whitelist=whitelist)
    return text


def _normalize_toolbar_edit_rect(rect: Rect) -> Rect:
    """Toolbar pitch/cents boxes are 66x18 inside the 22px toolbar band; trim outer borders."""
    x1, y1, x2, y2 = rect
    return (x1, y1, min(x2, x1 + 65), min(y2, y1 + 17))


def _has_leading_minus_dash(frame: Frame, ix1: int, iy1: int, ix2: int, iy2: int) -> bool:
    """Detect Melodyne's 1-2px-tall horizontal '-' sign directly from pixels.

    Returns True ONLY when the leftmost ink cluster is a short horizontal dash (width 2..6px,
    height <= 2px strictly in the vertical middle), avoiding any false positive on '+' (7px tall)
    or digits '0'-'9' (7-8px tall).
    """
    h = iy2 - iy1
    if ix2 <= ix1 or h < 6:
        return False
    col_mins = [min(frame.gray_at(x, y) for y in range(iy1, iy2)) for x in range(ix1, ix2)]
    if not col_mins:
        return False
    bg = max(col_mins)
    thresh = bg - 30
    start = -1
    end = -1
    for i, mn in enumerate(col_mins):
        if mn < thresh:
            if start < 0:
                start = i
            end = i + 1
        elif start >= 0:
            break
    if start < 0:
        return False
    run_w = end - start
    if not (2 <= run_w <= 6):
        return False
    rows = [
        y - iy1
        for y in range(iy1, iy2)
        if min(frame.gray_at(ix1 + c, y) for c in range(start, end)) < thresh
    ]
    if not rows or len(rows) > 2:
        return False
    return min(rows) >= 2 and max(rows) <= h - 3


def _strip_trailing_unit_x(frame: Frame, ix1: int, iy1: int, ix2: int, iy2: int) -> Tuple[int, int]:
    """Trim trailing unit suffix ('ct', 'Hz', '%', 'dB') so Tesseract sees pure digits+sign.

    Eliminates '-1 ct' -> '-ct' and '-11 ct' -> '-1 ct' confusions caused by 'ct' adjacent to '1'.
    Never strips multi-selection dashes ('---') because dashes are only 1-2px tall.
    """
    if ix2 <= ix1 or iy2 <= iy1:
        return ix1, ix2
    col_mins = [min(frame.gray_at(x, y) for y in range(iy1, iy2)) for x in range(ix1, ix2)]
    if not col_mins:
        return ix1, ix2
    bg = max(col_mins)
    thresh = bg - 30
    runs: List[Tuple[int, int]] = []
    in_r = False
    rs = 0
    for i, mn in enumerate(col_mins):
        if mn < thresh and not in_r:
            in_r = True
            rs = i
        elif mn >= thresh and in_r:
            in_r = False
            runs.append((rs, i))
    if in_r:
        runs.append((rs, len(col_mins)))
    if len(runs) < 2:
        return ix1, ix2

    # Group runs separated by <= 1px into words ('dB', 'Hz', 'ct', '-41', '100.0')
    words: List[Tuple[int, int]] = []
    for a, b in runs:
        if words and (a - words[-1][1]) <= 1:
            words[-1] = (words[-1][0], b)
        else:
            words.append((a, b))
    if len(words) < 2:
        return ix1, ix2

    last_w = words[-1]
    prev_w = words[-2]
    wgap = last_w[0] - prev_w[1]
    ww = last_w[1] - last_w[0]
    wrows = [
        y
        for y in range(iy1, iy2)
        if min(frame.gray_at(ix1 + c, y) for c in range(last_w[0], last_w[1])) < thresh
    ]
    if wgap >= 2 and 6 <= ww <= 18 and len(wrows) >= 5:
        nx1 = max(ix1, ix1 + words[0][0] - 2)
        nx2 = min(ix2, ix1 + prev_w[1] + 2)
        if nx2 > nx1:
            return nx1, nx2
    return ix1, ix2


def _ocr_number_box(
    frame: Frame,
    ocr: TesseractEngine,
    rect: Rect,
    inset_x: int = 3,
    inset_top: int = 3,
    inset_bottom: int = 2,
    scale: int = 3,
) -> str:
    """OCR a numeric inspector box after stripping its trailing unit ('ct'/'Hz'/'%'/'dB')."""
    x1, y1, x2, y2 = rect
    ix1, iy1, ix2, iy2 = x1 + inset_x, y1 + inset_top, x2 - inset_x, y2 - inset_bottom
    if not frame.has_ink_in_rect(ix1, iy1, ix2, iy2, delta=30):
        return ""
    nx1, nx2 = _strip_trailing_unit_x(frame, ix1, iy1, ix2, iy2)
    w, h, rgb = frame.crop_upscaled_rgb(nx1, iy1, nx2, iy2, scale=scale, pad=16, bilinear=True)
    text = ocr.read_rgb(rgb, w, h, psm=PSM_SINGLE_LINE, whitelist=WHITELIST_NUMBER)
    if not text:
        text = ocr.read_rgb(rgb, w, h, psm=PSM_SINGLE_WORD, whitelist=WHITELIST_NUMBER)
        if not text:
            wn, hn, rgbn = frame.crop_upscaled_rgb(nx1, iy1, nx2, iy2, scale=3, pad=16, bilinear=False)
            text = ocr.read_rgb(rgbn, wn, hn, psm=PSM_SINGLE_LINE, whitelist=WHITELIST_NUMBER)
    return text


def get_cents_box(layout: DetectedLayout) -> Rect:
    """Return the clickable client rect of the Cents deviation field (Inspector or Toolbar)."""
    if layout.inspector_visible and len(layout.inspector_boxes) >= 2:
        return layout.inspector_boxes[1]
    edit_boxes = [b for b in layout.toolbar_boxes if b[0] >= 480]
    if len(edit_boxes) >= 2:
        return _normalize_toolbar_edit_rect(edit_boxes[1])
    return _normalize_toolbar_edit_rect((632, layout.toolbar_y1, 704, layout.toolbar_y2))


def read_note_fast(
    frame: Frame,
    ocr: TesseractEngine,
    layout: Optional[DetectedLayout] = None,
    notation: str = "latin",
) -> NoteSnapshot:
    """Fast ~12-18 ms read of pitch + cents (with acoustic Hz cross-check when Inspector is visible)."""
    lay = layout or detect_layout(frame)
    snap = NoteSnapshot()
    freq_box: Optional[Rect] = None

    if lay.inspector_visible and len(lay.inspector_boxes) >= 2:
        pitch_box = lay.inspector_boxes[0]
        cents_box = lay.inspector_boxes[1]
        if len(lay.inspector_boxes) >= 3:
            freq_box = lay.inspector_boxes[2]
        snap.source = "inspector"
    else:
        edit_boxes = [b for b in lay.toolbar_boxes if b[0] >= 480]
        if len(edit_boxes) >= 2:
            pitch_box = _normalize_toolbar_edit_rect(edit_boxes[0])
            cents_box = _normalize_toolbar_edit_rect(edit_boxes[1])
        else:
            pitch_box = _normalize_toolbar_edit_rect((552, lay.toolbar_y1, 624, lay.toolbar_y2))
            cents_box = _normalize_toolbar_edit_rect((632, lay.toolbar_y1, 704, lay.toolbar_y2))
        snap.source = "toolbar"

    raw_pitch = _ocr_box(frame, ocr, pitch_box, WHITELIST_NOTE)
    state, note = parse_note_name(raw_pitch)
    snap.state = state
    snap.pitch = note

    if state == "single":
        raw_cents = _ocr_number_box(frame, ocr, cents_box)
        snap.cents_raw = raw_cents
        snap.cents = parse_cents(raw_cents)

        # Pixel-level minus guard: catches tiny 1x3px '-' dropped before single digits (-9, -7, -5)
        if snap.cents is not None and snap.cents > 0 and "+" not in raw_cents:
            cx1, cy1, cx2, cy2 = cents_box
            if _has_leading_minus_dash(frame, cx1 + 3, cy1 + 3, cx2 - 3, cy2 - 2):
                snap.cents = -snap.cents

        # Acoustic cross-check via Hz -> verifies BOTH pitch AND cents (rescues missing -1 / +/-11 / flipped sign)!
        if freq_box is not None:
            raw_hz = _ocr_number_box(frame, ocr, freq_box)
            snap.freq_hz = parse_unit_value(raw_hz, "Hz")
            hz_val = parse_freq_hz(raw_hz)
            if hz_val is not None:
                c_hz = cents_from_freq(hz_val, reference_note=snap.pitch, raw_cents_hint=raw_cents)
                if snap.cents is None and c_hz is not None:
                    snap.cents = c_hz
                elif c_hz is not None and snap.cents is not None:
                    # Rescue collapsed +/-11 -> +/-1
                    if snap.cents in (-1, 1) and abs(c_hz - (11 if snap.cents > 0 else -11)) <= 2:
                        snap.cents = 11 if snap.cents > 0 else -11
                    # Rescue dropped minus sign (e.g. OCR '+9'/'9' while Hz is '-9' -> opposite sign, same magnitude)
                    elif (
                        snap.cents != 0
                        and (snap.cents > 0) != (c_hz > 0)
                        and abs(abs(c_hz) - abs(snap.cents)) <= 3
                        and abs(c_hz) >= 2
                    ):
                        snap.cents = -snap.cents

                if snap.cents is not None:
                    acoustic = note_from_freq_and_cents(
                        hz_val, snap.cents, raw_pitch_hint=raw_pitch, notation=notation
                    )
                    if acoustic:
                        snap.pitch = acoustic

    return snap


def read_inspector_full(
    frame: Frame,
    ocr: TesseractEngine,
    layout: Optional[DetectedLayout] = None,
    notation: str = "latin",
) -> NoteSnapshot:
    """Read all 9 numeric/musical fields from Melodyne's Left Note Inspector (~45 ms)."""
    lay = layout or detect_layout(frame)
    snap = read_note_fast(frame, ocr, lay, notation=notation)
    if not lay.inspector_visible or snap.state != "single":
        return snap

    boxes = lay.inspector_boxes
    if len(boxes) >= 3 and not snap.freq_hz:
        snap.freq_hz = parse_unit_value(_ocr_number_box(frame, ocr, boxes[2]), "Hz")
    if len(boxes) >= 4:
        snap.modulation = parse_unit_value(_ocr_number_box(frame, ocr, boxes[3]), "%")
    if len(boxes) >= 5:
        snap.drift = parse_unit_value(_ocr_number_box(frame, ocr, boxes[4]), "%")
    if len(boxes) >= 6:
        snap.formant = parse_unit_value(_ocr_number_box(frame, ocr, boxes[5]), "ct")
    if len(boxes) >= 7:
        snap.amplitude = parse_unit_value(_ocr_number_box(frame, ocr, boxes[6]), "dB")
    # box[7] is the Mute ('Anular nota') push button
    if len(boxes) >= 9:
        snap.attack_speed = parse_unit_value(_ocr_number_box(frame, ocr, boxes[8]), "%")
    if len(boxes) >= 10:
        snap.sibilance = parse_unit_value(_ocr_number_box(frame, ocr, boxes[9]), "%")
    return snap


def read_header(frame: Frame, ocr: TesseractEngine, layout: Optional[DetectedLayout] = None) -> HeaderSnapshot:
    """Read Key, Tempo, Algorithm, and Filename from Toolbar + Left Inspector."""
    lay = layout or detect_layout(frame)
    hdr = HeaderSnapshot()

    # Toolbar Key & Tempo (left-side boxes in x < 300)
    left_tb = [b for b in lay.toolbar_boxes if b[0] < 300]
    if len(left_tb) >= 2:
        key_box, tempo_box = left_tb[0], left_tb[1]
    else:
        key_box = (128, lay.toolbar_y1, 186, lay.toolbar_y2)
        tempo_box = (195, lay.toolbar_y1, 265, lay.toolbar_y2)

    # Trim left inner border+shadow (+5) and right dropdown divider+arrow (-15) on Tempo box
    tempo_trimmed = (
        tempo_box[0] + 5,
        tempo_box[1],
        max(tempo_box[0] + 24, tempo_box[2] - 15),
        tempo_box[3],
    )

    hdr.key = parse_key_text(_ocr_box(frame, ocr, key_box, WHITELIST_TEXT, inset_x=3, inset_top=3))
    hdr.tempo = parse_tempo_text(
        _ocr_box(frame, ocr, tempo_trimmed, WHITELIST_TEMPO, inset_x=0, inset_top=3, scale=3)
    )

    # Algorithm & File below the horizontal divider in the Left Inspector
    if lay.inspector_visible and len(lay.inspector_boxes) >= 10:
        y_base = lay.inspector_boxes[-1][3]
        file_box = (98, y_base + 12, 196, y_base + 32)
        algo_box = (98, y_base + 32, 196, y_base + 54)
        hdr.filename = _ocr_box(frame, ocr, file_box, WHITELIST_TEXT, inset_x=0, inset_top=0, inset_bottom=0)
        hdr.algorithm = parse_algorithm_text(
            _ocr_box(frame, ocr, algo_box, WHITELIST_TEXT, inset_x=0, inset_top=0, inset_bottom=0)
        )

    return hdr


def dump_debug_crops(frame: Frame, ocr: TesseractEngine, out_dir: str) -> Dict[str, str]:
    """Save cropped OCR inputs (matching live bilinear 3x pipeline) and return raw OCR strings."""
    import os
    from .win_capture import save_rgb_png

    os.makedirs(out_dir, exist_ok=True)
    lay = detect_layout(frame)
    results: Dict[str, str] = {}

    for idx, rect in enumerate(lay.inspector_boxes):
        name = INSPECTOR_BOX_NAMES[idx] if idx < len(INSPECTOR_BOX_NAMES) else f"box_{idx}"
        x1, y1, x2, y2 = rect
        ix1, iy1, ix2, iy2 = x1 + 3, y1 + 3, x2 - 3, y2 - 2
        if idx in (1, 2, 3, 4, 5, 6, 8, 9):
            nx1, nx2 = _strip_trailing_unit_x(frame, ix1, iy1, ix2, iy2)
            wl = WHITELIST_NUMBER
            w, h, rgb = frame.crop_upscaled_rgb(nx1, iy1, nx2, iy2, scale=3, pad=16, bilinear=True)
        else:
            wl = WHITELIST_NOTE if idx == 0 else WHITELIST_TEXT
            w, h, rgb = frame.crop_upscaled_rgb(ix1, iy1, ix2, iy2, scale=3, pad=16, bilinear=True)
        if w > 0 and h > 0:
            save_rgb_png(os.path.join(out_dir, f"insp_{idx}_{name}.png"), w, h, rgb)
            results[f"insp_{idx}_{name}"] = ocr.read_rgb(rgb, w, h, psm=PSM_SINGLE_LINE, whitelist=wl, use_cache=False)

    for idx, rect in enumerate(lay.toolbar_boxes):
        x1, y1, x2, y2 = rect
        if idx == 1:
            ix1, iy1, ix2, iy2 = x1 + 5, y1 + 3, max(x1 + 24, x2 - 15), y2 - 2
            wl = WHITELIST_TEMPO
        elif idx == 2:
            nx1, ny1, nx2, ny2 = _normalize_toolbar_edit_rect(rect)
            ix1, iy1, ix2, iy2 = nx1 + 3, ny1 + 3, nx2 - 3, ny2 - 2
            wl = WHITELIST_NOTE
        elif idx == 3:
            nx1, ny1, nx2, ny2 = _normalize_toolbar_edit_rect(rect)
            ix1, iy1, ix2, iy2 = nx1 + 3, ny1 + 3, nx2 - 3, ny2 - 2
            ix1, ix2 = _strip_trailing_unit_x(frame, ix1, iy1, ix2, iy2)
            wl = WHITELIST_NUMBER
        else:
            ix1, iy1, ix2, iy2 = x1 + 3, y1 + 3, x2 - 3, y2 - 2
            wl = WHITELIST_TEXT
        w, h, rgb = frame.crop_upscaled_rgb(ix1, iy1, ix2, iy2, scale=3, pad=16, bilinear=True)
        if w > 0 and h > 0:
            save_rgb_png(os.path.join(out_dir, f"toolbar_{idx}.png"), w, h, rgb)
            results[f"toolbar_{idx}"] = ocr.read_rgb(rgb, w, h, psm=PSM_SINGLE_LINE, whitelist=wl, use_cache=False)

    return results
