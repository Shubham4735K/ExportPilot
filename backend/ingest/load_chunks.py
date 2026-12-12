"""Load data/processed/chunks.jsonl and 384-d embeddings into PostgreSQL (migrations/001_init.sql)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from app.retrieval.embeddings import Embedder, get_embedder
from app.retrieval.search import DEFAULT_CHUNKS_PATH, load_chunks_jsonl


def load_into_postgres(
    chunks_path: Path,
    database_url: str,
    *,
    embedder: Embedder | None = None,
    truncate: bool = True,
) -> int:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required to load chunks into Postgres; install exportpilot[db]") from exc

    chunks = load_chunks_jsonl(chunks_path)
    if not chunks:
        return 0
    emb = embedder or get_embedder()
    vectors = emb.embed_passages([c.embed_text or c.text for c in chunks])

    with psycopg.connect(database_url) as conn, conn.cursor() as cur:
        if truncate:
            cur.execute("TRUNCATE TABLE chunks RESTART IDENTITY")
        sql = (
            "INSERT INTO chunks (id, source_doc, scheme, section_path, page_from, page_to, text, embedding) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)"
        )
        rows = [
            (
                c.id,
                c.source_doc,
                c.scheme,
                c.section_path,
                c.page_from,
                c.page_to,
                c.text,
                "[" + ",".join(f"{float(v):.6f}" for v in vectors[i]) + "]",
            )
            for i, c in enumerate(chunks)
        ]
        cur.executemany(sql, rows)
        cur.execute("SELECT setval(pg_get_serial_sequence('chunks', 'id'), COALESCE(MAX(id), 1)) FROM chunks")
        conn.commit()
    return len(chunks)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Load chunks.jsonl into PostgreSQL chunks table")
    ap.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS_PATH)
    ap.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    args = ap.parse_args(argv)
    if not args.database_url:
        print("ERROR: DATABASE_URL is not set", file=sys.stderr)
        return 1
    n = load_into_postgres(args.chunks, args.database_url)
    print(f"Loaded {n} chunks into PostgreSQL")
    return 0


if __name__ == "__main__":
    sys.exit(main())
