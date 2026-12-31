# -*- coding: utf-8 -*-
"""Build script for PitchCraft (.nvda-addon).

Packages addon/ + ONLY the exact minimal PE-imported DLLs of libtesseract-5.dll
and tessdata/eng.traineddata (stripping 35+ MB of unused ICU/Cairo/Pango/CLI bloat).
"""

from __future__ import annotations

import os
import struct
import sys
import zipfile
from typing import List, Set

ROOT = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.join(ROOT, "addon")
DIST_DIR = os.path.join(ROOT, "dist")
DEFAULT_TESS_SRC = os.path.abspath(os.path.join(ROOT, "..", "AccessSuite", "tesseract"))


def _pe_imports(path: str) -> List[str]:
    with open(path, "rb") as f:
        data = f.read()
    e_lfanew, = struct.unpack_from("<I", data, 0x3C)
    num_sec, = struct.unpack_from("<H", data, e_lfanew + 6)
    opt_sz, = struct.unpack_from("<H", data, e_lfanew + 20)
    opt_off = e_lfanew + 24
    magic, = struct.unpack_from("<H", data, opt_off)
    dd_off = opt_off + (112 if magic == 0x20B else 96)
    imp_rva, _imp_sz = struct.unpack_from("<II", data, dd_off + 8)
    if imp_rva == 0:
        return []
    sec_off = opt_off + opt_sz
    secs = []
    for i in range(num_sec):
        s = sec_off + i * 40
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", data, s + 8)
        secs.append((vaddr, max(vsize, rsize), rptr))

    def rva_to_off(rva: int):
        for va, vs, rp in secs:
            if va <= rva < va + vs:
                return rp + (rva - va)
        return None

    off = rva_to_off(imp_rva)
    dlls: List[str] = []
    while off is not None and off + 20 <= len(data):
        _ot, _ts, _fw, name_rva, first_thunk = struct.unpack_from("<IIIII", data, off)
        if name_rva == 0 and first_thunk == 0:
            break
        noff = rva_to_off(name_rva)
        if noff is not None:
            end = data.find(b"\x00", noff)
            dlls.append(data[noff:end].decode("ascii", "ignore"))
        off += 20
    return dlls


def collect_minimal_tesseract_files(tess_src: str) -> List[tuple[str, str]]:
    """Return [(abs_src, rel_inside_tesseract), ...] for minimal libtesseract-5 runtime."""
    avail = {f.lower(): f for f in os.listdir(tess_src) if f.lower().endswith(".dll")}
    if "libtesseract-5.dll" not in avail:
        raise FileNotFoundError(f"libtesseract-5.dll not found in {tess_src}")
    seen: Set[str] = set()
    queue = ["libtesseract-5.dll"]
    while queue:
        cur = queue.pop(0).lower()
        if cur in seen or cur not in avail:
            continue
        seen.add(cur)
        for dep in _pe_imports(os.path.join(tess_src, avail[cur])):
            dl = dep.lower()
            if dl in avail and dl not in seen:
                queue.append(avail[dl])

    files = [(os.path.join(tess_src, avail[s]), avail[s]) for s in sorted(seen)]
    eng_data = os.path.join(tess_src, "tessdata", "eng.traineddata")
    if not os.path.isfile(eng_data):
        raise FileNotFoundError(f"eng.traineddata not found in {tess_src}\\tessdata")
    files.append((eng_data, os.path.join("tessdata", "eng.traineddata")))
    return files


def read_manifest_meta() -> tuple[str, str]:
    name = "pitchCraft"
    version = "0.2.0"
    with open(os.path.join(ADDON_DIR, "manifest.ini"), "r", encoding="utf-8") as f:
        for line in f:
            if "=" in line:
                k, v = [p.strip() for p in line.split("=", 1)]
                if k == "name":
                    name = v.strip('"')
                elif k == "version":
                    version = v.strip('"')
    return name, version


def build(tess_src: str = DEFAULT_TESS_SRC) -> str:
    name, version = read_manifest_meta()
    os.makedirs(DIST_DIR, exist_ok=True)
    out_path = os.path.join(DIST_DIR, f"{name}-{version}.nvda-addon")

    tess_files = collect_minimal_tesseract_files(tess_src)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dirpath, dirnames, filenames in os.walk(ADDON_DIR):
            dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "tesseract")]
            for fn in sorted(filenames):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                abs_p = os.path.join(dirpath, fn)
                rel_p = os.path.relpath(abs_p, ADDON_DIR).replace("\\", "/")
                zf.write(abs_p, rel_p)

        for abs_src, rel_tess in tess_files:
            arcname = ("globalPlugins/pitchCraft/tesseract/" + rel_tess).replace("\\", "/")
            zf.write(abs_src, arcname)

    size_mb = os.path.getsize(out_path) / (1024 * 1024)
    print(f"Built {out_path} ({size_mb:.2f} MB, {len(tess_files)} Tesseract runtime files)")
    return out_path


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TESS_SRC
    build(src)
