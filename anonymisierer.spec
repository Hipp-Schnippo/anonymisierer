# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller-Konfiguration fuer den Dokument-Anonymisierer (uebernommen aus
Maggys maggy.spec, auf die vier Pakete des Anonymisierers reduziert).

Gebaut wird auf GitHub (.github/workflows/exe-bauen.yml) unter Windows.
Ergebnis: Ordner dist\\Anonymisierer mit Anonymisierer.exe; die Kolleginnen
brauchen kein Python.

Ordner-Modus statt Einzeldatei: Eine Einzeldatei-exe entpackt sich bei jedem
Start in den Temp-Ordner. Auf verwalteten Rechnern ist das oft per Richtlinie
(AppLocker) untersagt ("Could not create temporary environment").

collect_all: customtkinter braucht seine Theme-Dateien als echte Dateien,
PyMuPDF und lxml native Bibliotheken. Die automatische Analyse findet das
nicht vollstaendig.
"""

import glob
import importlib.util
import os

from PyInstaller.utils.hooks import collect_all

PFLICHT = ["customtkinter", "pymupdf", "lxml", "requests"]

for paket in PFLICHT:
    if importlib.util.find_spec(paket) is None:
        raise SystemExit(f"FEHLER: Pflichtpaket '{paket}' ist nicht installiert -- Build abgebrochen.")


def _brauchbar(modulname):
    """Kommandozeilen- und Testteile der Pakete nicht mitnehmen."""
    return "._cli" not in modulname and ".tests" not in modulname and ".test." not in modulname


datas, binaries, hiddenimports = [], [], []
for paket in PFLICHT:
    d, b, h = collect_all(paket, filter_submodules=_brauchbar)
    datas += d
    binaries += b
    hiddenimports += h

# Programmsymbol (sucht ressource() in _internal)
datas += [(os.path.join(SPECPATH, "anonymisierer.ico"), ".")]

# Eigene Module: alles im Wurzelordner, damit ein neues Modul nie unbemerkt fehlt.
_haupt = "anonymisierer_gui"
hiddenimports += [
    name for name in (os.path.splitext(os.path.basename(f))[0]
                      for f in glob.glob(os.path.join(SPECPATH, "*.py")))
    if name != _haupt
]

a = Analysis(
    ["anonymisierer_gui.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "numpy", "pandas", "scipy", "PIL.ImageQt", "PyQt5", "PySide2",
              "tkinter.test", "test", "IPython", "jupyter", "notebook", "pytest", "cv2"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Anonymisierer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX aus: loest haeufig Virenwarnungen aus
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(SPECPATH, "anonymisierer.ico"),
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Anonymisierer",
)
