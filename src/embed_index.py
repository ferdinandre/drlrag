#!/usr/bin/env python3
"""
Embed the chunks.jsonl produced by ingest.py and index them in a vector store.

Key properties:
  * BATCHED embedding -- many chunks per API/model call, not one at a time.
  * RESUMABLE -- skips chunks already indexed (stable ids), so a crash costs
    one batch, not the whole run. Re-running is safe and cheap.
  * Payload carries the chunk TEXT + source path, so retrieval can feed the LLM
    and cite the original file.

Pick a backend at the top. Vector store is Qdrant in embedded/local mode
(disk-backed, no server needed to start; swap to a Qdrant server URL later).

Deps:
  pip install qdrant-client
  # then ONE embedding backend:
  #   local :  pip install sentence-transformers      (free, runs on your GPU)
  #   openai:  pip install openai                      (cloud, per-token cost)
"""

import os
import json
import argparse
from itertools import islice

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
import tiktoken


BACKEND = "openai"
OPENAI_MODEL = "text-embedding-3-small"       # cheap cloud embedder
BATCH_SIZE = 256           # chunks per call (local backend; memory-bound)
MAX_TOKENS_PER_REQUEST = 250_000   # OpenAI cap is 300k, this is a safe margin
MAX_ITEMS_PER_REQUEST = 2048       # OpenAI cap is 2048 inputs per request
MAX_TOKENS_PER_INPUT = 8000        # OpenAI per-input cap is 8191 truncate above
COLLECTION = "company_rag"
QDRANT_PATH = "./qdrant_data"   # local on-disk store

# encoder
_enc = tiktoken.get_encoding("cl100k_base")




def embed_batch(texts: list[str]) -> list[list[float]]:
    """Return one vector per input text. Batched by design."""
    from openai import OpenAI
    client = OpenAI()  # reads OPENAI_API_KEY from env
    resp = client.embeddings.create(model=OPENAI_MODEL, input=texts)
    return [d.embedding for d in resp.data]



def embed_dim() -> int:
    """Figure out vector size by embedding a probe string once."""
    return len(embed_batch(["dimension probe"])[0])


#helper functions
def batched(iterable, n):
    it = iter(iterable)
    while chunk := list(islice(it, n)):
        yield chunk

def count_tokens(text: str) -> int:
    return len(_enc.encode(text))


def truncate_to_tokens(text: str, max_tok: int) -> str:
    """Keep any single input under the per-input limit."""
    if count_tokens(text) <= max_tok:
        return text
    if _enc is not None:
        return _enc.decode(_enc.encode(text)[:max_tok])
    return text[: (max_tok - 1) * 3]   # heuristic path (count_tokens adds +1)


def embedding_text(r):
    """The string actually sent to the embedder. Prepends the source path (and
    sheet) so folder/file names like 'Office GUI' shape the vector -- otherwise
    that signal lives only in the payload and never influences retrieval."""
    ctx = r.get("path", "").replace("/", " > ").replace("\\", " > ")
    parts = []
    if ctx:
        parts.append(f"Source: {ctx}")
    if r.get("sheet"):
        parts.append(f"Sheet: {r['sheet']}")
    parts.append(r["text"])
    return "\n".join(parts)


def token_batches(rows):
    """Yield batches bounded by BOTH a token budget and an item count."""
    batch, tok = [], 0
    for r in rows:
        r["embed_text"] = truncate_to_tokens(r["embed_text"], MAX_TOKENS_PER_INPUT)
        t = count_tokens(r["embed_text"])
        # flush if adding this row would breach either cap
        if batch and (tok + t > MAX_TOKENS_PER_REQUEST
                      or len(batch) >= MAX_ITEMS_PER_REQUEST):
            yield batch
            batch, tok = [], 0
        batch.append(r)
        tok += t
    if batch:
        yield batch


def point_id(str_id: str) -> int:
    """Qdrant ids must be uint64 or UUID. Our 16-hex-char ids fit in 64 bits."""
    return int(str_id, 16)


def read_chunks(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                r = json.loads(line)
                r["embed_text"] = embedding_text(r)   # path-prefixed text for the vector
                yield r


# ---- main --------------------------------------------------------------------
def run(jsonl_path, resume=True):
    url = os.environ.get("QDRANT_URL")
    client = QdrantClient(url=url) if url else QdrantClient(path=QDRANT_PATH)
    print("Starting")
    if not client.collection_exists(COLLECTION):
        dim = embed_dim()
        print(f"Current embedding dimension: {dim}")
        client.create_collection(
            COLLECTION,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )
        print(f"created collection {COLLECTION!r} (dim={dim})")

    # OpenAI has a hard per-request token cap -> batch by token budget.
    batches = token_batches(read_chunks(jsonl_path))

    embedded = skipped = 0
    for batch in batches:
        ids = [point_id(r["id"]) for r in batch]

        if resume:
            existing = {p.id for p in client.retrieve(COLLECTION, ids=ids)}
            keep = [(r, pid) for r, pid in zip(batch, ids) if pid not in existing]
            skipped += len(batch) - len(keep)
        else:
            keep = list(zip(batch, ids))
        if not keep:
            continue

        vectors = embed_batch([r["embed_text"] for r, _ in keep])
        points = [
            PointStruct(
                id=pid,
                vector=vec,
                payload={  #these are important for context later
                    "text": r["text"],
                    "path": r["path"],
                    "source_zip": r["source_zip"],
                    "filetype": r["filetype"],
                    "chunk_index": r["chunk_index"],
                    "str_id": r["id"],
                },
            )
            for (r, pid), vec in zip(keep, vectors)
        ]
        client.upsert(COLLECTION, points=points)
        embedded += len(points)
        print(f"  embedded {embedded}  (skipped {skipped})", end="\r")

    print(f"\ndone. embedded {embedded}, skipped {skipped} (already indexed).")
    return client


def search(client, query, k=5):
    qv = embed_batch([query])[0]
    hits = client.query_points(COLLECTION, query=qv, limit=k, with_payload=True).points
    for h in hits:
        p = h.payload
        print(f"\n[{h.score:.3f}] {p['path']}")
        print("   " + p["text"][:200].replace("\n", " "))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("jsonl", nargs="?", default="chunks.jsonl")
    ap.add_argument("--no-resume", action="store_true", help="re-embed everything")
    ap.add_argument("--query", help="run a test search instead of indexing")
    args = ap.parse_args()

    if args.query:
        url = os.environ.get("QDRANT_URL")
        c = QdrantClient(url=url) if url else QdrantClient(path=QDRANT_PATH)
        search(c, args.query)
    else:
        run(args.jsonl, resume=not args.no_resume)