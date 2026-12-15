# Dokument-Anonymisierer

Bereitet Dokumente (PDF, Word, Excel) lokal für eine KI im Internet vor: Namen,
Firmen, Adressen, Kontaktdaten, Bank- und Registerdaten werden durch
Platzhalter wie `[PERSON_1]` ersetzt. Die Antwort der KI wird anschließend
auf demselben Rechner zurückübersetzt. Die Zuordnung (der „Schlüssel“)
verlässt den Rechner nie.

Für Gründungs- und Förderanträge (EXIST, Gründungsstipendium SH) schützt er
auf Wunsch auch die Geschäftsidee: Die Stellen, die verraten, wie die Lösung
funktioniert, werden durch eine allgemeine Beschreibung ersetzt
(`[IDEE_1: tragbares Messgerät für Sportler]`). Markt, Zielgruppe,
Wettbewerber und Geschäftsmodell bleiben lesbar, damit eine KI den Antrag
trotzdem bewerten kann.

- Läuft komplett lokal. Namen findet ein lokales Sprachmodell in
  [LM Studio](https://lmstudio.ai) (Standard: `google/gemma-3n-e4b`, wird
  beim Start automatisch geladen, bei Bedarf nach Rückfrage heruntergeladen).
- Fertige Windows-exe, kein Python nötig.
- Herkunft: Teil von Maggy, dem IPR-Werkzeug des Technologietransfers der
  CAU Kiel (dort „Vertrags-Anonymisierer“).

## Für Nutzerinnen

1. LM Studio installieren und einmal starten.
2. Unter **Releases** die neueste `Anonymisierer-<Version>.zip` laden,
   entpacken und `Einrichten.bat` doppelklicken.
3. Verknüpfung „Dokument-Anonymisierer“ auf dem Desktop starten.

Kurzanleitung: [ANLEITUNG.txt](ANLEITUNG.txt). Bedienung im Programm unter
„Hilfe“.

## Für die Entwicklung

```
pip install -r requirements-dev.txt
python anonymisierer_gui.py        # Programm
python -m pytest                   # Tests
python -m pyflakes *.py tests/*.py
```

Die exe baut GitHub Actions unter Windows (`.github/workflows/`) und prüft
sie mit dem eingebauten Selbsttest. Ein veröffentlichtes Release bekommt die
zip automatisch angehängt. Technik und Entscheidungen:
[docs/technik.md](docs/technik.md).

## Lizenz und Entstehung

GNU Affero General Public License v3.0 (siehe [LICENSE](LICENSE)), passend zu
PyMuPDF, das in der exe enthalten ist. Der Code wurde überwiegend mit Claude
(KI von Anthropic) erstellt und vor der Übernahme geprüft.
