# -*- coding: utf-8 -*-
"""Reader for Celemony Melodyne's com.celemony.melodyne.plist.

Decodes Celemony's proprietary GNBKVAi compressed shortcut archive (GNShortCuts5)
so PitchCraft respects every user shortcut automatically and announces actions
in Spanish (or English).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import plistlib
import struct
import zlib
from typing import Dict, Optional, Tuple

# Melodyne GNEvent.keyFlags bitmask (verified on Melodyne 5.4.2)
FLAG_CTRL = 0x0002
FLAG_SHIFT = 0x0004
FLAG_ALT = 0x0008
FLAG_NUMPAD = 0x0020
FLAG_FKEY = 0x0080
FLAG_LEFT = 0x0100
FLAG_RIGHT = 0x0200
FLAG_UP = 0x0400
FLAG_DOWN = 0x0800
FLAG_BACKSPACE = 0x1000
FLAG_DELETE = 0x4000

# Human-friendly Spanish labels for key Melodyne commands
COMMAND_LABELS_ES: Dict[str, str] = {
    "handleSelectCombiTool": "Herramienta principal",
    "handleSelectPitchTool": "Herramienta de afinación",
    "handleSelectFormantTool": "Herramienta de formantes",
    "handleSelectAmplitudeTool": "Herramienta de amplitud",
    "handleSelectTimeTool": "Herramienta de tiempo",
    "handleSelectTimeSeparationTool": "Herramienta de separación de notas",
    "handleSelectToolClassMUSibilantBalanceTool": "Herramienta de balance de sibilantes",
    "handleLastTool": "Última herramienta",
    "handleSeparateNote": "Separar nota",
    "handleSeparateNotesAsTrills": "Separar como trinos",
    "handleMergeNote": "Unir notas",
    "handleCreateAttackItemAndSplit": "Dividir en ataque",
    "handleToggleDetectionEditor": "Modo de asignación de notas",
    "handleResetPitchCenter": "Centro de afinación reiniciado",
    "handleResetPitchModulation": "Modulación de afinación reiniciada",
    "handleResetPitchDrift": "Fluctuación de afinación reiniciada",
    "handleResetFormant": "Formantes reiniciados",
    "handleResetAmplitude": "Amplitud reiniciada",
    "handleResetTiming": "Tiempo reiniciado",
    "handleResetSibilants": "Sibilantes reiniciados",
    "handleResetAllElementChanges": "Todos los cambios de la nota reiniciados",
    "handleResetToSource": "Restaurado al audio original",
    "handleUndo": "Deshacer",
    "handleRedo": "Rehacer",
    "handleRedo2": "Rehacer",
    "handleSelectAll": "Todo seleccionado",
    "handleDelete": "Eliminado",
    "handleDelete2": "Eliminado",
}

# Commands after which we should re-read the note inspector automatically
REREAD_AFTER_COMMANDS = {
    "handleResetPitchCenter",
    "handleResetPitchModulation",
    "handleResetPitchDrift",
    "handleResetFormant",
    "handleResetAmplitude",
    "handleResetTiming",
    "handleResetSibilants",
    "handleResetAllElementChanges",
    "handleResetToSource",
    "handleSeparateNote",
    "handleSeparateNotesAsTrills",
    "handleMergeNote",
    "handleUndo",
    "handleRedo",
    "handleRedo2",
    "handleDelete",
    "handleDelete2",
    "handleSelectAll",
}


def default_plist_path() -> str:
    appdata = os.environ.get("APPDATA", "")
    return os.path.join(appdata, "Celemony Software GmbH", "com.celemony.melodyne.plist")


@dataclass
class MelodyneConfig:
    plist_path: str = ""
    version: str = ""
    notation: str = "latin"  # 'latin' or 'english'
    left_inspector_visible: bool = True
    plug_header_visible: bool = False
    # Map NVDA normalized gesture string (e.g. "kb:shift+f1") -> command name
    gesture_to_command: Dict[str, str] = field(default_factory=dict)
    # Map command name -> NVDA normalized gesture string
    command_to_gesture: Dict[str, str] = field(default_factory=dict)

    def label_for_command(self, cmd: str) -> str:
        if cmd in COMMAND_LABELS_ES:
            return COMMAND_LABELS_ES[cmd]
        if cmd.startswith("handle"):
            return cmd[6:]
        return cmd


def _decode_gnbkvai(blob: bytes) -> Dict[str, Tuple[int, str, str]]:
    """Decode Celemony GNBKVAi compressed archive into {command: (keyFlags, keyTitle, keySequence)}."""
    zpos = blob.find(b"\x78\x5e")
    if zpos < 0:
        zpos = blob.find(b"\x78\x9c")
    if zpos < 0:
        return {}
    dec = zlib.decompress(blob[zpos:])
    pos = 0

    n_strs, = struct.unpack_from("<I", dec, pos)
    pos += 4
    strs = []
    for _ in range(n_strs):
        ln, = struct.unpack_from("<I", dec, pos)
        pos += 4
        strs.append(dec[pos : pos + ln].decode("utf-8", "replace"))
        pos += ln

    n_cls, = struct.unpack_from("<I", dec, pos)
    pos += 4
    classes = []
    for _ in range(n_cls):
        ln, = struct.unpack_from("<I", dec, pos)
        pos += 4
        cname = dec[pos : pos + ln].decode("utf-8", "replace")
        pos += ln
        _ver, n_fields = struct.unpack_from("<II", dec, pos)
        pos += 8
        fields = []
        for _ in range(n_fields):
            key_idx, kind, typ, size = struct.unpack_from("<IIcI", dec, pos)
            pos += 13
            fields.append((strs[key_idx], kind, typ.decode("latin1"), size))
        classes.append((cname, fields))

    n_objs, = struct.unpack_from("<I", dec, pos)
    pos += 4
    obj_cls = struct.unpack_from(f"<{n_objs}I", dec, pos)
    pos += 4 * n_objs

    n_ids, = struct.unpack_from("<I", dec, pos)
    pos += 4
    obj_ids = struct.unpack_from(f"<{n_ids}I", dec, pos)
    pos += 4 * n_ids

    objs: Dict[int, dict] = {}
    for cid, oid in zip(obj_cls, obj_ids):
        cname, fields = classes[cid]
        total_len, = struct.unpack_from("<I", dec, pos)
        pos += 4
        end_pos = pos + total_len
        fixed_len, = struct.unpack_from("<I", dec, pos)
        pos += 4
        fpos = pos
        obj = {"_cls": cname}
        for fname, _kind, typ, _size in fields:
            if typ == "^":
                val, = struct.unpack_from("<q", dec, fpos)
                fpos += 8
            elif typ == "i":
                val, = struct.unpack_from("<i", dec, fpos)
                fpos += 4
            elif typ == "f":
                val, = struct.unpack_from("<f", dec, fpos)
                fpos += 4
            elif typ == "b":
                val, = struct.unpack_from("<B", dec, fpos)
                fpos += 1
            elif typ == "P":
                val = struct.unpack_from("<ff", dec, fpos)
                fpos += 8
            else:
                val = None
            obj[fname] = val
        pos += fixed_len
        rem = dec[pos:end_pos]
        if cname == "GNList" and len(rem) >= 24:
            cnt, = struct.unpack_from("<I", rem, 20)
            if 24 + cnt * 4 <= len(rem):
                obj["items"] = list(struct.unpack_from(f"<{cnt}I", rem, 24))
            else:
                obj["items"] = []
        elif cname == "GNString":
            if len(rem) >= 20:
                sln, = struct.unpack_from("<I", rem, 16)
                raw_s = rem[20 : 20 + sln]
                if obj.get("encoding") == 2:
                    obj["text"] = raw_s.decode("utf-16le", "replace").rstrip("\x00")
                else:
                    obj["text"] = raw_s.rstrip(b"\x00").decode("utf-8", "replace")
            else:
                obj["text"] = ""
        objs[oid] = obj
        pos = end_pos

    root = objs.get(0)
    if not root or root.get("_cls") != "GNDictionary":
        return {}
    keys = objs.get(root.get("keys", -1), {}).get("items", [])
    vals = objs.get(root.get("objects", -1), {}).get("items", [])
    if keys and objs.get(keys[0], {}).get("_cls") != "GNString":
        keys, vals = vals, keys

    result: Dict[str, Tuple[int, str, str]] = {}
    for k_id, v_id in zip(keys, vals):
        k_obj = objs.get(k_id)
        v_obj = objs.get(v_id)
        if not k_obj or not v_obj:
            continue
        cmd = k_obj.get("text", "")
        if not cmd:
            continue
        kt = objs.get(v_obj.get("keyTitle", -1), {}).get("text", "")
        ks = objs.get(v_obj.get("keySequence", -1), {}).get("text", "")
        result[cmd] = (int(v_obj.get("keyFlags", 0)), kt, ks)
    return result


def event_to_nvda_gesture(flags: int, title: str, seq: str = "") -> Optional[str]:
    """Convert a Melodyne GNEvent shortcut into an NVDA gesture identifier (e.g. 'kb:shift+f1')."""
    mods = []
    if flags & FLAG_CTRL:
        mods.append("control")
    if flags & FLAG_ALT:
        mods.append("alt")
    if flags & FLAG_SHIFT:
        mods.append("shift")

    key = None
    if flags & FLAG_FKEY and len(title) == 1:
        fnum = ord(title)
        if 1 <= fnum <= 24:
            key = f"f{fnum}"
    elif flags & FLAG_LEFT:
        key = "leftArrow"
    elif flags & FLAG_RIGHT:
        key = "rightArrow"
    elif flags & FLAG_UP:
        key = "upArrow"
    elif flags & FLAG_DOWN:
        key = "downArrow"
    elif flags & FLAG_BACKSPACE:
        key = "backspace"
    elif flags & FLAG_DELETE:
        key = "delete"
    elif flags & FLAG_NUMPAD:
        if title == "\r":
            key = "numpadEnter"
        elif title == "+":
            key = "numpadPlus"
        elif title == "-":
            key = "numpadMinus"
        elif len(title) == 1 and title.isdigit():
            key = f"numpad{title}"
    elif title == " ":
        key = "space"
    elif title == "\r":
        key = "enter"
    elif len(title) == 1 and title.isalnum():
        key = title.lower()
    elif len(seq) == 1 and seq.isalnum():
        key = seq.lower()

    if not key:
        return None
    parts = mods + [key]
    return "kb:" + "+".join(parts)


def load_melodyne_config(path: Optional[str] = None) -> MelodyneConfig:
    """Load Melodyne settings and active shortcuts from com.celemony.melodyne.plist."""
    plist_path = path or default_plist_path()
    cfg = MelodyneConfig(plist_path=plist_path)
    if not plist_path or not os.path.isfile(plist_path):
        return cfg

    try:
        with open(plist_path, "rb") as f:
            data = plistlib.load(f)
    except Exception:
        return cfg

    cfg.version = str(data.get("GNAlphaWarningKey", ""))
    pitch_sys = str(data.get("westernStandardDefaultPitchTitleSystemIdentifier", "latin")).lower()
    cfg.notation = "latin" if "latin" in pitch_sys else "english"
    cfg.left_inspector_visible = int(data.get("MDPrefsPlugLeftInspectorPosKey", 0)) >= 0
    cfg.plug_header_visible = bool(data.get("MDPrefsPlugHeaderVisibleKey", False))

    raw_sc = data.get("GNShortCuts5") or data.get("DefaultGNShortCuts5")
    if isinstance(raw_sc, (bytes, bytearray)):
        try:
            decoded = _decode_gnbkvai(bytes(raw_sc))
            for cmd, (flags, title, seq) in decoded.items():
                gest = event_to_nvda_gesture(flags, title, seq)
                if gest:
                    cfg.command_to_gesture[cmd] = gest
                    cfg.gesture_to_command[gest] = cmd
        except Exception:
            pass
    return cfg
