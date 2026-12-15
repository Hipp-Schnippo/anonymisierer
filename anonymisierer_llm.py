# -*- coding: utf-8 -*-
"""
anonymisierer_llm.py

Namenserkennung ueber LM Studio (lokaler, OpenAI-kompatibler Server).
Start, Laden und Herunterladen des Modells: lm_studio.py.

Das Modell hat hier genau EINE Aufgabe: Namen von Personen, Firmen, Orten und
Projekten im Dokument FINDEN und als Liste zurueckgeben. Es schreibt nichts um.
Jeder gemeldete Treffer wird anschliessend im Code geprueft: nur was
zeichengenau im Dokument steht, wird uebernommen (ein erfundener Name kann
also nie in die Liste geraten).
"""

import ipaddress
import json
import re
from urllib.parse import urlparse

import lm_studio
from anonymisierer_kern import Eintrag, LLM_TYPEN, normalisiere_leerraum, schluessel_fuer

STANDARD_URL = lm_studio.STANDARD_URL

# Zeichen pro Anfrage. Klein genug fuer das Kontextfenster kleiner lokaler
# Modelle (inkl. Prompt und Antwort), gross genug, dass ein 20-Seiten-Dokument
# in rund zehn Anfragen durch ist.
ABSCHNITT_ZEICHEN = 4000

PROMPT = """Du bist ein Werkzeug, das in Dokumenten (Verträge, Briefe, Berichte, \
Anträge) Angaben findet, die Personen, \
Firmen oder Einrichtungen erkennbar machen. Du bekommst einen Textausschnitt.

Finde ALLE Vorkommen dieser Arten:
- PERSON: Namen natürlicher Personen (mit Titel, so wie sie im Text stehen)
- FIRMA: Unternehmen, Universitäten, Hochschulen, Institute, Lehrstühle, \
Arbeitsgruppen, Behörden, Kanzleien, Vereine -- auch Abkürzungen davon
- ADRESSE: Straße mit Hausnummer, Postfach, Gebäudebezeichnung
- ORT: Städte und Gemeinden
- BEGRIFF: Projektnamen, Produktnamen, Markennamen, Namen von Verfahren oder \
Technologien, Förderkennzeichen

Regeln:
- Gib jeden Treffer ZEICHENGENAU so wieder, wie er im Text steht.
- Gib unterschiedliche Schreibweisen einzeln an (z. B. "Dr. Max Mustermann" und "Mustermann").
- KEINE allgemeinen Rollen oder Begriffe wie "Auftraggeber", "Lizenzgeber", \
"Vertragspartner", "Universität", "Erfinder", "Partei".
- KEINE Gesetze, Paragraphen, Beträge oder Datumsangaben.
- Erfinde nichts.

Antworte AUSSCHLIESSLICH mit JSON in genau dieser Form, ohne Erklärung:
{"treffer": [{"text": "...", "typ": "PERSON"}]}
Wenn nichts zu finden ist: {"treffer": []}

Textausschnitt:
---
%s
---

Antworte NUR mit dem JSON-Objekt."""

# Allgemeine Woerter, die kleine Modelle trotz Anweisung gern melden. Wuerden
# sie ersetzt, waere das Dokument fuer die externe KI nicht mehr lesbar.
STOPPWOERTER = {
    "auftraggeber", "auftragnehmer", "auftraggeberin", "auftragnehmerin", "lizenzgeber",
    "lizenzgeberin", "lizenznehmer", "lizenznehmerin", "vertragspartner", "vertragspartei",
    "vertragsparteien", "partei", "parteien", "partner", "universität", "hochschule",
    "unternehmen", "gesellschaft", "firma", "institut", "erfinder", "erfinderin", "erfinder*in",
    "erfinder*innen", "arbeitgeber", "arbeitnehmer", "dritte", "dritter", "vertrag",
    "vereinbarung", "anlage", "projekt", "erfindung", "patent", "schutzrecht", "kunde",
    "lieferant", "käufer", "verkäufer", "deutschland", "bundesrepublik deutschland",
    "europa", "eu", "licensor", "licensee", "party", "parties", "university", "company",
    "agreement", "contract", "germany",
}


def ist_lokale_adresse(url):
    """True, wenn die Adresse auf diesen Rechner oder ins interne Netz zeigt
    (localhost, 127.x, 10.x, 192.168.x, ...). Die Oberflaeche warnt, bevor
    Dokumenttext an irgendeine ANDERE Adresse geschickt wird -- ein
    Tippfehler in der Einstellung soll nicht reichen, um die
    'alles bleibt lokal'-Zusage zu brechen."""
    try:
        host = urlparse(url if "://" in url else "http://" + url).hostname or ""
    except ValueError:
        return False
    if host.lower() in ("localhost", "") or host.lower().endswith(".localhost"):
        return bool(host)
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        # Rechnername ohne Punkt = Geraet im eigenen Netz (z.B. "ki-server")
        return "." not in host


def bereitstellen(url, modell=None, melde=None, herunterladen=None):
    """Startet LM Studio bei Bedarf, laedt das Modell (auf Wunsch vorher
    herunter, siehe lm_studio.stelle_bereit). Gibt (ok, meldung, modellname)
    zurueck -- Meldung in einfacher Sprache."""
    try:
        name = lm_studio.stelle_bereit(url, modell, log=melde or (lambda t: None),
                                       herunterladen=herunterladen)
    except Exception as e:
        return False, str(e), modell
    return True, f"Verbindung in Ordnung. Modell: {name}", name


