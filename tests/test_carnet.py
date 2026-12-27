"""Questions sur l'historique : Telegram seulement, sans modèle."""
import pytest
from app import graph, quick


@pytest.fixture
def portal(monkeypatch):
    calls = []

    async def fake(action, who, q=None):
        calls.append((action, q))
        return "réponse du carnet"
    monkeypatch.setattr(quick, "_portal", fake)
    return calls


@pytest.mark.parametrize("text", [
    "carnet caddy", "Carnet", "Qu'est-ce que j'ai changé sur Caddy ?", "Quand ai-je mis à jour le VPS ?",
    "pourquoi j'ai supprimé tdarr", "qu'est-ce qu'on a fait sur le raspberry ?", "derniers travaux", "Quand est-ce que Wetty a été supprimé ?",
])
async def test_question_historique(portal, text):
    assert await quick.carnet_reply(text, "telegram:1") == "réponse du carnet"
    assert portal == [("carnet", text)]


@pytest.mark.parametrize("text", [
    "redémarre jellyfin", "change le port de caddy", "ai-je le film Cars ?", "j'ai faim", "état", "OUI", "mets les téléchargements en pause",
    "supprime le snapshot", "installe la mise à jour", "qu'est-ce que le CT 103 ?",
])
async def test_autres_demandes_inchangees(portal, text):
    assert await quick.carnet_reply(text, "telegram:1") is None
    assert portal == []


@pytest.mark.parametrize("user_key", ["voice:thomas", "alexa:x", "web:web-local", "default", ""])
async def test_jamais_hors_telegram(portal, user_key):
    assert await quick.carnet_reply("carnet caddy", user_key) is None
    assert portal == []


async def test_sans_modele(portal, monkeypatch):
    async def boom():
        raise AssertionError("le modèle ne doit pas être sondé")
    monkeypatch.setattr(graph, "select_llm", boom)
    trace = {}
    assert await graph._answer(None, "qu'est-ce que j'ai changé sur caddy ?", [], "telegram:1", trace=trace) == "réponse du carnet"
    assert trace["path"] == "carnet"
