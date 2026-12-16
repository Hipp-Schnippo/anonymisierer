"""Erzeugt die Dateien für das Projektwissen des claude.ai-Projekts "Antrags-Jury".

Aufruf: python3 jury-agent/projektwissen_erzeugen.py <zielordner>
"""
import pathlib
import re
import sys

QUELLE = pathlib.Path(__file__).resolve().parent
DATEIEN = {
    "SKILL.md": "jury-anleitung.md",
    "pruefkatalog.md": "pruefkatalog.md",
    "bewertungsbogen.md": "bewertungsbogen.md",
    "marktrecherche.md": "marktrecherche.md",
    "programme/exist-gruendungsstipendium.md": "exist-gruendungsstipendium.md",
    "programme/exist-forschungstransfer.md": "exist-forschungstransfer.md",
}


def umschreiben(text):
    text = re.sub(r"\A---\n.*?\n---\n+", "", text, flags=re.S)  # Skill-Kopf weg
    return text.replace("programme/", "")


def main(ziel):
    ziel = pathlib.Path(ziel)
    ziel.mkdir(parents=True, exist_ok=True)
    for quelle, name in DATEIEN.items():
        text = umschreiben((QUELLE / quelle).read_text(encoding="utf-8"))
        (ziel / name).write_text(text, encoding="utf-8")
        print(ziel / name)


if __name__ == "__main__":
    main(sys.argv[1])
