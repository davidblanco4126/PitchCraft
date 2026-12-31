# PitchCraft (Complemento NVDA 2026.1+ x64)

Accesibilidad nativa, rápida y autónoma para **Celemony Melodyne 5 (VST3/ARA2 en REAPER y otros DAWs)** diseñada para productores musicales ciegos que usan **NVDA**.

## Características actuales (v0.2.1 — Base Fase 1 consolidada)
- **100% autónomo dentro de NVDA:** sin puente Lua en REAPER, sin `.exe` externo y sin conflictos con OSARA ni con `appModules/reaper.py`.
- **Afinación rápida en una tecla (`A` / `NVDA+Shift+A`):** lleva la nota (o selección múltiple) instantáneamente a `0 ct` (semitono afinado más cercano) en un solo paso deshacible con `Ctrl+Z`.
- **Cero disparos fuera de Melodyne:** el `GlobalPlugin` no registra gestos globales; los comandos viven exclusivamente en el overlay de la ventana `GNEmbedded*` de Melodyne.
- **Captura rápida y amigable con ASIO de baja latencia:** `BitBlt` (~8–15 ms) con fallback automático a `PrintWindow`, escalado bilineal 3x y `libtesseract-5` en proceso vía `ctypes` (~13–17 ms por lectura de nota) sin `subprocess` ni OpenCV/SciPy.
- **Validación acústica matemática (Hz + cents):** cruza la frecuencia en Hz con los cents y los píxeles del signo menos para evitar falsas lecturas de notas (`Sol#`/`Do#`/`Do`) y signos negativos (`-1`, `-5`, `-7`, `-9`, `-11`, `+11`).
- **Bilingüe Español / Inglés:** soporte nativo de notación latina (`Do, Re, Mi, Fa, Sol, La, Si, Sib`) e inglesa (`C, D, E, F, G, A, B, Bb`), tonalidades (`Si Menor`, `Fa Mayor`) y algoritmos (`Melódico`).
- **Auto-detección del Inspector izquierdo de Nota:** lee los 9 parámetros numéricos/musicales de la nota seleccionada sin cambiar de herramienta (con respaldo automático al toolbar si el inspector está oculto).
- **Respeto automático a tus atajos de Melodyne:** decodifica `com.celemony.melodyne.plist` (`GNShortCuts5`) para no pisar tus teclas y confirmar verbalmente tus acciones (incluyendo compatibilidad con complementos como `clipspeak` en `Ctrl+Z` / `Ctrl+A` / `Ctrl+Y`).
- **Diagnóstico integrado (`NVDA+Shift+D`):** guarda captura, recortes y salida cruda del OCR en tu Escritorio real y copia la ruta al portapapeles.

## Compilar el `.nvda-addon`
```powershell
python build_addon.py
```
Genera `dist/pitchCraft-0.2.0.nvda-addon` empaquetando el subset mínimo de DLLs x64 de Tesseract 5 (~13 MB comprimido).

## Pruebas automatizadas
```powershell
python tests/test_phase1_offline.py
```
