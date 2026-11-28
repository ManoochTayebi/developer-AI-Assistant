"""Exact cosine search is sufficient for this deliberately small corpus."""
import hashlib
import math
import os
import re
from collections import Counter

import httpx
import psycopg

from demo.git import ROOT


def documents():
    for path in sorted((ROOT / "knowledge").glob("*/*")):
        if path.suffix not in {".md", ".py"}:
            continue
        team = "orders" if path.stem == "orders_private" else "*"
        for i, chunk in enumerate(path.read_text().strip().split("\n\n")):
            yield f"{path.relative_to(ROOT)}#{i + 1}", team, chunk


def tokens(value):
    return re.findall(r"[a-z0-9_]+", value.lower())


def embedding(value):
    if os.getenv("EMBEDDING_MODE", os.getenv("LLM_MODE", "mock")) == "live":
        result = httpx.post(os.getenv("OLLAMA_URL", "http://localhost:11434") + "/api/embed",
                            json={"model": os.getenv("EMBEDDING_MODEL", "all-minilm"), "input": value}, timeout=120)
        result.raise_for_status()
        return result.json()["embeddings"][0]
    vector = [0.0] * 96
    for word in tokens(value):
        vector[int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big") % len(vector)] += 1
    norm = math.sqrt(sum(n*n for n in vector)) or 1
    return [n/norm for n in vector]


def index_key():
    mode = os.getenv("EMBEDDING_MODE", os.getenv("LLM_MODE", "mock"))
    return "hash-96" if mode == "mock" else os.getenv("EMBEDDING_MODEL", "all-minilm")


def ingest():
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("""CREATE TABLE IF NOT EXISTS chunks
            (source text, team text, body text, model text, embedding vector, PRIMARY KEY (model, source))""")
        conn.execute("DELETE FROM chunks WHERE model=%s", (index_key(),))
        for source, team, body in documents():
            conn.execute("INSERT INTO chunks VALUES (%s,%s,%s,%s,%s::vector)",
                         (source, team, body, index_key(), str(embedding(body))))


def search(query, team):
    vector = embedding(query)
    if os.getenv("DATABASE_URL"):
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            rows = conn.execute("""SELECT source,body FROM chunks
                WHERE team IN ('*',%s) AND model=%s
                ORDER BY (1-(embedding <=> %s::vector)) +
                ts_rank(to_tsvector('simple',body),plainto_tsquery('simple',%s)) DESC,source LIMIT 4""",
                                (team, index_key(), str(vector), query)).fetchall()
    else:
        def score(body):
            return sum(x*y for x, y in zip(embedding(body), vector)) + len(set(tokens(query)) & set(tokens(body))) / 10
        ranked = sorted(((score(body), source, body) for source, acl, body in documents() if acl in ("*", team)),
                        reverse=True)
        rows = [(source, body) for _, source, body in ranked[:4]]
    return [{"source": source, "text": body} for source, body in rows]
