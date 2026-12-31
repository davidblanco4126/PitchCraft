# -*- coding: utf-8 -*-
"""Bilingual (Spanish/English) musical parsers and speech formatters for Melodyne 5."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Optional

# MIDI pitch-class (0=C .. 11=B) tables for exact acoustic Hz+cents verification
_LATIN_SHARPS = ("Do", "Do#", "Re", "Re#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si")
_LATIN_FLATS = ("Do", "Reb", "Re", "Mib", "Mi", "Fa", "Solb", "Sol", "Lab", "La", "Sib", "Si")
_EN_SHARPS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_EN_FLATS = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

_LATIN_NOTE_RE = re.compile(
    r"^\s*(Do|Re|Mi|Fa|Sol|La|Si)\s*([#b]?)\s*(-?\d)\s*$",
    re.IGNORECASE,
)
_ENGLISH_NOTE_RE = re.compile(
    r"^\s*([A-G])\s*([#b]?)\s*(-?\d)\s*$",
    re.IGNORECASE,
)
# Repair common OCR misreads of Latin note names / sharp glyph '#' -> '4','F','t','+'
_LATIN_GLITCH_RE = re.compile(
    r"^\s*(Do|Re|Mi|Fa|Sol|Sal|S0l|La|Si|S1)\s*([#b4Ft+])?\s+(-?\d)\s*$",
    re.IGNORECASE,
)
_DASHES_RE = re.compile(r"^[\s\-\u2013\u2014_.]+$")
_NUM_RE = re.compile(r"([+\-]?\d+(?:[.,]\d+)?)")

_LATIN_CANON = {
    "do": "Do",
    "re": "Re",
    "mi": "Mi",
    "fa": "Fa",
    "sol": "Sol",
    "la": "La",
    "si": "Si",
}

_ALGO_FIXES = {
    "melodico": "Melódico",
    "melodic": "Melódico",
    "polifonico sostenido": "Polifónico sostenido",
    "polifonico decaimiento": "Polifónico decaimiento",
    "polifonico": "Polifónico",
    "polyphonic sustain": "Polifónico sostenido",
    "polyphonic decay": "Polifónico decaimiento",
    "percusivo": "Percusivo",
    "percussive": "Percusivo",
    "universal": "Universal",
}


def speakable_note(note: str) -> str:
    """Turn canonical note ('Sol# 3', 'Sib 3', 'C#4') into natural Spanish speech."""
    if not note:
        return ""
    m = _LATIN_NOTE_RE.match(note)
    if m:
        root = _LATIN_CANON[m.group(1).lower()]
        acc = m.group(2)
        octv = m.group(3)
        if acc == "#":
            return f"{root} sostenido {octv}"
        if acc == "b":
            return f"{root} bemol {octv}"
        return f"{root} {octv}"
    m_en = _ENGLISH_NOTE_RE.match(note)
    if m_en:
        root = m_en.group(1).upper()
        acc = m_en.group(2)
        octv = m_en.group(3)
        if acc == "#":
            return f"{root} sostenido {octv}"
        if acc == "b":
            return f"{root} bemol {octv}"
        return f"{root} {octv}"
    return note


def parse_freq_hz(raw: str) -> Optional[float]:
    """Extract numeric frequency in Hz (e.g. '202.4 Hz' -> 202.4)."""
    t = (raw or "").strip()
    if not t or is_multi_selection_text(t):
        return None
    m = _NUM_RE.search(t)
    if not m:
        return None
    try:
        val = float(m.group(1).replace(",", "."))
        if 15.0 <= val <= 16000.0:
            return val
    except ValueError:
        pass
    return None


def note_to_midi(note: str) -> Optional[int]:
    """Convert canonical Latin or English note ('Sol# 3', 'Sib 3', 'C#4') to MIDI note number."""
    if not note:
        return None
    m = _LATIN_NOTE_RE.match(note)
    if m:
        root = _LATIN_CANON[m.group(1).lower()]
        acc = m.group(2)
        octv = int(m.group(3))
        base_pc = {"Do": 0, "Re": 2, "Mi": 4, "Fa": 5, "Sol": 7, "La": 9, "Si": 11}[root]
        pc = base_pc + (1 if acc == "#" else (-1 if acc == "b" else 0))
        midi = (octv + 1) * 12 + pc
        return midi if 0 <= midi <= 127 else None
    m_en = _ENGLISH_NOTE_RE.match(note)
    if m_en:
        root = m_en.group(1).upper()
        acc = m_en.group(2)
        octv = int(m_en.group(3))
        base_pc = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[root]
        pc = base_pc + (1 if acc == "#" else (-1 if acc == "b" else 0))
        midi = (octv + 1) * 12 + pc
        return midi if 0 <= midi <= 127 else None
    return None


def cents_from_freq(freq_hz: float, reference_note: str = "", raw_cents_hint: str = "") -> Optional[int]:
    """Compute exact cents deviation (-50..+50) from Melodyne's Hz readout.

    If reference_note is given and matches freq_hz within +/-55 cents, anchors to that note
    (preserving +/-50 boundary); otherwise anchors to nearest semitone.
    """
    if freq_hz <= 0:
        return None
    exact_midi = 69.0 + 12.0 * math.log2(freq_hz / 440.0)
    ref_midi = note_to_midi(reference_note) if reference_note else None
    if ref_midi is not None and abs(exact_midi - ref_midi) <= 0.55:
        c = int(round((exact_midi - ref_midi) * 100.0))
    else:
        c = int(round((exact_midi - round(exact_midi)) * 100.0))
    if not (-50 <= c <= 50):
        return None
    if c == 0 and raw_cents_hint:
        if "-" in raw_cents_hint and "+" not in raw_cents_hint:
            return -1
        if "+" in raw_cents_hint and "-" not in raw_cents_hint:
            return 1
    return c


def note_from_freq_and_cents(
    freq_hz: float,
    cents: int,
    raw_pitch_hint: str = "",
    notation: str = "latin",
) -> Optional[str]:
    """Compute exact musical note from Melodyne's Hz + cents readout.

    Uses raw_pitch_hint to preserve enharmonic spelling (e.g. 'Sol#' vs 'Lab').
    """
    if freq_hz <= 0:
        return None
    exact_midi = 69.0 + 12.0 * math.log2(freq_hz / 440.0) - (cents / 100.0)
    midi = int(round(exact_midi))
    # Sanity check: reject if OCR misread Hz wildly (> 25 cents off an integer semitone)
    if abs(exact_midi - midi) > 0.25 or not (0 <= midi <= 127):
        return None

    pc = midi % 12
    octave = (midi // 12) - 1
    sharps = _LATIN_SHARPS if notation == "latin" else _EN_SHARPS
    flats = _LATIN_FLATS if notation == "latin" else _EN_FLATS
    sharp_name = sharps[pc]
    flat_name = flats[pc]

    if sharp_name == flat_name:
        chosen = sharp_name
    else:
        hint = (raw_pitch_hint or "").strip().lower()
        # Decide enharmonic spelling from OCR hint: e.g. 'sib' -> flat, 'sal4'/'dof' -> sharp
        if "b" in hint and "#" not in hint:
            chosen = flat_name
        elif any(ch in hint for ch in ("#", "4", "f", "t", "+")):
            chosen = sharp_name
        elif hint.startswith(flat_name[:2].lower()):
            chosen = flat_name
        elif hint.startswith(sharp_name[:2].lower()):
            chosen = sharp_name
        else:
            # Default: flats for Bb/Eb, sharps for F#/C#/G#
            chosen = flat_name if pc in (3, 10) else sharp_name

    return f"{chosen} {octave}" if notation == "latin" else f"{chosen}{octave}"


@dataclass
class NoteSnapshot:
    """Structured readout of a Melodyne note (fast or full inspector)."""

    state: str = "empty"  # 'single', 'multi', 'empty'
    pitch: str = ""
    cents: Optional[int] = None
    cents_raw: str = ""
    freq_hz: str = ""
    modulation: str = ""
    drift: str = ""
    formant: str = ""
    amplitude: str = ""
    attack_speed: str = ""
    sibilance: str = ""
    source: str = ""  # 'inspector' or 'toolbar'

    def format_short(self) -> str:
        if self.state == "multi":
            return "Varias notas"
        if self.state == "empty" or not self.pitch:
            return "Sin selección"
        spoken = speakable_note(self.pitch)
        if self.cents is None:
            return spoken
        if self.cents == 0:
            return f"{spoken}, afinada"
        sign = "+" if self.cents > 0 else ""
        return f"{spoken}, {sign}{self.cents}"

    def format_full_step(self) -> str:
        """Compact multi-parameter readout for verbose arrow stepping."""
        base = self.format_short()
        if self.state != "single":
            return base
        extras = []
        if self.formant and not self.formant.startswith("0 "):
            extras.append(f"formante {self.formant}")
        if self.amplitude and not self.amplitude.startswith("0.00"):
            extras.append(f"amplitud {self.amplitude}")
        if self.modulation and self.modulation != "100.0 %":
            extras.append(f"modulación {self.modulation}")
        if self.drift and self.drift != "100.0 %":
            extras.append(f"fluctuación {self.drift}")
        if self.sibilance and not self.sibilance.startswith("0"):
            extras.append(f"sibilancia {self.sibilance}")
        if extras:
            return base + ", " + ", ".join(extras)
        return base

    def format_inspector(self) -> str:
        """Full Inspector readout (all parameters of the selected note)."""
        if self.state == "multi":
            return "Varias notas seleccionadas"
        if self.state == "empty":
            return "Sin nota seleccionada"
        parts = []
        if self.pitch:
            parts.append(f"Afinación: {speakable_note(self.pitch)}")
        if self.cents is not None:
            if self.cents == 0:
                parts.append("Desviación: 0 cents, afinada")
            else:
                sign = "+" if self.cents > 0 else ""
                parts.append(f"Desviación: {sign}{self.cents} cents")
        if self.freq_hz:
            parts.append(f"Frecuencia: {self.freq_hz}")
        if self.modulation:
            parts.append(f"Modulación: {self.modulation}")
        if self.drift:
            parts.append(f"Fluctuación: {self.drift}")
        if self.formant:
            parts.append(f"Formantes: {self.formant}")
        if self.amplitude:
            parts.append(f"Amplitud: {self.amplitude}")
        if self.attack_speed:
            parts.append(f"Velocidad de ataque: {self.attack_speed}")
        if self.sibilance:
            parts.append(f"Sibilancia: {self.sibilance}")
        return ". ".join(parts) if parts else "No se pudo leer el inspector"


@dataclass
class HeaderSnapshot:
    key: str = ""
    tempo: str = ""
    algorithm: str = ""
    filename: str = ""

    def format_speech(self) -> str:
        parts = []
        if self.key:
            parts.append(f"Tonalidad: {self.key}")
        if self.tempo:
            parts.append(f"Tempo: {self.tempo}")
        if self.algorithm:
            parts.append(f"Algoritmo: {self.algorithm}")
        if self.filename:
            parts.append(f"Archivo: {self.filename}")
        return ". ".join(parts) if parts else "No se pudo leer el encabezado"


def is_multi_selection_text(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    # Melodyne shows "---" or "--" when multiple notes with differing values are selected
    return bool(_DASHES_RE.match(t)) and ("-" in t or "\u2013" in t or "\u2014" in t)


def parse_note_name(raw: str) -> tuple[str, str]:
    """Parse note OCR text. Returns (state, canonical_note) where state in ('single', 'multi', 'empty')."""
    t = (raw or "").strip()
    if not t:
        return "empty", ""
    if is_multi_selection_text(t):
        return "multi", ""

    # Common OCR glitch cleanup for Latin/English notes
    cleaned = t.replace("|", "l").replace("0o", "Do").replace("S1", "Si")
    m = _LATIN_NOTE_RE.match(cleaned)
    if m:
        root = _LATIN_CANON[m.group(1).lower()]
        acc = m.group(2)
        octave = m.group(3)
        return "single", f"{root}{acc} {octave}"

    mg = _LATIN_GLITCH_RE.match(cleaned)
    if mg:
        raw_root = mg.group(1).lower()
        if raw_root in ("sal", "s0l"):
            root = "Sol"
        elif raw_root == "s1":
            root = "Si"
        else:
            root = _LATIN_CANON[raw_root]
        acc_raw = mg.group(2) or ""
        acc = "b" if acc_raw == "b" else ("#" if acc_raw else "")
        return "single", f"{root}{acc} {mg.group(3)}"

    m = _ENGLISH_NOTE_RE.match(cleaned)
    if m:
        root = m.group(1).upper()
        acc = m.group(2)
        octave = m.group(3)
        return "single", f"{root}{acc}{octave}"

    # Fallback: search note token inside noisy string
    m_inner = re.search(r"(Do|Re|Mi|Fa|Sol|La|Si)\s*([#b]?)\s*(-?\d)", cleaned, re.IGNORECASE)
    if m_inner:
        root = _LATIN_CANON[m_inner.group(1).lower()]
        return "single", f"{root}{m_inner.group(2)} {m_inner.group(3)}"
    m_inner_en = re.search(r"\b([A-G])\s*([#b]?)\s*(-?\d)\b", cleaned)
    if m_inner_en:
        return "single", f"{m_inner_en.group(1)}{m_inner_en.group(2)}{m_inner_en.group(3)}"

    return "single", t


def parse_cents(raw: str) -> Optional[int]:
    """Parse pitch deviation cents (e.g. '-41 ct', '0 ct', '+12 ct')."""
    t = (raw or "").strip()
    if not t or is_multi_selection_text(t):
        return None
    # Guard against 'Oct' / 'O ct' OCR glitch if whitelist wasn't numeric-only
    low = t.lower().replace(" ", "")
    if low in ("oct", "0ct", "0"):
        return 0
    m = _NUM_RE.search(t)
    if not m:
        return None
    try:
        val = int(round(float(m.group(1).replace(",", "."))))
        if -100 <= val <= 100:
            return val
    except ValueError:
        pass
    return None


def parse_unit_value(raw: str, unit: str) -> str:
    """Parse a numeric inspector value with unit ('Hz', '%', 'ct', 'dB')."""
    t = (raw or "").strip()
    if not t:
        return ""
    if is_multi_selection_text(t):
        return "varios"
    if unit == "ct" and t.lower().replace(" ", "") in ("oct", "0ct"):
        return "0 ct"
    m = _NUM_RE.search(t)
    if not m:
        return t
    num = m.group(1).replace(",", ".")
    return f"{num} {unit}"


def parse_key_text(raw: str) -> str:
    t = (raw or "").strip()
    if not t:
        return ""
    t = re.sub(r"\s+", " ", t)
    # Strip stray border glyphs at ends
    t = t.strip("/|\\[]()")
    # Fix common Spanish OCR minor typos
    t = re.sub(r"\bMayar\b", "Mayor", t)
    return t


def parse_tempo_text(raw: str) -> str:
    t = (raw or "").strip()
    if not t:
        return ""
    t = t.lstrip("/|\\ ").rstrip("/|\\ ")
    t = re.sub(r"\s+", " ", t)
    return t


def parse_algorithm_text(raw: str) -> str:
    t = (raw or "").strip().strip("/|\\")
    if not t:
        return ""
    low = t.lower()
    for key, canon in _ALGO_FIXES.items():
        if key in low:
            return canon
    # Accent-tolerant prefix matching for Spanish Melodyne algorithms under eng.traineddata
    if low.startswith("mel") and "dic" in low:
        return "Melódico"
    if "polif" in low or "polyph" in low:
        if "sost" in low or "sustain" in low:
            return "Polifónico sostenido"
        if "dec" in low:
            return "Polifónico decaimiento"
        return "Polifónico"
    if "percus" in low:
        return "Percusivo"
    if "univ" in low:
        return "Universal"
    return t
