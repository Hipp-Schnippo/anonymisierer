# -*- coding: utf-8 -*-
"""
lm_studio.py

Anbindung an LM Studio (lokale KI). Uebernommen aus Maggy
(maggy/kern/llm.py) und auf den Dokument-Anonymisierer zugeschnitten.

Ziel: Die Nutzerin muss nur LM Studio installiert haben. Alles andere
erledigt `stelle_bereit()`:

1. Server erreichbar? Wenn nicht: `lms server start` (LM Studios eigene
   Kommandozeile, liegt nach dem ersten Start von LM Studio bereit).
2. Modell heruntergeladen? Wenn nicht und die Nutzerin zustimmt:
   herunterladen (`POST /api/v1/models/download`), sonst klare Meldung.
3. Modell geladen? Wenn nicht: laden, mit fester Kontextlaenge.

Das Programm ruft `stelle_bereit()` schon beim Start im Hintergrund auf,
damit das Modell (Standard: google/gemma-3n-e4b) bereitsteht, wenn das
erste Dokument geprueft wird.

Warum nicht einfach das automatische Laden bei der ersten Anfrage (JIT)?
Dann sieht die Nutzerin nur eine haengende Anfrage, waehrend das Modell
laedt, und die Kontextlaenge bestimmt LM Studio.

Schnittstellen:
- Native REST-API ab LM Studio 0.4: GET /api/v1/models (heruntergeladene
  Modelle mit `loaded_instances`), POST /api/v1/models/load,
  POST /api/v1/models/download, GET /api/v1/models/download/status/<job>.
- Aeltere Versionen: OpenAI-kompatibles GET /v1/models, Laden ueber
  `lms load`.

Nur lokale Adressen: Jede Stelle, die Text an das Modell schickt, ruft
vorher `pruefe_adresse()` auf (auch `stelle_bereit()` selbst). Erlaubt ist
ohne Rueckfrage nur DIESER Rechner. Jede andere Adresse muss die Nutzerin
einmal ausdruecklich bestaetigen (`gib_frei()`, gespeichert als
`lm_studio_freigabe`). Ein Tippfehler in der Einstellung soll nicht reichen,
damit Dokumenttext an einen fremden Server geht.
"""

import os
import re
import shutil
import subprocess
import sys
import threading
import time

STANDARD_URL = "http://localhost:1234/v1/chat/completions"
# Wird beim Start automatisch geladen (schnell, gute Qualitaet fuer
# Deutsch). Kann in der Seitenleiste geaendert werden.
STANDARD_MODELL = "google/gemma-3n-e4b"
# Token. Ein Abschnitt hat hoechstens 4000 Zeichen (~1200 Token), dazu
# Anweisung und Antwort (max. 1500 Token): 8192 reicht mit Reserve und
# braucht weniger Arbeitsspeicher als ein groesseres Fenster.
STANDARD_KONTEXT = 8192

LADE_TIMEOUT = 300      # ein grosses Modell von einer langsamen Platte
DOWNLOAD_ABFRAGE = 2    # Sekunden zwischen zwei Fragen nach dem Download-Stand
START_WARTEZEIT = 30    # Sekunden, die nach `lms server start` gewartet wird


class LmStudioFehler(RuntimeError):
    """Fehler mit einer Meldung in einfacher Sprache fuer die Oberflaeche."""


def basis_url(url):
    """'http://localhost:1234/v1/chat/completions' -> 'http://localhost:1234'.
    Akzeptiert auch eine blosse Basisadresse oder '.../v1'."""
    url = (url or STANDARD_URL).strip().rstrip("/")
    if "://" not in url:
        url = "http://" + url
    url = re.sub(r"/api/v\d+(/.*)?$", "", url)
    url = re.sub(r"/v1(/chat/completions|/completions|/models)?$", "", url)
    return url


def ist_dieser_rechner(basis):
    host = re.sub(r"^\w+://", "", basis).split("/")[0].rsplit(":", 1)[0].strip("[]").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


# Basisadressen, die die Nutzerin ausdruecklich bestaetigt hat (siehe Kopf).
_freigegeben = set()


def gib_frei(url):
    """Erlaubt Anfragen an diese (nicht lokale) Adresse fuer diesen Lauf."""
    if url:
        _freigegeben.add(basis_url(url))


