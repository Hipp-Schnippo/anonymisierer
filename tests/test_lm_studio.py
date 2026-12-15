# -*- coding: utf-8 -*-
"""Tests fuer lm_studio.py gegen eine kleine LM-Studio-Attrappe
(native API ab 0.4: /api/v1/models, /api/v1/models/load, /download)."""

import http.server
import json
import subprocess
import threading

import pytest

import lm_studio


class _Attrappe(http.server.BaseHTTPRequestHandler):
    modelle = []          # Liste im Format von GET /api/v1/models
    ladeanfragen = []
    downloads = []
    katalog = {}          # Modelle, die sich herunterladen lassen: key -> Typ
    native_api = True

    def log_message(self, *a):
        pass

    def _sende(self, code, daten):
        roh = json.dumps(daten).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(roh)))
        self.end_headers()
        self.wfile.write(roh)

    def do_GET(self):
        cls = type(self)
        if self.path == "/api/v1/models" and cls.native_api:
            self._sende(200, {"models": cls.modelle})
        elif self.path.startswith("/api/v1/models/download/status/"):
            job = self.path.rsplit("/", 1)[-1]
            key = job.removeprefix("job-").replace("~", "/")
            cls.modelle.append(_modell(key, cls.katalog[key]))
            self._sende(200, {"job_id": job, "status": "completed",
                              "downloaded_bytes": 100, "total_size_bytes": 100})
        elif self.path == "/v1/models":
            geladen = [m["key"] for m in cls.modelle if m["loaded_instances"]]
            self._sende(200, {"data": [{"id": k} for k in geladen]})
        else:
            self._sende(404, {"error": "unbekannt"})

    def do_POST(self):
        cls = type(self)
        anfrage = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/v1/models/download":
            cls.downloads.append(anfrage["model"])
            if anfrage["model"] not in cls.katalog:
                self._sende(404, {"error": "not in catalog"})
            else:
                self._sende(200, {"job_id": "job-" + anfrage["model"].replace("/", "~"), "status": "downloading",
                                  "downloaded_bytes": 0, "total_size_bytes": 100})
            return
        if self.path != "/api/v1/models/load":
            self._sende(404, {"error": "unbekannt"})
            return
        cls.ladeanfragen.append(anfrage)
        for m in cls.modelle:
            if m["key"] == anfrage["model"]:
                m["loaded_instances"] = [{"id": m["key"],
                                          "config": {"context_length": anfrage.get("context_length", 4096)}}]
                self._sende(200, {"type": "llm", "instance_id": m["key"], "status": "loaded"})
                return
        self._sende(404, {"error": "model not found"})


def _modell(key, typ="llm", kontext=None):
    instanzen = [{"id": key, "config": {"context_length": kontext}}] if kontext else []
    return {"type": typ, "key": key, "loaded_instances": instanzen}


@pytest.fixture
def server():
    _Attrappe.modelle = []
    _Attrappe.ladeanfragen = []
    _Attrappe.downloads = []
    _Attrappe.katalog = {}
    _Attrappe.native_api = True
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Attrappe)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/v1/chat/completions"
    srv.shutdown()


def test_basis_url():
    assert lm_studio.basis_url("http://localhost:1234/v1/chat/completions") == "http://localhost:1234"
    assert lm_studio.basis_url("localhost:1234/v1") == "http://localhost:1234"
    assert lm_studio.basis_url("http://127.0.0.1:1234/api/v1/models") == "http://127.0.0.1:1234"
    assert lm_studio.basis_url("") == "http://localhost:1234"


def test_ist_dieser_rechner():
    assert lm_studio.ist_dieser_rechner("http://localhost:1234")
    assert lm_studio.ist_dieser_rechner("http://127.0.0.1:1234")
    assert not lm_studio.ist_dieser_rechner("http://ki-server:1234")
    assert not lm_studio.ist_dieser_rechner("http://10.0.0.5:1234")


def test_laedt_nicht_geladenes_modell_mit_kontextlaenge(server):
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b"), _modell("text-embedding-x", "embedding")]
    meldungen = []
    name = lm_studio.stelle_bereit(server, "", log=meldungen.append)
    assert name == lm_studio.STANDARD_MODELL
    assert _Attrappe.ladeanfragen == [{"model": "google/gemma-3n-e4b",
                                       "context_length": lm_studio.STANDARD_KONTEXT}]
    assert any("geladen" in m for m in meldungen)


