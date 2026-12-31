# -*- coding: utf-8 -*-
"""PitchCraft — NVDA 2026.1+ (x64) GlobalPlugin for Celemony Melodyne 5.

Architecture highlights:
- ZERO global gestures on GlobalPlugin: commands only exist on the MelodyneEditor
  overlay class when focus is actually inside Melodyne's GNEmbedded* window
  (or REAPER's reaperPluginHostWrapProc wrapping a GNEmbedded* child).
- No appModules/reaper.py file, so it never conflicts with OSARA or other REAPER add-ons.
- Asynchronous debounced worker thread for capture + libtesseract-5 OCR so NVDA's main
  thread and Focusrite/ASIO low-latency audio are never stalled.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional

try:
    import api
    import controlTypes
    import globalPluginHandler
    from logHandler import log
    from NVDAObjects.window import Window
    import queueHandler
    import scriptHandler
    import speech
    import ui
    _IN_NVDA = True
except ImportError:
    _IN_NVDA = False

from .diagnostics import save_diagnostic_report
from .inspector import detect_layout, get_cents_box, read_header, read_inspector_full, read_note_fast
from .ocr_engine import TesseractEngine
from .parsers import speakable_note
from .plist_reader import (
    MelodyneConfig,
    REREAD_AFTER_COMMANDS,
    load_melodyne_config,
)
from .win_capture import capture_window, edit_client_box_value, find_gn_child, is_window_valid

if _IN_NVDA:
    _BaseWindow = Window
    _BaseGlobalPlugin = globalPluginHandler.GlobalPlugin
else:
    _BaseWindow = object
    _BaseGlobalPlugin = object

    class _DummyScriptHandler:
        @staticmethod
        def script(**_kwargs):
            def _dec(fn):
                return fn
            return _dec

    scriptHandler = _DummyScriptHandler()

ADDON_CATEGORY = "PitchCraft"

# Automatic readout modes toggled with G / NVDA+Shift+G (2 clean modes)
MODE_AUTO = 0
MODE_SILENT = 1

_MODE_NAMES = {
    MODE_AUTO: "Lectura automática",
    MODE_SILENT: "Solo audio, lectura silenciosa",
}


class _MelodyneRuntime:
    """Shared lightweight singleton holding OCR engine, plist config, and worker thread."""

    def __init__(self) -> None:
        self.ocr = TesseractEngine()
        self.config: MelodyneConfig = load_melodyne_config()
        self.verbosity_mode: int = MODE_AUTO
        self._lock = threading.Lock()
        self._seq: int = 0
        self._timer: Optional[threading.Timer] = None
        self._closed: bool = False
        # Warm Tesseract off NVDA's main thread so first note read is instant (~8 ms)
        threading.Thread(target=self._warm_ocr, name="PitchCraftWarmOCR", daemon=True).start()

    def _warm_ocr(self) -> None:
        try:
            ok = self.ocr.ensure_ready()
            if not ok:
                log.warning(f"PitchCraft: OCR no disponible: {self.ocr.init_error}")
            else:
                log.info(f"PitchCraft: libtesseract-5 listo desde {self.ocr.tess_dir}")
        except Exception:
            log.exception("PitchCraft: error inicializando OCR")

    def reload_plist(self) -> None:
        self.config = load_melodyne_config()

    def next_seq(self) -> int:
        with self._lock:
            self._seq += 1
            return self._seq

    def is_latest(self, seq: int) -> bool:
        with self._lock:
            return (not self._closed) and (seq == self._seq)

    def schedule(self, delay_sec: float, fn: Callable[[int], None]) -> int:
        """Debounce rapid keystrokes so only the final step runs capture + OCR."""
        with self._lock:
            if self._closed:
                return -1
            if self._timer is not None:
                self._timer.cancel()
            self._seq += 1
            seq = self._seq
            timer = threading.Timer(delay_sec, self._run_task, args=(seq, fn))
            timer.daemon = True
            self._timer = timer
            timer.start()
            return seq

    def _run_task(self, seq: int, fn: Callable[[int], None]) -> None:
        if not self.is_latest(seq):
            return
        try:
            fn(seq)
        except Exception:
            log.exception("PitchCraft: error en tarea asincrona")

    def cancel_pending(self) -> None:
        with self._lock:
            self._seq += 1
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        self.ocr.close()


_RUNTIME: Optional[_MelodyneRuntime] = None


def _get_runtime() -> _MelodyneRuntime:
    global _RUNTIME
    if _RUNTIME is None:
        _RUNTIME = _MelodyneRuntime()
    return _RUNTIME


def _speak_threadsafe(text: str, cancel: bool = True) -> None:
    if not text:
        return

    def _do() -> None:
        if cancel:
            speech.cancelSpeech()
        ui.message(text)

    queueHandler.queueFunction(queueHandler.eventQueue, _do)


class MelodyneEditor(_BaseWindow):
    """NVDA Object Overlay active ONLY when focus is inside Melodyne's canvas."""

    def initOverlayClass(self) -> None:
        self._melodyne_hwnd: Optional[int] = find_gn_child(self.windowHandle)
        self._editing_text: bool = False
        self._internal_inject: bool = False

    def _target_hwnd(self) -> Optional[int]:
        if self._melodyne_hwnd and is_window_valid(self._melodyne_hwnd):
            return self._melodyne_hwnd
        self._melodyne_hwnd = find_gn_child(self.windowHandle)
        return self._melodyne_hwnd

    def _still_focused(self) -> bool:
        try:
            focus = api.getFocusObject()
            if focus is None:
                return False
            return focus.windowHandle == self.windowHandle or focus.windowHandle == self._target_hwnd()
        except Exception:
            return False

    def event_gainFocus(self) -> None:
        self._editing_text = False
        super().event_gainFocus()
        rt = _get_runtime()
        if rt.verbosity_mode == MODE_SILENT:
            _speak_threadsafe("Melodyne", cancel=True)
            return
        hwnd = self._target_hwnd()
        if not hwnd:
            _speak_threadsafe("Melodyne", cancel=True)
            return

        def _announce(seq: int) -> None:
            frame = capture_window(hwnd)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if frame is None:
                _speak_threadsafe("Melodyne", cancel=True)
                return
            snap = read_note_fast(frame, rt.ocr, notation=rt.config.notation)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if snap.state == "single" and snap.pitch:
                _speak_threadsafe(f"Melodyne, {snap.format_short()}", cancel=True)
            elif snap.state == "multi":
                _speak_threadsafe("Melodyne, varias notas", cancel=True)
            else:
                _speak_threadsafe("Melodyne", cancel=True)

        rt.schedule(0.06, _announce)

    def event_loseFocus(self) -> None:
        if self._internal_inject:
            super().event_loseFocus()
            return
        self._editing_text = False
        _get_runtime().cancel_pending()
        super().event_loseFocus()

    def _schedule_note_read(self, delay_sec: float = 0.065, prefix: str = "", force: bool = False) -> None:
        rt = _get_runtime()
        if not force and rt.verbosity_mode == MODE_SILENT:
            if prefix:
                _speak_threadsafe(prefix, cancel=True)
            return
        hwnd = self._target_hwnd()
        if not hwnd:
            if prefix:
                _speak_threadsafe(prefix, cancel=True)
            return

        def _task(seq: int) -> None:
            frame = capture_window(hwnd)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if frame is None:
                if prefix:
                    _speak_threadsafe(prefix, cancel=True)
                return
            layout = detect_layout(frame)
            snap = read_note_fast(frame, rt.ocr, layout, notation=rt.config.notation)
            msg = snap.format_short()
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if prefix:
                msg = f"{prefix}, {msg}" if msg else prefix
            _speak_threadsafe(msg, cancel=True)

        rt.schedule(delay_sec, _task)

    def _forward_and_read(self, gesture, delay_sec: float = 0.065, prefix: str = "") -> None:
        # Guard hasattr('send') for compatibility with add-ons like clipspeak that forward focus obj
        if hasattr(gesture, "send"):
            gesture.send()
        self._schedule_note_read(delay_sec=delay_sec, prefix=prefix)

    # --- Navigation & Editing (pass straight to Melodyne + read result) ---

    @scriptHandler.script(
        description="Navegar o extender selección en Melodyne y leer nota automáticamente",
        category=ADDON_CATEGORY,
        gestures=[
            "kb:leftArrow",
            "kb:rightArrow",
            "kb:upArrow",
            "kb:downArrow",
            "kb:shift+leftArrow",
            "kb:shift+rightArrow",
            "kb:shift+upArrow",
            "kb:shift+downArrow",
        ],
    )
    def script_navigateNote(self, gesture) -> None:
        if self._editing_text:
            gesture.send()
            return
        self._forward_and_read(gesture, delay_sec=0.065)

    @scriptHandler.script(
        description="Ajustar afinación o tiempo de la nota y leer el nuevo valor",
        category=ADDON_CATEGORY,
        gestures=[
            "kb:control+upArrow",
            "kb:control+downArrow",
            "kb:control+alt+upArrow",
            "kb:control+alt+downArrow",
            "kb:control+leftArrow",
            "kb:control+rightArrow",
            "kb:control+alt+leftArrow",
            "kb:control+alt+rightArrow",
        ],
    )
    def script_editNote(self, gesture) -> None:
        if self._editing_text:
            gesture.send()
            return
        self._forward_and_read(gesture, delay_sec=0.085)

    @scriptHandler.script(
        description="Deshacer en Melodyne y releer la nota",
        category=ADDON_CATEGORY,
        gestures=["kb:control+z"],
    )
    def script_undo(self, gesture) -> None:
        if self._editing_text:
            if hasattr(gesture, "send"):
                gesture.send()
            return
        self._forward_and_read(gesture, delay_sec=0.11, prefix="Deshacer")

    @scriptHandler.script(
        description="Rehacer en Melodyne y releer la nota",
        category=ADDON_CATEGORY,
        gestures=["kb:control+shift+z", "kb:control+y"],
    )
    def script_redo(self, gesture) -> None:
        if self._editing_text:
            if hasattr(gesture, "send"):
                gesture.send()
            return
        self._forward_and_read(gesture, delay_sec=0.11, prefix="Rehacer")

    @scriptHandler.script(
        description="Seleccionar todas las notas en Melodyne y anunciar estado",
        category=ADDON_CATEGORY,
        gestures=["kb:control+a"],
    )
    def script_selectAll(self, gesture) -> None:
        if self._editing_text:
            if hasattr(gesture, "send"):
                gesture.send()
            return
        self._forward_and_read(gesture, delay_sec=0.09, prefix="Todo seleccionado")

    @scriptHandler.script(
        description="Eliminar nota seleccionada en Melodyne y anunciar estado",
        category=ADDON_CATEGORY,
        gestures=["kb:delete", "kb:backspace"],
    )
    def script_deleteNote(self, gesture) -> None:
        if self._editing_text:
            if hasattr(gesture, "send"):
                gesture.send()
            return
        self._forward_and_read(gesture, delay_sec=0.09, prefix="Eliminado")

    @scriptHandler.script(
        description="Cambiar herramienta o ejecutar acción de Melodyne respetando tu configuración",
        category=ADDON_CATEGORY,
        gestures=[
            "kb:f1",
            "kb:f2",
            "kb:f3",
            "kb:f4",
            "kb:f5",
            "kb:f6",
            "kb:b",
            "kb:s",
            "kb:shift+s",
            "kb:m",
            "kb:shift+f1",
            "kb:shift+f2",
            "kb:control+shift+f2",
            "kb:shift+f3",
            "kb:shift+f4",
            "kb:shift+f5",
            "kb:shift+f6",
            "kb:shift+backspace",
            "kb:control+shift+backspace",
        ],
    )
    def script_melodyneAction(self, gesture) -> None:
        if self._editing_text:
            gesture.send()
            return
        gesture.send()
        rt = _get_runtime()
        # Look up the active Melodyne command from the user's com.celemony.melodyne.plist
        cmd = None
        for gid in gesture.identifiers:
            if gid in rt.config.gesture_to_command:
                cmd = rt.config.gesture_to_command[gid]
                break
        if not cmd:
            return
        label = rt.config.label_for_command(cmd)
        if cmd in REREAD_AFTER_COMMANDS:
            self._schedule_note_read(delay_sec=0.11, prefix=label)
        else:
            _speak_threadsafe(label, cancel=True)

    @scriptHandler.script(
        description="Enter en Melodyne (edición de texto o confirmación)",
        category=ADDON_CATEGORY,
        gestures=["kb:enter"],
    )
    def script_enter(self, gesture) -> None:
        if self._internal_inject:
            if hasattr(gesture, "send"):
                gesture.send()
            return
        if hasattr(gesture, "send"):
            gesture.send()
        if self._editing_text:
            self._editing_text = False
            self._schedule_note_read(delay_sec=0.10)
        else:
            # Melodyne binds Enter to handleStartEditing; keep single-letter queries safe
            self._editing_text = True

    @scriptHandler.script(
        description="Escape en Melodyne (sale de modo edición si estaba activo)",
        category=ADDON_CATEGORY,
        gestures=["kb:escape"],
    )
    def script_escape(self, gesture) -> None:
        was_editing = self._editing_text
        self._editing_text = False
        gesture.send()
        if was_editing:
            self._schedule_note_read(delay_sec=0.08)

    # --- Query, Quick-Tune & Diagnostics Commands (PitchCraft) ---

    @scriptHandler.script(
        description="Afinar la nota (o selección) al valor afinado más cercano (0 cents)",
        category=ADDON_CATEGORY,
        gestures=["kb:a", "kb:NVDA+shift+a"],
    )
    def script_snapPitchZero(self, gesture) -> None:
        if self._editing_text and getattr(gesture, "mainKeyName", "") == "a" and not getattr(gesture, "modifierNames", None):
            if hasattr(gesture, "send"):
                gesture.send()
            return
        rt = _get_runtime()
        hwnd = self._target_hwnd()
        if not hwnd:
            ui.message("No se encontró la ventana de Melodyne")
            return

        def _task(seq: int) -> None:
            frame = capture_window(hwnd)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if frame is None:
                _speak_threadsafe("No se pudo capturar Melodyne", cancel=True)
                return
            layout = detect_layout(frame)
            before = read_note_fast(frame, rt.ocr, layout, notation=rt.config.notation)
            if before.state == "empty":
                _speak_threadsafe("Sin selección", cancel=True)
                return
            if before.state == "single" and before.cents == 0 and before.pitch:
                _speak_threadsafe(f"{speakable_note(before.pitch)}, ya está afinada", cancel=True)
                return

            cbox = get_cents_box(layout)
            cx = (cbox[0] + cbox[2]) // 2
            cy = (cbox[1] + cbox[3]) // 2

            self._internal_inject = True
            try:
                ok = edit_client_box_value(hwnd, cx, cy, "0")
                time.sleep(0.12)
            finally:
                self._internal_inject = False

            if not ok:
                _speak_threadsafe("No se pudo afinar la nota", cancel=True)
                return

            if not rt.is_latest(seq):
                return
            after_frame = capture_window(hwnd)
            if after_frame is None:
                _speak_threadsafe("Afinada", cancel=True)
                return
            after = read_note_fast(after_frame, rt.ocr, notation=rt.config.notation)
            if not rt.is_latest(seq):
                return
            if after.state == "multi":
                _speak_threadsafe("Notas afinadas a 0 cents", cancel=True)
            elif after.state == "single" and after.pitch:
                _speak_threadsafe(after.format_short(), cancel=True)
            else:
                _speak_threadsafe("Afinada", cancel=True)

        rt.schedule(0.01, _task)

    @scriptHandler.script(
        description="Leer nota y desviación actual en Melodyne",
        category=ADDON_CATEGORY,
        gestures=["kb:r", "kb:NVDA+shift+r"],
    )
    def script_readNote(self, gesture) -> None:
        if self._editing_text and gesture.mainKeyName == "r" and not gesture.modifierNames:
            gesture.send()
            return
        self._schedule_note_read(delay_sec=0.01, force=True)

    @scriptHandler.script(
        description="Leer el Inspector de Nota completo (todos los parámetros)",
        category=ADDON_CATEGORY,
        gestures=["kb:i", "kb:NVDA+shift+i"],
    )
    def script_readInspectorFull(self, gesture) -> None:
        if self._editing_text and gesture.mainKeyName == "i" and not gesture.modifierNames:
            gesture.send()
            return
        rt = _get_runtime()
        hwnd = self._target_hwnd()
        if not hwnd:
            ui.message("No se encontró la ventana de Melodyne")
            return

        def _task(seq: int) -> None:
            frame = capture_window(hwnd)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if frame is None:
                _speak_threadsafe("No se pudo capturar Melodyne", cancel=True)
                return
            snap = read_inspector_full(frame, rt.ocr, notation=rt.config.notation)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            _speak_threadsafe(snap.format_inspector(), cancel=True)

        rt.schedule(0.01, _task)

    @scriptHandler.script(
        description="Leer encabezado de Melodyne (tonalidad, tempo, algoritmo y archivo)",
        category=ADDON_CATEGORY,
        gestures=["kb:h", "kb:NVDA+shift+h"],
    )
    def script_readHeader(self, gesture) -> None:
        if self._editing_text and gesture.mainKeyName == "h" and not gesture.modifierNames:
            gesture.send()
            return
        rt = _get_runtime()
        hwnd = self._target_hwnd()
        if not hwnd:
            ui.message("No se encontró la ventana de Melodyne")
            return

        def _task(seq: int) -> None:
            frame = capture_window(hwnd)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            if frame is None:
                _speak_threadsafe("No se pudo capturar Melodyne", cancel=True)
                return
            hdr = read_header(frame, rt.ocr)
            if not rt.is_latest(seq) or not self._still_focused():
                return
            _speak_threadsafe(hdr.format_speech(), cancel=True)

        rt.schedule(0.01, _task)

    @scriptHandler.script(
        description="Alternar modo de lectura automática (Lectura automática o Solo audio)",
        category=ADDON_CATEGORY,
        gestures=["kb:g", "kb:NVDA+shift+g"],
    )
    def script_cycleVerbosity(self, gesture) -> None:
        if self._editing_text and gesture.mainKeyName == "g" and not gesture.modifierNames:
            gesture.send()
            return
        rt = _get_runtime()
        rt.verbosity_mode = (rt.verbosity_mode + 1) % 2
        _speak_threadsafe(_MODE_NAMES[rt.verbosity_mode], cancel=True)

    @scriptHandler.script(
        description="Guardar reporte de diagnóstico de PitchCraft en el Escritorio",
        category=ADDON_CATEGORY,
        gestures=["kb:NVDA+shift+d"],
    )
    def script_saveDiagnostic(self, gesture) -> None:
        rt = _get_runtime()
        hwnd = self._target_hwnd()
        if not hwnd:
            ui.message("No se encontró la ventana de Melodyne para diagnóstico")
            return
        _speak_threadsafe("Guardando diagnóstico de Melodyne...", cancel=True)

        def _task(_seq: int) -> None:
            out_dir = save_diagnostic_report(hwnd, rt.ocr, rt.config)

            def _finish() -> None:
                try:
                    api.copyToClip(out_dir)
                except Exception:
                    pass
                ui.message(f"Diagnóstico guardado y ruta copiada al portapapeles: {out_dir}")

            queueHandler.queueFunction(queueHandler.eventQueue, _finish)

        rt.schedule(0.01, _task)


class GlobalPlugin(_BaseGlobalPlugin):
    """Attaches MelodyneEditor ONLY to Melodyne windows; zero global gestures."""

    def __init__(self) -> None:
        super().__init__()
        # Lazily create runtime on load so OCR warms up cleanly in background
        _get_runtime()

    def chooseNVDAObjectOverlayClasses(self, obj, clsList) -> None:
        # Fast exit: skip outer ROLE_WINDOW wrappers and non-Melodyne controls
        if obj.role == controlTypes.Role.WINDOW:
            return
        cls = getattr(obj, "windowClassName", "") or ""
        if not cls:
            return
        if cls.startswith("GNEmbedded"):
            clsList.insert(0, MelodyneEditor)
            return
        if cls == "reaperPluginHostWrapProc":
            if find_gn_child(obj.windowHandle) is not None:
                clsList.insert(0, MelodyneEditor)
            return

    def terminate(self) -> None:
        global _RUNTIME
        if _RUNTIME is not None:
            _RUNTIME.close()
            _RUNTIME = None
        super().terminate()
