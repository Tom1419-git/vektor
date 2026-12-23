"""Le Proxmox s'éteint chaque nuit : une absence prévue n'est pas une panne."""
from __future__ import annotations

import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

TZ = ZoneInfo("Europe/Zurich")
# Adresse du témoin de veille : dans .env seulement, le dépôt est public.
WITNESS_URL = os.environ.get("VEKTOR_WITNESS_URL", "").strip()
_cache: dict = {"at": 0.0, "until": None}


async def sleeping_until() -> float | None:
    """Heure de réveil prévue si le Proxmox dort (ou se réveille), sinon None."""
    if not WITNESS_URL:
        return None
    if time.monotonic() - _cache["at"] > 60 or not _cache["at"]:
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                _cache["until"] = (await client.get(WITNESS_URL)).json()["pve"].get("sleeping_until")
            _cache["at"] = time.monotonic()
        except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError):
            return None
    until = _cache["until"]
    return until if until and time.time() < until + 1200 else None


async def down_text() -> str:
    until = await sleeping_until()
    if until:
        return f"PVE : éteint pour la nuit (prévu), rallumage à {datetime.fromtimestamp(until, TZ):%H:%M}."
    return "PVE : API injoignable ou non configurée."
