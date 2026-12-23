import pytest
from app import actions, graph, quick


@pytest.mark.parametrize("text,expected", [
    ("État", "state"), ("état du serveur", "state"), ("Quel est l'état de l'infra ?", "state"),
    ("tout va bien ?", "state"), ("Ça va ?", "state"),
    ("Allume le PC", "pc_on"), ("rallume mon ordinateur s'il te plaît", "pc_on"),
    ("éteins le PC", "pc_off"), ("Soirée film", "soiree_on"), ("lance une soirée film", "soiree_on"),
    ("garde le serveur allumé", "soiree_on"), ("Annule la soirée", "soiree_off"),
    ("état de jellyfin", None), ("pourquoi le PC s'allume tout seul", None),
    ("n'allume pas le PC", None), ("ai-je le film Cars ?", None), ("comment allumer le pc", None),
    ("allume la lumière", None), ("redémarre jellyfin", None), ("OUI", None),
])
def test_intent(text, expected):
    assert quick.intent(text) == expected


async def test_reveil_pc(monkeypatch):
    async def execute(action):
        assert action == "pc_wake"
        return "RESULT: paquet magique envoye (HTTP 200)\nRESULT: ordinateur encore eteint"
    monkeypatch.setattr(actions, "_execute", execute)
    assert "s'allume" in await quick.reply("allume le pc")


async def test_extinction_garde_la_confirmation():
    assert await quick.reply("éteins le pc") is None
    assert actions.detect_action("éteins le pc")[1] == "pc_shutdown"


async def test_reponse_rapide_sans_modele(monkeypatch):
    async def portal(action, who):
        return f"ok {action}"
    async def boom():
        raise AssertionError("le modèle ne doit pas être sondé")
    monkeypatch.setattr(quick, "_portal", portal)
    monkeypatch.setattr(graph, "select_llm", boom)
    assert await graph._answer(None, "état", [], "telegram:1") == "ok state"


async def test_voix_pc_eteint(monkeypatch):
    async def pick():
        return object(), "primaire"
    class S: ollama_fallback_url = "http://pc.test:11434"
    monkeypatch.setattr(graph, "select_llm", pick)
    monkeypatch.setattr(graph, "get_settings", lambda: S)
    assert await graph._answer(None, "raconte une blague", [], "voice:thomas") == graph.PC_OFF_TEXT
