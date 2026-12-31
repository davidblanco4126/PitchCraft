# -*- coding: utf-8 -*-
"""Offline unit & real-capture integration tests for PitchCraft (Phase 1 / v0.2.0)."""

from __future__ import annotations

import os
import sys
import time

# Allow importing pitchCraft package directly without NVDA running
ADDON_PKG_PARENT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "addon", "globalPlugins"))
sys.path.insert(0, ADDON_PKG_PARENT)

from pitchCraft.parsers import (  # noqa: E402
    NoteSnapshot,
    cents_from_freq,
    parse_algorithm_text,
    parse_cents,
    parse_key_text,
    parse_note_name,
    parse_tempo_text,
    parse_unit_value,
)
from pitchCraft.plist_reader import load_melodyne_config  # noqa: E402
from pitchCraft.win_capture import Frame, _INPUT  # noqa: E402
from pitchCraft.ocr_engine import TesseractEngine  # noqa: E402
from pitchCraft.inspector import (  # noqa: E402
    DetectedLayout,
    _has_leading_minus_dash,
    _ocr_number_box,
    detect_layout,
    get_cents_box,
    read_header,
    read_inspector_full,
    read_note_fast,
)


def test_parsers() -> None:
    assert parse_note_name("Sib 3") == ("single", "Sib 3")
    assert parse_note_name("Sib3") == ("single", "Sib 3")
    assert parse_note_name("Fa#4") == ("single", "Fa# 4")
    assert parse_note_name("C#4") == ("single", "C#4")
    assert parse_note_name("---") == ("multi", "")
    assert parse_note_name("") == ("empty", "")

    assert parse_cents("-41 ct") == -41
    assert parse_cents("+12 ct") == 12
    assert parse_cents("0 ct") == 0
    assert parse_cents("Oct") == 0
    assert parse_cents("---") is None

    assert parse_unit_value("227.6 Hz", "Hz") == "227.6 Hz"
    assert parse_unit_value("100.0 %", "%") == "100.0 %"
    assert parse_unit_value("0.00 dB", "dB") == "0.00 dB"
    assert parse_unit_value("0%", "%") == "0 %"

    assert parse_key_text("Fa Mayar") == "Fa Mayor"
    assert parse_tempo_text("/ 120 (185)") == "120 (185)"
    assert parse_algorithm_text("Melodico") == "Melódico"

    snap = NoteSnapshot(state="single", pitch="Sib 3", cents=0)
    assert snap.format_short() == "Si bemol 3, afinada", snap.format_short()
    snap2 = NoteSnapshot(state="single", pitch="Sib 3", cents=-41)
    assert snap2.format_short() == "Si bemol 3, -41", snap2.format_short()
    snap_sharp = NoteSnapshot(state="single", pitch="Sol# 3", cents=-21)
    assert snap_sharp.format_short() == "Sol sostenido 3, -21", snap_sharp.format_short()
    snap3 = NoteSnapshot(state="multi")
    assert snap3.format_short() == "Varias notas"
    assert parse_note_name("Sal4 3") == ("single", "Sol# 3")
    assert cents_from_freq(207.5, "Sol# 3") == -1
    assert cents_from_freq(206.3, "Sol# 3") == -11
    assert cents_from_freq(209.0, "Sol# 3") == 11
    assert cents_from_freq(209.6, "Sol# 3") == 16
    assert cents_from_freq(227.6, "Sib 3") == -41
    import ctypes
    assert ctypes.sizeof(_INPUT) == 40, f"Unexpected x64 INPUT struct size: {ctypes.sizeof(_INPUT)}"
    assert parse_note_name("DoF 3") == ("single", "Do# 3")
    assert parse_note_name("Sal 3") == ("single", "Sol 3")
    print("[PASS] test_parsers")


def test_plist_reader() -> None:
    sample_plist = r"C:\Users\david\.gemini\antigravity\brain\1b7d5355-5bb7-47df-be29-359ec70de181\.user_uploaded\media_1798658452254_6140fce8.plist"
    if not os.path.isfile(sample_plist):
        print("[SKIP] test_plist_reader (sample plist not found)")
        return
    cfg = load_melodyne_config(sample_plist)
    assert cfg.version == "5.4.2.006", cfg.version
    assert cfg.notation == "latin", cfg.notation
    assert cfg.left_inspector_visible is True
    assert len(cfg.command_to_gesture) >= 60, len(cfg.command_to_gesture)
    assert cfg.gesture_to_command.get("kb:f1") == "handleSelectCombiTool"
    assert cfg.gesture_to_command.get("kb:f6") == "handleSelectTimeSeparationTool"
    assert cfg.gesture_to_command.get("kb:b") == "handleSelectToolClassMUSibilantBalanceTool"
    assert cfg.gesture_to_command.get("kb:s") == "handleSeparateNote"
    assert cfg.gesture_to_command.get("kb:m") == "handleMergeNote"
    assert cfg.gesture_to_command.get("kb:shift+f1") == "handleResetPitchCenter"
    print(f"[PASS] test_plist_reader (version={cfg.version}, shortcuts={len(cfg.command_to_gesture)})")


