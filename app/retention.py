"""Purge periodique des conversations inactives et des traces anciennes.

Lance par un timer systemd de l'hote :

    docker exec vektor-api python -m app.retention

Options : --dry-run pour compter sans rien supprimer, --days et --trace-days
pour ajuster les seuils. Les valeurs par defaut viennent de
VEKTOR_RETENTION_DAYS (30 jours) et VEKTOR_TRACES_DAYS (90 jours).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os

from .memory import Memory

logger = logging.getLogger("vektor.retention")


async def run(conversation_days: int, trace_days: int, dry_run: bool) -> dict:
    memory = Memory()
    await memory.connect()
    try:
        result = await memory.purge(conversation_days, trace_days, dry_run)
    finally:
        await memory.close()
    return result


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Purge des donnees anciennes de Vektor")
    parser.add_argument(
        "--days",
        type=int,
        default=int(os.environ.get("VEKTOR_RETENTION_DAYS", "180")),
        help="jours d'inactivite avant suppression d'une conversation (defaut 30)",
    )
    parser.add_argument(
        "--trace-days",
        type=int,
        default=int(os.environ.get("VEKTOR_TRACES_DAYS", "180")),
        help="jours de conservation des traces (defaut 90)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="compte sans rien supprimer",
    )
    args = parser.parse_args()
    if args.days < 1 or args.trace_days < 1:
        parser.error("les seuils doivent etre superieurs a zero")
    result = asyncio.run(run(args.days, args.trace_days, args.dry_run))
    logger.info(
        "purge%s : %s conversation(s) inactive(s) > %s j, %s trace(s) > %s j",
        " (simulation)" if args.dry_run else "",
        result["conversations"],
        args.days,
        result["traces"],
        args.trace_days,
    )
    print(result)


if __name__ == "__main__":
    main()
