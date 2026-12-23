"""Clé vocale (Siri, raccourcis iPhone) : limitée et révocable (v1.9.0).

La clé n'ouvre QUE /api/voice : état, soirée film, réveil du PC, questions en
lecture seule. Jamais d'écriture ni d'extinction. Le serveur ne garde que son
empreinte SHA-256, relue à chaque appel : supprimer le fichier coupe l'accès
tout de suite, sans redémarrage. Sans fichier, le canal est fermé.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from pathlib import Path

HASH_FILE = Path(os.environ.get("VEKTOR_VOICE_HASH_FILE", "/app/secrets/voice.sha256"))
FAIL_MAX = 10
FAIL_WINDOW_S = 600
_failures: list[float] = []


def blocked() -> bool:
    now = time.monotonic()
    _failures[:] = [t for t in _failures if now - t < FAIL_WINDOW_S]
    return len(_failures) >= FAIL_MAX


def check(authorization: str | None) -> bool:
    try:
        expected = HASH_FILE.read_text(encoding="ascii").strip().lower()
    except (OSError, UnicodeDecodeError):
        return False
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        return False
    key = (authorization or "").removeprefix("Bearer ").strip()
    good = hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(), expected)
    if not good:
        _failures.append(time.monotonic())
    return good


def speakable(text: str, limit: int = 700) -> str:
    """Texte lisible par une voix : sans Markdown, sans emoji, coupé proprement."""
    text = re.sub(r"[*_`#>|]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2190-\u2BFF\uFE0F\u200D]", "", text)
    text = re.sub(r"\s*\n+\s*", ". ", text.strip())
    text = re.sub(r"\.\s*\.", ".", " ".join(text.split()))
    if len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = cut[: end + 1] if end > limit // 2 else cut.rstrip() + "..."
    return text