def pruefe_verbindung(url, modell=None):
    """Gibt (ok, meldung) zurueck. Laedt das Modell bei Bedarf."""
    ok, meldung, _ = bereitstellen(url, modell)
    return ok, meldung


def teile_in_abschnitte(text, groesse=ABSCHNITT_ZEICHEN):
    """Teilt an Absatzgrenzen, damit kein Name mitten durchgeschnitten wird."""
    abschnitte, aktuell = [], ""
    for absatz in text.split("\n"):
        while len(absatz) > groesse:          # einzelner Riesenabsatz
            schnitt = absatz.rfind(" ", 0, groesse)
            schnitt = schnitt if schnitt > groesse // 2 else groesse
            if aktuell.strip():
                abschnitte.append(aktuell)
                aktuell = ""
            abschnitte.append(absatz[:schnitt])
            absatz = absatz[schnitt:]
        if len(aktuell) + len(absatz) + 1 > groesse and aktuell.strip():
            abschnitte.append(aktuell)
            aktuell = ""
        aktuell += absatz + "\n"
    if aktuell.strip():
        abschnitte.append(aktuell)
    return abschnitte


def _lese_treffer(antwort_text):
    """Holt die Trefferliste aus der Modellantwort -- tolerant gegenueber
    Markdown-Codebloecken, Vor-/Nachtext und abgeschnittenem JSON."""
    bereinigt = re.sub(r"^```(?:json)?|```$", "", antwort_text.strip(), flags=re.MULTILINE).strip()
    daten = None
    try:
        daten = json.loads(bereinigt)
    except ValueError:
        m = re.search(r"\{.*\}", bereinigt, re.DOTALL)
        if m:
            try:
                daten = json.loads(m.group(0))
            except ValueError:
                daten = None
    if isinstance(daten, dict):
        daten = daten.get("treffer", daten.get("entities", []))
    if isinstance(daten, list):
        return [(d.get("text"), d.get("typ") or d.get("type")) for d in daten if isinstance(d, dict)]
    # Letzter Rettungsversuch: einzelne Objekte herausfischen (z.B. wenn die
    # Antwort wegen max_tokens mitten in der Liste endet).
    paare = re.findall(r'\{\s*"text"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"typ"\s*:\s*"([A-Za-z]+)"', bereinigt)
    if paare:
        return [(json.loads(f'"{t}"'), typ) for t, typ in paare]
    return None


def finde_namen_mit_llm(text, url, model, typen, melde=None, abbruch=None, timeout=300):
    """
    Laesst das lokale Modell das Dokument abschnittsweise nach Namen absuchen.

    Gibt (eintraege, fehlgeschlagene_abschnitte, anzahl_abschnitte) zurueck.
    fehlgeschlagene_abschnitte ist WICHTIG: konnte ein Abschnitt nicht
    geprueft werden, darf das nicht still untergehen -- sonst sieht die
    Trefferliste vollstaendig aus, obwohl ein Teil des Dokuments ungeprueft ist.
    """

    gewuenscht = [t for t in LLM_TYPEN if t in typen]
    if not gewuenscht:
        return [], [], 0

    abschnitte = teile_in_abschnitte(text)
    text_norm = schluessel_fuer(text)
    eintraege, gesehen, fehlgeschlagen = [], set(), []

    lm_studio.pruefe_adresse(url)  # nie Dokumenttext an fremde Adressen
    for nr, abschnitt in enumerate(abschnitte, start=1):
        if abbruch is not None and abbruch.is_set():
            break
        if melde:
            melde(nr, len(abschnitte))
        # Systemanweisung bewusst in der Nutzernachricht: manche lokalen
        # Modelle (z.B. Mistral 7B) lehnen eine eigene System-Rolle ab.
        payload = {
            "messages": [{"role": "user", "content": PROMPT % abschnitt}],
            "max_tokens": 1500,
            "temperature": 0.0,
        }
        if model:
            payload["model"] = model
        try:
            antwort = lm_studio.post(url, payload, timeout)  # ohne Proxy
            antwort.raise_for_status()
            inhalt = antwort.json()["choices"][0]["message"]["content"]
            treffer = _lese_treffer(inhalt)
        except Exception as e:
            fehlgeschlagen.append((nr, str(e)))
            continue
        if treffer is None:
            fehlgeschlagen.append((nr, "Antwort des Modells nicht lesbar"))
            continue

        for roh_text, roh_typ in treffer:
            if not isinstance(roh_text, str):
                continue
            begriff = normalisiere_leerraum(roh_text).strip(" ,;:\"'„“")
            typ = str(roh_typ or "").upper()
            k = schluessel_fuer(begriff)
            if typ not in gewuenscht or len(begriff) < 2 or k in gesehen:
                continue
            if k in STOPPWOERTER or not any(z.isalpha() for z in begriff):
                continue
            if k not in text_norm:      # steht so nicht im Dokument -> erfunden/umformuliert
                continue
            gesehen.add(k)
            eintraege.append(Eintrag(begriff, typ, quelle="ki"))

    return eintraege, fehlgeschlagen, len(abschnitte)