def ist_freigegeben(url):
    """True fuer diesen Rechner und fuer ausdruecklich bestaetigte Adressen."""
    basis = basis_url(url)
    return ist_dieser_rechner(basis) or basis in _freigegeben


def pruefe_adresse(url):
    """Vor JEDER Anfrage mit Dokumenttext aufrufen. Wirft LmStudioFehler, wenn
    die Adresse nicht auf diesem Rechner liegt und nicht bestaetigt ist."""
    if not ist_freigegeben(url):
        raise LmStudioFehler(
            f"Die KI-Adresse {basis_url(url)} liegt nicht auf diesem Rechner. "
            f"Zum Schutz der Dokumente schickt das Programm nichts dorthin. Bitte die "
            f"Adresse in der Seitenleiste prüfen (Standard: {basis_url(STANDARD_URL)}).")


def _sitzung():
    """HTTP-Sitzung OHNE die Proxy-Einstellungen des Systems (Issue #35).

    requests uebernimmt sonst HTTP(S)_PROXY und unter Windows den Proxy aus
    den Internetoptionen. Ausnahmen gelten dort nur fuer eingetragene Namen;
    Python wertet "<local>" nur fuer Namen ohne Punkt aus, 127.0.0.1 ginge
    also an den Proxy -- und mit ihm Prompt und Falltext, unverschluesselt
    und an pruefe_adresse() vorbei. Deshalb geht JEDE Anfrage an LM Studio
    direkt an die eingetragene Adresse, nie ueber einen Proxy."""
    import requests
    sitzung = requests.Session()
    sitzung.trust_env = False
    return sitzung


def _get(url, timeout):
    with _sitzung() as s:
        return s.get(url, timeout=timeout)


def _post(url, daten, timeout):
    with _sitzung() as s:
        return s.post(url, json=daten, timeout=timeout)


def post(url, daten, timeout):
    """POST an LM Studio, direkt ohne Proxy. Fuer alle Module, die selbst
    Anfragen bauen; die Adresspruefung (pruefe_adresse) bleibt beim Aufrufer."""
    return _post(url, daten, timeout)


def get(url, timeout):
    """GET an LM Studio, direkt ohne Proxy (siehe post)."""
    return _get(url, timeout)


def ist_erreichbar(basis, timeout=3):
    import requests
    try:
        _get(basis + "/v1/models", timeout)
        return True
    except requests.exceptions.RequestException:
        return False


def liste_modelle(basis, timeout=10):
    """Liste von Dicts {key, typ, geladen, kontext} oder None, wenn die
    native API fehlt (LM Studio aelter als 0.4). Wirft bei
    Verbindungsfehlern."""
    antwort = _get(basis + "/api/v1/models", timeout)
    if antwort.status_code == 404:
        return None
    antwort.raise_for_status()
    ergebnis = []
    for m in antwort.json().get("models", []):
        instanzen = m.get("loaded_instances") or []
        kontexte = [(i.get("config") or {}).get("context_length") for i in instanzen]
        ergebnis.append({
            "key": m.get("key", ""),
            "typ": m.get("type", ""),
            "geladen": bool(instanzen),
            "instanzen": [i.get("id", "") for i in instanzen],
            "kontext": max([k for k in kontexte if k] or [0]) or None,
        })
    return ergebnis


def chat_modelle(basis, timeout=10):
    """Schluessel aller heruntergeladenen Chat-Modelle (fuer die
    Auswahlliste). Bei alter LM-Studio-Version: was /v1/models meldet."""
    modelle = liste_modelle(basis, timeout)
    if modelle is None:
        antwort = _get(basis + "/v1/models", timeout)
        antwort.raise_for_status()
        return [m.get("id", "") for m in antwort.json().get("data", [])
                if "embed" not in m.get("id", "").lower()]
    return [m["key"] for m in modelle if m["typ"] == "llm"]


def _passt(modell, eintrag):
    """Vergleicht ohne Gross-/Kleinschreibung; geladene Instanzen haben
    teils eine eigene Kennung (z.B. 'google/gemma-3n-e4b:2')."""
    ziel = modell.lower()
    namen = [eintrag["key"].lower()] + [i.lower() for i in eintrag.get("instanzen", [])]
    return ziel in namen or any(n.split("/")[-1] == ziel for n in namen)