def test_bereits_geladenes_modell_wird_nicht_neu_geladen(server):
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b", kontext=32768)]
    meldungen = []
    assert lm_studio.stelle_bereit(server, "google/gemma-3n-e4b", log=meldungen.append) == "google/gemma-3n-e4b"
    assert _Attrappe.ladeanfragen == []
    assert meldungen == []


def test_hinweis_bei_zu_kleinem_kontext(server):
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b", kontext=4096)]
    meldungen = []
    lm_studio.stelle_bereit(server, "google/gemma-3n-e4b", log=meldungen.append)
    assert _Attrappe.ladeanfragen == []
    assert any("4096" in m for m in meldungen)


def test_kurzname_und_grossschreibung_passen(server):
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b", kontext=32768)]
    assert lm_studio.stelle_bereit(server, "Gemma-3n-E4B", log=lambda t: None) == "google/gemma-3n-e4b"


def test_fehlendes_modell_nennt_vorhandene(server):
    _Attrappe.modelle = [_modell("qwen/qwen3-8b"), _modell("text-embedding-x", "embedding")]
    with pytest.raises(lm_studio.LmStudioFehler) as info:
        lm_studio.stelle_bereit(server, "google/gemma-3n-e4b", log=lambda t: None)
    assert "nicht heruntergeladen" in str(info.value)
    assert "qwen/qwen3-8b" in str(info.value)
    assert "text-embedding-x" not in str(info.value)


def test_chat_modelle_ohne_embeddings(server):
    _Attrappe.modelle = [_modell("a/chat"), _modell("b/embed", "embedding")]
    assert lm_studio.chat_modelle(lm_studio.basis_url(server)) == ["a/chat"]


def test_alte_version_laedt_ueber_lms(server):
    _Attrappe.native_api = False
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b")]   # heruntergeladen, nicht geladen
    aufrufe = []

    def lms(argumente, timeout):
        aufrufe.append(argumente)
        return subprocess.CompletedProcess(argumente, 0, "", "")

    lm_studio.stelle_bereit(server, "", log=lambda t: None, _lms_aufruf=lms)
    assert aufrufe == [["load", "google/gemma-3n-e4b", "--context-length", str(lm_studio.STANDARD_KONTEXT)]]


def test_entfernter_server_wird_nicht_gestartet():
    aufrufe = []
    with pytest.raises(lm_studio.LmStudioFehler):
        lm_studio.stelle_bereit("http://127.0.0.2:9/v1/chat/completions", "x", log=lambda t: None,
                                _lms_aufruf=lambda a, timeout: aufrufe.append(a))
    assert aufrufe == []


def test_lokaler_server_wird_gestartet(monkeypatch):
    """Server nicht erreichbar -> `lms server start --port ...`; danach erreichbar."""
    zustand = {"laeuft": False}
    monkeypatch.setattr(lm_studio, "ist_erreichbar", lambda basis, timeout=3: zustand["laeuft"])
    monkeypatch.setattr(lm_studio, "liste_modelle",
                        lambda basis, timeout=10: [{"key": "m/x", "typ": "llm", "geladen": True,
                                                    "instanzen": ["m/x"], "kontext": 32768}])
    aufrufe = []

    def lms(argumente, timeout):
        aufrufe.append(argumente)
        zustand["laeuft"] = True
        return subprocess.CompletedProcess(argumente, 0, "", "")

    assert lm_studio.stelle_bereit("http://localhost:4321/v1/chat/completions", "m/x",
                                   log=lambda t: None, _lms_aufruf=lms) == "m/x"
    assert aufrufe == [["server", "start", "--port", "4321"]]


def test_lms_fehlt_gibt_verstaendliche_meldung(monkeypatch):
    monkeypatch.setattr(lm_studio, "finde_lms", lambda: None)
    with pytest.raises(lm_studio.LmStudioFehler) as info:
        lm_studio._lms(["server", "start"], timeout=5)
    assert "von Hand starten" in str(info.value)


# ---------- nur lokale oder ausdrücklich bestätigte Adressen ----------

@pytest.fixture
def leere_freigaben(monkeypatch):
    monkeypatch.setattr(lm_studio, "_freigegeben", set())


