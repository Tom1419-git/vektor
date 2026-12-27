"""Réponses courtes et immédiates (v1.9.0), sans LLM.

Une seule logique pour tous les canaux : boutons Telegram, Siri (raccourci
iPhone), Echo. L'état et la « soirée film » viennent du portail
de la maison, qui sait déjà ce qui est normal ou non, notamment la
nuit quand le Proxmox dort. Aucun secret de plus ici : l'appel est
authentifié par le jeton d'API que les deux services partagent déjà.
"""
from __future__ import annotations

import logging
import os
import re
import unicodedata

import httpx

from . import actions
from .config import get_settings

logger = logging.getLogger("vektor.quick")

PORTAL_URL = os.environ.get("VEKTOR_PORTAL_URL", "http://172.20.0.1:8792").rstrip("/")

_PC = r"\b(?:pc|ordinateur|ordi|tour)\b"
_NEG = re.compile(r"\b(?:ne|n|pas|pourquoi|comment|quand|si|explique)\b")
_WAKE = re.compile(r"\b(?:allume|rallume|reveille|demarre)\w*\b.{0,20}" + _PC)
_SHUTDOWN = re.compile(r"\b(?:etein\w*|arrete\w*|coupe\w*)\b.{0,20}" + _PC)
_SOIREE_OFF = re.compile(r"\b(?:annule|arrete|supprime|fin)\w*\b.{0,20}\bsoiree\b")
_SOIREE = re.compile(r"\bsoiree(?:\s+film)?\b|\b(?:garde|laisse)\w*\s+(?:le\s+)?(?:serveur|proxmox)\s+allume\b")
_STATE = re.compile(
    r"^(?:(?:quel\s+est\s+)?l\s?)?etat(?:\s+(?:du\s+|de\s+l\s?|de\s+la\s+|des\s+)?"
    r"(?:serveurs?|infra|homelab|maison|general))?$"
    r"|^(?:est\s+ce\s+que\s+)?tout\s+va\s+bien$|^(?:comment\s+)?ca\s+va$|^quoi\s+de\s+neuf$"
    r"|^(?:comment\s+(?:va|vont)\s+)(?:le\s+|les\s+|mon\s+|mes\s+|l\s?)?(?:serveurs?|infra|homelab)$"
)

# Historique : « carnet caddy », « qu'est-ce que j'ai changé sur Caddy ? », « quand ai-je mis à jour le VPS ? ».
# Seulement le passé (avoir + participe) : « change le port de Caddy » reste une demande normale.
_CARNET = re.compile(
    r"^carnet\b"
    r"|\b(?:j ai|ai je|on a|a t on|avons nous|a ete)\s+(?:\w+\s+){0,2}?"
    r"(?:chang|modifi|touch|install|repar|supprim|configur|not|corrig|deplac|ajout|remplac|migr|fait|mis)(?:e|ee|es|ees)?\b"
    r"|^(?:quels? sont (?:les|mes) )?derni(?:er|ere)s? (?:changement|modification|travaux)s?\b"
)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def intent(text: str) -> str | None:
    """Intention rapide, ou None. Volontairement étroit : au moindre doute,
    la demande suit le chemin normal (actions confirmées, puis modèle)."""
    t = normalize(text)
    if _STATE.search(t):
        return "state"
    if len(t.split()) > 9 or _NEG.search(t):
        return None
    if _SHUTDOWN.search(t):
        return "pc_off"
    if _WAKE.search(t):
        return "pc_on"
    if _SOIREE_OFF.search(t):
        return "soiree_off"
    if _SOIREE.search(t):
        return "soiree_on"
    return None


async def _portal(action: str, who: str, q: str | None = None) -> str:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                f"{PORTAL_URL}/internal/voice",
                json={"action": action, "who": who, **({"q": q[:200]} if q else {})},
                headers={"X-Vektor-Token": get_settings().vektor_api_token},
            )
        if r.status_code == 200:
            return str(r.json()["text"])
        logger.warning("portail : HTTP %s sur %s", r.status_code, action)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        logger.warning("portail injoignable (%s) sur %s", exc.__class__.__name__, action)
    return "Je n'arrive pas à joindre le portail, je ne peux pas répondre pour l'instant."


async def carnet_reply(text: str, user_key: str) -> str | None:
    """Question sur l'historique du homelab : le portail lit le Carnet, sans modèle, donc aussi PC éteint.

    Telegram seulement (liste blanche) : l'historique contient des adresses internes et des noms de clients,
    il ne doit sortir ni par l'enceinte, ni par la voix."""
    if not user_key.startswith("telegram:") or not _CARNET.search(normalize(text)):
        return None
    return await _portal("carnet", "Thomas", text)


async def reply(text: str, who: str = "Thomas") -> str | None:
    """Exécute l'intention rapide et renvoie une phrase, ou None."""
    what = intent(text)
    if what in ("state", "soiree_on", "soiree_off"):
        return await _portal(what, who)
    if what == "pc_on":
        result = await actions._execute("pc_wake")
        if "RESULT: le PC repond deja" in result:
            return "Le PC est déjà allumé."
        if "RESULT:" in result:
            return "C'est parti, le PC s'allume. Compte une à deux minutes."
        logger.warning("réveil du PC : %s", result[:200])
        return "Le PC ne peut pas être réveillé pour l'instant : le relais de la maison ne répond pas."
    # pc_off : None, l'extinction garde sa confirmation OUI (actions.py).
    return None