def finde_lms():
    """Pfad zu LM Studios Kommandozeile `lms` oder None.
    Liegt nach dem ersten Start von LM Studio unter ~/.lmstudio/bin und ist
    meist, aber nicht immer, im PATH (der PATH wirkt erst nach Neuanmeldung).
    Der feste Installationsort kommt ZUERST (Issue #39): shutil.which sucht
    unter Windows auch im aktuellen Verzeichnis."""
    endung = ".exe" if sys.platform == "win32" else ""
    kandidat = os.path.join(os.path.expanduser("~"), ".lmstudio", "bin", "lms" + endung)
    if os.path.isfile(kandidat):
        return kandidat
    return shutil.which("lms")


def _lms(argumente, timeout):
    lms = finde_lms()
    if not lms:
        raise LmStudioFehler(
            "LM Studio läuft nicht, und die LM-Studio-Kommandozeile (lms) wurde nicht gefunden. "
            "Bitte LM Studio einmal von Hand starten. Falls es noch nicht installiert ist: "
            "kostenlos unter https://lmstudio.ai herunterladen.")
    extra = {}
    if sys.platform == "win32":
        # Kein schwarzes Konsolenfenster aus der Fenster-exe heraus
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run([lms] + argumente, capture_output=True, text=True,
                          timeout=timeout, **extra)


def starte_server(basis, log=print, warte=START_WARTEZEIT, _lms_aufruf=None):
    """Startet den LM-Studio-Server ueber `lms server start` und wartet, bis
    er antwortet. Startet LM Studio dabei bei Bedarf im Hintergrund."""
    aufruf = _lms_aufruf or _lms
    port = re.search(r":(\d+)$", basis)
    argumente = ["server", "start"] + (["--port", port.group(1)] if port else [])
    log("LM Studio wird gestartet …")
    try:
        ergebnis = aufruf(argumente, timeout=120)
    except subprocess.TimeoutExpired:
        ergebnis = None
    if ergebnis is not None and ergebnis.returncode != 0:
        meldung = (ergebnis.stderr or ergebnis.stdout or "").strip()
        raise LmStudioFehler(f"LM Studio konnte nicht gestartet werden: {meldung[:300]}")
    ende = time.time() + warte
    while time.time() < ende:
        if ist_erreichbar(basis):
            return
        time.sleep(1)
    raise LmStudioFehler("LM Studio wurde gestartet, antwortet aber noch nicht. "
                         "Bitte einen Moment warten und es erneut versuchen.")


def lade_modell(basis, modell, kontext=STANDARD_KONTEXT, timeout=LADE_TIMEOUT):
    antwort = _post(basis + "/api/v1/models/load",
                    {"model": modell, "context_length": kontext}, timeout)
    if antwort.status_code >= 400:
        raise LmStudioFehler(f"Modell {modell} konnte nicht geladen werden: "
                             f"{antwort.text[:300]}")
    return antwort.json()


def lade_herunter(basis, modell, log=print, abfrage=DOWNLOAD_ABFRAGE):
    """Laedt `modell` ueber LM Studio aus dessen Modellkatalog herunter und
    wartet, bis es fertig ist. Es geht dabei nur der Modellname hinaus, kein
    Dokumenttext. `log` bekommt den Fortschritt in Prozent."""
    antwort = _post(basis + "/api/v1/models/download", {"model": modell}, 60)
    if antwort.status_code >= 400:
        raise LmStudioFehler(f"Das Modell {modell} konnte nicht heruntergeladen werden: "
                             f"{antwort.text[:300]}")
    daten = antwort.json()
    job = daten.get("job_id")
    while daten.get("status") in ("downloading", "paused") and job:
        gesamt, fertig = daten.get("total_size_bytes"), daten.get("downloaded_bytes")
        if gesamt and fertig is not None:
            log(f"Modell {modell} wird heruntergeladen … {100 * fertig // gesamt} % "
                f"von {gesamt / 1e9:.1f} GB")
        else:
            log(f"Modell {modell} wird heruntergeladen …")
        time.sleep(abfrage)
        status = _get(basis + f"/api/v1/models/download/status/{job}", 30)
        if status.status_code >= 400:
            raise LmStudioFehler(f"Stand des Downloads nicht abrufbar: {status.text[:300]}")
        daten = status.json()
    if daten.get("status") not in ("completed", "already_downloaded"):
        raise LmStudioFehler(f"Der Download von {modell} ist fehlgeschlagen "
                             f"(Status: {daten.get('status')}). Bitte in LM Studio nachsehen.")
    log(f"Modell {modell} heruntergeladen.")


