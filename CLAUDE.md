# Dokument-Anonymisierer — Hinweise für die Entwicklung

Lokales Werkzeug der CAU Kiel: Dokumente (PDF, Word) für eine externe KI
pseudonymisieren und die Antwort zurückübersetzen. Technik und
Entscheidungen: `docs/technik.md`. Herkunft: `AHansenCAU/maggy`.

- **Alles läuft lokal.** Kein Dokumenttext verlässt den Rechner, auch nicht
  an eine Cloud-KI. Jede Anfrage ans Modell über `lm_studio` (Adressprüfung,
  kein Proxy). Hinaus geht höchstens der Modellname beim Herunterladen.
- **Keine echten Dokumente, Namen oder Daten ins Repo**, auch nicht in Tests
  oder Commit-Nachrichten. Nur erfundene Daten.
- **Das Modell findet nur, der Code ersetzt.** Ersetzen und Zurückübersetzen
  bleiben deterministisch.
- **Ohne Python nutzbar:** Auslieferung als exe (Ordner-Modus) über GitHub
  Actions; Selbsttest muss grün sein. Neue Pakete in `anonymisierer.spec`
  (PFLICHT) und `requirements-exe.txt` eintragen.
- **Einfach bleiben:** Bedienung durch nicht-technische Kolleginnen, nur
  Open-Source, keine Zusatzkosten.
- `except Exception as e` + verzögertes `lambda`: erst `meldung = str(e)`
  binden. `pyflakes` muss sauber bleiben.
- Unter Linux nicht Prüfbares (echtes LM Studio, `Einrichten.bat`,
  Bedienung der exe) im Commit als „ungetestet: …“ markieren.
- **Neue exe für Henrik:** `VERSION` in `anonymisierer_gui.py` erhöhen und auf
  `main` pushen. `release.yml` baut dann die exe und veröffentlicht sie als
  Release `v<VERSION>` (Download unter Releases).
- `jury-agent/`: Anweisungen für eine externe KI, die **anonymisierte**
  Anträge wie eine Jury prüft (Claude-Skill). Kein Teil der exe, kein Code;
  Programmkriterien mit Quelle, Vermutungen als „Annahme“ markieren.