def test_real_capture_ocr() -> None:
    sample_png = r"C:\Users\david\.gemini\antigravity\brain\1b7d5355-5bb7-47df-be29-359ec70de181\scratch\phase0_captures\cand0_GNEmbedded000000001BC1D820_bitblt.png"
    if not os.path.isfile(sample_png):
        print("[SKIP] test_real_capture_ocr (Phase 0 PNG not found)")
        return

    frame = Frame.from_png(sample_png)
    layout = detect_layout(frame)
    print(f"  Layout: inspector_visible={layout.inspector_visible}, insp_boxes={len(layout.inspector_boxes)}, tb_boxes={layout.toolbar_boxes}")
    assert layout.inspector_visible and len(layout.inspector_boxes) == 10

    ocr = TesseractEngine()
    assert ocr.ensure_ready(), f"OCR failed to initialize: {ocr.init_error}"
    try:
        t0 = time.perf_counter()
        fast = read_note_fast(frame, ocr, layout)
        t_fast = (time.perf_counter() - t0) * 1000.0
        print(f"  Fast note ({t_fast:.1f} ms): {fast.format_short()!r} (source={fast.source})")
        assert fast.state == "single"
        assert fast.pitch == "Sib 3", fast.pitch
        assert fast.cents == -41, fast.cents

        ocr.clear_cache()
        t0 = time.perf_counter()
        full = read_inspector_full(frame, ocr, layout)
        t_full = (time.perf_counter() - t0) * 1000.0
        print(f"  Full inspector ({t_full:.1f} ms): {full.format_inspector()!r}")
        assert full.pitch == "Sib 3"
        assert full.cents == -41
        assert full.modulation == "100.0 %", full.modulation
        assert full.drift == "100.0 %", full.drift
        assert full.formant == "0 ct", full.formant
        assert full.amplitude == "0.00 dB", full.amplitude
        assert full.attack_speed == "0.0 %", full.attack_speed
        assert full.sibilance == "0 %", full.sibilance

        t0 = time.perf_counter()
        hdr = read_header(frame, ocr, layout)
        t_hdr = (time.perf_counter() - t0) * 1000.0
        print(f"  Header ({t_hdr:.1f} ms): {hdr.format_speech()!r}")
        assert hdr.key == "Fa Mayor", hdr.key
        assert "120" in hdr.tempo and "185" in hdr.tempo, hdr.tempo
        assert hdr.algorithm == "Melódico", hdr.algorithm

        # Also test David's real diagnostic capture (Sol# 3, -44 ct, 202.4 Hz, Si Menor, Tempo 88)
        diag_png = r"C:\Users\david\melodyne-access-diag-20261230-172350\melodyne_window.png"
        if os.path.isfile(diag_png):
            dframe = Frame.from_png(diag_png)
            dlayout = detect_layout(dframe)
            t0 = time.perf_counter()
            dfast = read_note_fast(dframe, ocr, dlayout, notation="latin")
            t_df = (time.perf_counter() - t0) * 1000.0
            dhdr = read_header(dframe, ocr, dlayout)
            print(f"  Diag capture ({t_df:.1f} ms): {dfast.format_short()!r} | header={dhdr.format_speech()!r}")
            assert dfast.pitch == "Sol# 3", dfast.pitch
            assert dfast.cents == -44, dfast.cents
            assert dfast.format_short() == "Sol sostenido 3, -44", dfast.format_short()
            assert dhdr.key == "Si Menor", dhdr.key
            assert dhdr.tempo == "88", dhdr.tempo
            assert dhdr.algorithm == "Melódico", dhdr.algorithm

        # Also test David's 2nd & 3rd diagnostic captures (archived in scratch/phase0_captures)
        scratch_dir = os.path.dirname(sample_png)
        diag2_png = os.path.join(scratch_dir, "diag2_do3.png")
        if os.path.isfile(diag2_png):
            d2frame = Frame.from_png(diag2_png)
            d2layout = detect_layout(d2frame)
            t0 = time.perf_counter()
            d2fast = read_note_fast(d2frame, ocr, d2layout, notation="latin")
            t_d2 = (time.perf_counter() - t0) * 1000.0
            d2full = read_inspector_full(d2frame, ocr, d2layout, notation="latin")
            print(f"  Diag2 capture ({t_d2:.1f} ms): {d2fast.format_short()!r} | hz={d2full.freq_hz!r}")
            assert d2fast.pitch == "Do 3", d2fast.pitch
            assert d2fast.cents == 0, d2fast.cents
            assert d2fast.format_short() == "Do 3, afinada", d2fast.format_short()
            assert d2full.freq_hz == "130.8 Hz", d2full.freq_hz

        diag3_png = os.path.join(scratch_dir, "diag3_sols3_p16.png")
        if os.path.isfile(diag3_png):
            d3frame = Frame.from_png(diag3_png)
            d3layout = detect_layout(d3frame)
            t0 = time.perf_counter()
            d3fast = read_note_fast(d3frame, ocr, d3layout, notation="latin")
            t_d3 = (time.perf_counter() - t0) * 1000.0
            d3hdr = read_header(d3frame, ocr, d3layout)
            print(f"  Diag3 capture ({t_d3:.1f} ms): {d3fast.format_short()!r} | hz={d3fast.freq_hz!r}")
            assert d3fast.pitch == "Sol# 3", d3fast.pitch
            assert d3fast.cents == 16, d3fast.cents
            assert d3fast.freq_hz == "209.6 Hz", d3fast.freq_hz
            assert d3hdr.key == "Si Menor" and d3hdr.tempo == "88", d3hdr

            # Real-glyph synthetic regression test for -1, +1, -11, +11 ct!
            def _cols(fr, bx, c1, c2):
                x1, y1, x2, y2 = bx
                h = (y2 - 2) - (y1 + 3)
                return [[fr.gray_at(x, y1 + 3 + r) for r in range(h)] for x in range(x1 + c1, x1 + c2)]

            p0_b = layout.inspector_boxes[1]
            d3_b = d3layout.inspector_boxes[1]
            g_minus = _cols(frame, p0_b, 23, 27)
            g_plus = _cols(d3frame, d3_b, 21, 28)
            g_1 = _cols(d3frame, d3_b, 29, 35)
            g_ct = _cols(d3frame, d3_b, 44, 53)
            bg_c = [d3frame.gray_at(d3_b[0] + 6, d3_b[1] + 3 + r) for r in range(12)]
            for exp_c, glist in [
                (-1, [g_minus, [bg_c], g_1, [bg_c] * 3, g_ct]),
                (1, [g_plus, [bg_c], g_1, [bg_c] * 3, g_ct]),
                (-11, [g_minus, [bg_c], g_1, g_1, [bg_c] * 3, g_ct]),
                (11, [g_plus, [bg_c], g_1, g_1, [bg_c] * 3, g_ct]),
            ]:
                cols = [bg_c] * 18
                for g in glist:
                    cols.extend(g)
                while len(cols) < 65:
                    cols.append(bg_c)
                buf = bytearray()
                for r in range(12):
                    for c in range(len(cols)):
                        v = cols[c][r]
                        buf.extend((v, v, v))
                syn = Frame(width=len(cols), height=12, rgb=bytes(buf))
                raw_c = _ocr_number_box(syn, ocr, (0, 0, len(cols), 12), inset_x=0, inset_top=0, inset_bottom=0)
                got_c = parse_cents(raw_c)
                assert got_c == exp_c, f"Expected {exp_c}, got {got_c} (raw={raw_c!r})"
                # Verify pixel minus-dash detector: True for negative, False for positive!
                has_dash = _has_leading_minus_dash(syn, 0, 0, len(cols), 12)
                assert has_dash == (exp_c < 0), f"Minus dash mismatch for {exp_c}: got {has_dash}"
            print("  [PASS] Real-glyph synthetic cents (-1, +1, -11, +11 ct) + minus-dash detector")

        diag4_png = os.path.join(scratch_dir, "diag4_sols3_m41.png")
        if os.path.isfile(diag4_png):
            d4frame = Frame.from_png(diag4_png)
            d4layout = detect_layout(d4frame)
            d4fast = read_note_fast(d4frame, ocr, d4layout, notation="latin")
            assert d4fast.format_short() == "Sol sostenido 3, -41", d4fast
            assert d4fast.freq_hz == "202.8 Hz", d4fast.freq_hz
            # Also verify Toolbar fallback (when Left Inspector is hidden!)
            tb_only_layout = DetectedLayout(
                inspector_visible=False,
                inspector_boxes=[],
                inspector_width=0,
                toolbar_y1=d4layout.toolbar_y1,
                toolbar_y2=d4layout.toolbar_y2,
                toolbar_boxes=d4layout.toolbar_boxes,
            )
            tb_fast = read_note_fast(d4frame, ocr, tb_only_layout, notation="latin")
            print(f"  Diag4 toolbar fallback: {tb_fast.format_short()!r} (source={tb_fast.source})")
            assert tb_fast.source == "toolbar"
            assert tb_fast.format_short() == "Sol sostenido 3, -41", tb_fast
            assert get_cents_box(d4layout) == d4layout.inspector_boxes[1]
            assert get_cents_box(tb_only_layout)[0] == 632

        print("[PASS] test_real_capture_ocr")
    finally:
        ocr.close()


if __name__ == "__main__":
    test_parsers()
    test_plist_reader()
    test_real_capture_ocr()
    print("\nALL PHASE 1 TESTS PASSED!")