def test_lokale_adresse_braucht_keine_freigabe(leere_freigaben):
    lm_studio.pruefe_adresse("http://localhost:1234/v1/chat/completions")
    lm_studio.pruefe_adresse("http://127.0.0.1:1234/v1/chat/completions")


@pytest.mark.parametrize("url", [
    "http://ki.example.org:1234/v1/chat/completions",
    "http://10.0.0.5:1234/v1/chat/completions",      # internes Netz: auch nur mit Freigabe
    "http://192.168.1.20:1234",
    "http://localhost.example.org:1234",
])
def test_fremde_adresse_wird_blockiert(leere_freigaben, url):
    with pytest.raises(lm_studio.LmStudioFehler, match="nicht auf diesem Rechner"):
        lm_studio.pruefe_adresse(url)


def test_freigabe_gilt_nur_fuer_diese_adresse(leere_freigaben):
    lm_studio.gib_frei("http://10.0.0.5:1234/v1/chat/completions")
    lm_studio.pruefe_adresse("http://10.0.0.5:1234/v1/chat/completions")
    lm_studio.pruefe_adresse("http://10.0.0.5:1234")  # gleiche Basisadresse
    with pytest.raises(lm_studio.LmStudioFehler):
        lm_studio.pruefe_adresse("http://10.0.0.6:1234")


def test_stelle_bereit_fragt_fremde_adresse_gar_nicht_erst_an(leere_freigaben, monkeypatch):
    angefragt = []
    monkeypatch.setattr(lm_studio, "_get", lambda url, timeout: angefragt.append(url))
    with pytest.raises(lm_studio.LmStudioFehler, match="nicht auf diesem Rechner"):
        lm_studio.stelle_bereit("http://ki.example.org:1234", "x", log=lambda t: None)
    assert angefragt == []


# ---------- Modell automatisch herunterladen und laden ----------

def test_fehlendes_modell_wird_nach_zustimmung_heruntergeladen_und_geladen(server, monkeypatch):
    monkeypatch.setattr(lm_studio, "DOWNLOAD_ABFRAGE", 0)
    _Attrappe.katalog = {"google/gemma-3n-e4b": "llm"}
    gefragt, meldungen = [], []

    def frage(modell):
        gefragt.append(modell)
        return True

    name = lm_studio.stelle_bereit(server, "", log=meldungen.append, herunterladen=frage)
    assert name == "google/gemma-3n-e4b"
    assert gefragt == ["google/gemma-3n-e4b"]
    assert _Attrappe.downloads == ["google/gemma-3n-e4b"]
    assert [a["model"] for a in _Attrappe.ladeanfragen] == ["google/gemma-3n-e4b"]
    assert any("%" in m for m in meldungen)


def test_ohne_zustimmung_kein_download(server):
    _Attrappe.katalog = {"google/gemma-3n-e4b": "llm"}
    with pytest.raises(lm_studio.LmStudioFehler, match="nicht heruntergeladen"):
        lm_studio.stelle_bereit(server, "", log=lambda t: None, herunterladen=lambda m: False)
    assert _Attrappe.downloads == []


def test_vorhandenes_modell_fragt_nicht_nach_download(server):
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b")]
    lm_studio.stelle_bereit(server, "", log=lambda t: None,
                            herunterladen=lambda m: pytest.fail("darf nicht fragen"))
    assert _Attrappe.downloads == []


def test_fehlgeschlagener_download_gibt_verstaendliche_meldung(server):
    with pytest.raises(lm_studio.LmStudioFehler, match="nicht heruntergeladen werden"):
        lm_studio.stelle_bereit(server, "unbekannt/modell", log=lambda t: None,
                                herunterladen=lambda m: True)


def test_gleichzeitiges_bereitstellen_laedt_nur_einmal(server):
    """Start (Hintergrund) und „Dokument prüfen“ duerfen das Modell nicht
    doppelt laden."""
    import threading
    _Attrappe.modelle = [_modell("google/gemma-3n-e4b")]
    faeden = [threading.Thread(target=lm_studio.stelle_bereit, args=(server, ""),
                               kwargs={"log": lambda t: None}) for _ in range(3)]
    for f in faeden:
        f.start()
    for f in faeden:
        f.join()
    assert len(_Attrappe.ladeanfragen) == 1
