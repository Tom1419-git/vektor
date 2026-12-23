import json
from uuid import UUID, uuid4
import asyncpg
from .config import get_settings


CREATE_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY,
    user_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conversation_idx
    ON messages (conversation_id, created_at);
CREATE TABLE IF NOT EXISTS conversation_summaries (
    conversation_id UUID PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    summary TEXT NOT NULL,
    covered_until BIGINT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS turns (
    id BIGSERIAL PRIMARY KEY,
    conversation_id UUID REFERENCES conversations(id) ON DELETE CASCADE,
    user_key TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    tools JSONB NOT NULL DEFAULT '[]'::jsonb,
    rounds INT NOT NULL DEFAULT 0,
    llm_source TEXT,
    had_summary BOOLEAN NOT NULL DEFAULT false,
    latency_ms INT NOT NULL DEFAULT 0,
    response TEXT,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS turns_conversation_idx
    ON turns (conversation_id, created_at DESC);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id BIGSERIAL PRIMARY KEY,
    source TEXT NOT NULL,
    content TEXT NOT NULL,
    terms TEXT[] NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS knowledge_source_content_idx
    ON knowledge_chunks (source, content);
"""


class Memory:
    def __init__(self) -> None:
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self.pool = await asyncpg.create_pool(get_settings().database_url, min_size=1, max_size=5)
        async with self.pool.acquire() as conn:
            await conn.execute(CREATE_SQL)

    async def close(self) -> None:
        if self.pool:
            await self.pool.close()

    async def ensure_conversation(self, conversation_id: str | None, user_id: str, channel: str) -> UUID:
        assert self.pool
        cid = UUID(conversation_id) if conversation_id else uuid4()
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO conversations (id,user_id,channel) VALUES ($1,$2,$3) ON CONFLICT (id) DO NOTHING",
                cid, user_id, channel,
            )
        return cid

    async def add_message(self, conversation_id: UUID, role: str, content: str) -> None:
        assert self.pool
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO messages (conversation_id,role,content) VALUES ($1,$2,$3)",
                conversation_id, role, content,
            )
            # `updated_at` doit refleter l'activite reelle : la purge et la
            # recherche de conversation recente s'appuient dessus.
            await conn.execute(
                "UPDATE conversations SET updated_at=now() WHERE id=$1",
                conversation_id,
            )

    async def history(self, conversation_id: UUID, limit: int = 12) -> list[dict[str, str]]:
        assert self.pool
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT role, content FROM messages WHERE conversation_id=$1 ORDER BY created_at DESC LIMIT $2",
                conversation_id, limit,
            )
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]

    async def summary(self, conversation_id: UUID) -> tuple[str, int]:
        """Résumé déjà construit et identifiant du dernier message qu'il couvre."""
        assert self.pool
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT summary, covered_until FROM conversation_summaries "
                "WHERE conversation_id=$1",
                conversation_id,
            )
        if row is None:
            return "", 0
        return row["summary"], int(row["covered_until"])

    async def context(
        self, conversation_id: UUID, window: int = 24
    ) -> tuple[str, list[dict[str, str]]]:
        """Résumé compacté, puis messages non couverts par lui.

        Les messages déjà résumés ne sont jamais renvoyés : ils seraient
        redondants avec le résumé. `window` borne le brut récent."""
        summary, covered = await self.summary(conversation_id)
        assert self.pool
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, role, content FROM messages "
                "WHERE conversation_id=$1 AND id>$2 ORDER BY id DESC LIMIT $3",
                conversation_id, covered, window,
            )
        messages = [
            {"role": row["role"], "content": row["content"]}
            for row in reversed(rows)
        ]
        return summary, messages

    async def to_compact(
        self, conversation_id: UUID, keep: int = 8, limit: int = 30
    ) -> list[dict]:
        """Messages les plus anciens à résumer, en laissant les `keep` derniers."""
        _, covered = await self.summary(conversation_id)
        assert self.pool
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, role, content FROM messages "
                "WHERE conversation_id=$1 AND id>$2 ORDER BY id ASC",
                conversation_id, covered,
            )
        if len(rows) <= keep:
            return []
        return [
            {"id": row["id"], "role": row["role"], "content": row["content"]}
            for row in rows[:-keep][:limit]
        ]

    async def save_summary(
        self, conversation_id: UUID, summary: str, covered_until: int
    ) -> None:
        """Enregistre le résumé ; `covered_until` ne recule jamais."""
        assert self.pool
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO conversation_summaries (conversation_id, summary, covered_until) "
                "VALUES ($1,$2,$3) ON CONFLICT (conversation_id) DO UPDATE "
                "SET summary=EXCLUDED.summary, "
                "covered_until=GREATEST(conversation_summaries.covered_until, EXCLUDED.covered_until), "
                "updated_at=now()",
                conversation_id, summary, covered_until,
            )

    async def purge(
        self,
        days_conversations: int = 30,
        days_turns: int = 90,
        dry_run: bool = False,
    ) -> dict:
        """Supprime les conversations inactives et les traces trop anciennes.

        Une conversation est jugee inactive sur sa derniere activite reelle
        (dernier message), pas sur sa date de creation. Les messages, resumes
        et traces rattaches partent avec elle."""
        assert self.pool
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT c.id FROM conversations c "
                "LEFT JOIN (SELECT conversation_id, max(created_at) AS last "
                "           FROM messages GROUP BY conversation_id) m "
                "  ON m.conversation_id = c.id "
                "WHERE GREATEST(c.updated_at, coalesce(m.last, c.updated_at)) "
                "      < now() - make_interval(days => $1)",
                int(days_conversations),
            )
            ids = [row["id"] for row in rows]
            stale_turns = int(await conn.fetchval(
                "SELECT count(*) FROM turns WHERE created_at < now() - make_interval(days => $1)",
                int(days_turns),
            ))
            if dry_run:
                return {
                    "conversations": len(ids),
                    "traces": stale_turns,
                    "supprime": False,
                }
            if ids:
                await conn.execute(
                    "DELETE FROM messages WHERE conversation_id = ANY($1::uuid[])", ids
                )
                await conn.execute(
                    "DELETE FROM conversations WHERE id = ANY($1::uuid[])", ids
                )
            deleted = await conn.execute(
                "DELETE FROM turns WHERE created_at < now() - make_interval(days => $1)",
                int(days_turns),
            )
        return {
            "conversations": len(ids),
            "traces": stale_turns,
            "traces_supprimees": int(deleted.split()[-1]) if deleted else 0,
            "supprime": True,
        }

    async def summary_view(
        self, conversation_id: UUID | None = None, user_id: str | None = None
    ) -> dict | None:
        """Ce que le contexte retiendra d'une conversation, en lecture seule.

        Sans `conversation_id`, prend la conversation la plus récente de
        `user_id`. Renvoie None si rien ne correspond."""
        assert self.pool
        async with self.pool.acquire() as conn:
            if conversation_id is not None:
                conv = await conn.fetchrow(
                    "SELECT id, user_id, channel, updated_at FROM conversations WHERE id=$1",
                    conversation_id,
                )
            elif user_id:
                conv = await conn.fetchrow(
                    "SELECT id, user_id, channel, updated_at FROM conversations "
                    "WHERE user_id=$1 ORDER BY updated_at DESC LIMIT 1",
                    user_id,
                )
            else:
                return None
            if conv is None:
                return None
            cid = conv["id"]
            summ = await conn.fetchrow(
                "SELECT summary, covered_until, updated_at FROM conversation_summaries "
                "WHERE conversation_id=$1",
                cid,
            )
            covered = int(summ["covered_until"]) if summ else 0
            total = int(await conn.fetchval(
                "SELECT count(*) FROM messages WHERE conversation_id=$1", cid
            ))
            bruts = int(await conn.fetchval(
                "SELECT count(*) FROM messages WHERE conversation_id=$1 AND id>$2",
                cid, covered,
            ))
        return {
            "conversation_id": str(cid),
            "user_id": conv["user_id"],
            "channel": conv["channel"],
            "updated_at": conv["updated_at"].isoformat(),
            "messages_total": total,
            "messages_resumes": total - bruts,
            "messages_bruts": bruts,
            "summary": summ["summary"] if summ else None,
            "summary_updated_at": summ["updated_at"].isoformat() if summ else None,
        }

    async def record_turn(self, conversation_id: UUID | None, trace: dict) -> None:
        """Trace d'un tour : décision prise, outils appelés, latence, erreur.

        Écrite en tâche courante mais jamais bloquante pour la réponse :
        l'appelant enveloppe l'écriture dans un try/except."""
        assert self.pool
        async with self.pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO turns (conversation_id,user_key,channel,text,path,tools,"
                "rounds,llm_source,had_summary,latency_ms,response,error) "
                "VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7,$8,$9,$10,$11,$12)",
                conversation_id,
                trace.get("user_key", ""),
                trace.get("channel", ""),
                trace.get("text", ""),
                trace.get("path", ""),
                json.dumps(trace.get("tools", []), ensure_ascii=False),
                int(trace.get("rounds", 0)),
                trace.get("llm_source"),
                bool(trace.get("had_summary", False)),
                int(trace.get("latency_ms", 0)),
                trace.get("response"),
                trace.get("error"),
            )

    async def forget_user(self, user_id: str) -> int:
        assert self.pool
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id FROM conversations WHERE user_id=$1",
                user_id,
            )
            ids = [row["id"] for row in rows]
            if ids:
                await conn.execute(
                    "DELETE FROM messages WHERE conversation_id = ANY($1)",
                    ids,
                )
                await conn.execute(
                    "DELETE FROM conversations WHERE user_id=$1",
                    user_id,
                )
            return len(ids)

    async def replace_knowledge(self, chunks: list[tuple[str, str, list[str]]]) -> None:
        assert self.pool
        async with self.pool.acquire() as conn:
            await conn.execute("TRUNCATE knowledge_chunks")
            await conn.executemany(
                "INSERT INTO knowledge_chunks (source,content,terms) VALUES ($1,$2,$3)",
                chunks,
            )

    async def search_knowledge(
        self, query: str, limit: int = 5
    ) -> list[tuple[str, str, list[str]]]:
        """Candidats couvrant au moins un terme de la requête.

        Renvoie des tuples (source, content, terms) — le même contrat que
        rag.load_chunks, pour que le re-ranking fin (IDF + bonus titre)
        opère sur la même structure. limit > 0 : top limit (pré-ordre par
        couverture brute). limit <= 0 : tous les candidats."""
        assert self.pool
        terms = {part.lower() for part in query.split() if len(part) > 2}
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("SELECT source, content, terms FROM knowledge_chunks")
        candidates: list[tuple[str, str, list[str]]] = []
        for row in rows:
            row_terms = list(row["terms"] or [])
            if terms.intersection(row_terms):
                candidates.append((row["source"], row["content"], row_terms))
        if limit <= 0:
            return candidates
        # pré-ordre : couverture brute (le rank_chunks raffine ensuite)
        pre = []
        for source, content, row_terms in candidates:
            pre.append((len(terms.intersection(row_terms)), source, content, row_terms))
        pre.sort(key=lambda item: item[0], reverse=True)
        return [(source, content, row_terms) for _, source, content, row_terms in pre[:limit]]