# Start (Hintergrund) und „Dokument prüfen“ koennen gleichzeitig
# bereitstellen. Ohne Sperre luede LM Studio das Modell zweimal.
_bereitstellen_sperre = threading.Lock()


def stelle_bereit(url, modell=None, kontext=STANDARD_KONTEXT, log=print,
                  server_starten=True, herunterladen=None, _lms_aufruf=None):
    """Sorgt dafuer, dass LM Studio laeuft und `modell` geladen ist.

    Gibt den Modellnamen zurueck, mit dem angefragt werden soll (bei leerem
    `modell`: STANDARD_MODELL). Wirft LmStudioFehler mit einer Meldung, die
    direkt angezeigt werden kann. `log` bekommt kurze Statuszeilen.

    herunterladen: Funktion(modell) -> bool. Fehlt das Modell in LM Studio,
    wird sie gefragt, ob es heruntergeladen werden soll (Dialog in der
    Oberflaeche). None = nicht herunterladen, nur melden."""
    with _bereitstellen_sperre:
        return _stelle_bereit(url, modell, kontext, log, server_starten, herunterladen, _lms_aufruf)


def _stelle_bereit(url, modell, kontext, log, server_starten, herunterladen, _lms_aufruf):
    import requests
    pruefe_adresse(url)
    modell = (modell or "").strip() or STANDARD_MODELL
    basis = basis_url(url)

    if not ist_erreichbar(basis):
        # Starten kann das Programm nur ein LM Studio auf DIESEM Rechner.
        if not server_starten or not ist_dieser_rechner(basis):
            raise LmStudioFehler(f"LM Studio ist unter {basis} nicht erreichbar.")
        starte_server(basis, log=log, _lms_aufruf=_lms_aufruf)

    try:
        modelle = liste_modelle(basis)
    except requests.exceptions.RequestException as e:
        raise LmStudioFehler(f"LM Studio antwortet nicht wie erwartet ({e}).")

    if modelle is None:
        # Aeltere LM-Studio-Version ohne native API: Laden ueber `lms`.
        geladen = [m.lower() for m in chat_modelle(basis)]
        if modell.lower() not in geladen:
            log(f"Modell {modell} wird geladen …")
            aufruf = _lms_aufruf or _lms
            ergebnis = aufruf(["load", modell, "--context-length", str(kontext)], timeout=LADE_TIMEOUT)
            if ergebnis.returncode != 0:
                raise LmStudioFehler(f"Modell {modell} konnte nicht geladen werden: "
                                     f"{(ergebnis.stderr or ergebnis.stdout or '').strip()[:300]}")
        return modell

    treffer = [m for m in modelle if _passt(modell, m)]
    if not treffer and herunterladen is not None and herunterladen(modell):
        lade_herunter(basis, modell, log=log)
        modelle = liste_modelle(basis) or []
        treffer = [m for m in modelle if _passt(modell, m)]
    if not treffer:
        vorhanden = ", ".join(m["key"] for m in modelle if m["typ"] == "llm") or "keine"
        raise LmStudioFehler(
            f"Das Modell „{modell}“ ist in LM Studio nicht heruntergeladen. "
            f"Bitte in LM Studio herunterladen oder links ein anderes eintragen. "
            f"Vorhanden: {vorhanden}")
    eintrag = next((m for m in treffer if m["geladen"]), treffer[0])

    if eintrag["geladen"]:
        if eintrag["kontext"] and eintrag["kontext"] < kontext:
            log(f"Hinweis: {eintrag['key']} ist mit nur {eintrag['kontext']} Token Kontext geladen "
                f"(empfohlen {kontext}). Lange Abschnitte können scheitern. In LM Studio entladen, "
                f"dann lädt das Programm es passend neu.")
        return eintrag["instanzen"][0] if eintrag["instanzen"] else eintrag["key"]

    log(f"Modell {eintrag['key']} wird geladen …")
    start = time.time()
    ergebnis = lade_modell(basis, eintrag["key"], kontext)
    log(f"Modell {eintrag['key']} geladen ({time.time() - start:.0f} s).")
    return ergebnis.get("instance_id") or eintrag["key"]
