import hashlib

import pytest
from fastapi.testclient import TestClient

from app import main, voice


@pytest.fixture
def client(tmp_path, monkeypatch):
    f = tmp_path / "voice.sha256"
    f.write_text(hashlib.sha256(b"cle-test").hexdigest())
    monkeypatch.setattr(voice, "HASH_FILE", f)
    voice._failures.clear()
    calls = []

    class Mem:
        async def ensure_conversation(self, *a): return "c"
        async def add_message(self, *a): pass
        async def context(self, *a): return "", []

    async def agent(memory, text, history, **kw):
        calls.append((text, kw["user_key"]))
        return "**Tout va bien** 🟢\nseize conteneurs"

    async def later(*a): pass
    monkeypatch.setattr(main, "memory", Mem())
    monkeypatch.setattr(main, "run_agent", agent)
    monkeypatch.setattr(main, "compact_later", later)
    c = TestClient(main.app)      # sans « with » : pas de base de données
    c.calls = calls
    c.file = f
    yield c
    voice._failures.clear()


OK = {"Authorization": "Bearer cle-test"}


def test_phrase_lisible(client):
    r = client.post("/api/voice", json={"text": ""}, headers=OK)
    assert r.status_code == 200 and r.text == "Tout va bien. seize conteneurs"
    assert client.calls == [("état", "voice:thomas")]


@pytest.mark.parametrize("text", ["éteins le PC", "redémarre jellyfin", "oui", "OUI !"])
def test_aucune_ecriture(client, text):
    r = client.post("/api/voice", json={"text": text}, headers=OK)
    assert "Telegram" in r.text and client.calls == []


def test_refus_et_blocage(client):
    assert client.post("/api/voice", json={}).status_code == 401
    for _ in range(voice.FAIL_MAX):
        client.post("/api/voice", json={}, headers={"Authorization": "Bearer faux"})
    assert client.post("/api/voice", json={}, headers=OK).status_code == 429


def test_cle_revoquee(client):
    client.file.unlink()
    assert client.post("/api/voice", json={}, headers=OK).status_code == 401


def test_la_cle_n_ouvre_rien_d_autre(client):
    assert client.get("/api/status", headers=OK).status_code == 401
    assert client.get("/api/status", headers={"X-Vektor-Token": "cle-test"}).status_code == 401
