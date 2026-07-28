#!/usr/bin/env python3
"""Retrieval: turn a question into an embedding and pull the most similar
chunks from the vector store."""
#import chromadb
from openai import OpenAI
import os

import config

from qdrant_client import QdrantClient
from src.embed_index import embed_batch

_client = None
def _qdrant():
    global _client
    if _client is None:
        url = os.environ.get("QDRANT_URL")
        _client = QdrantClient(url=url) if url else QdrantClient(path=config.QDRANT_DIR)
    return _client


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


#def retrieve(question, k=config.TOP_K):
#   #Return the top-k chunks as a list of dicts: text, source, page, distance.
#   q_vec = _get_client().embeddings.create(
#       model=config.EMBED_MODEL, input=[question]
#   ).data[0].embedding
#
#   chroma = chromadb.PersistentClient(path=config.CHROMA_DIR)
#   collection = chroma.get_collection(config.COLLECTION_NAME)
#   res = collection.query(query_embeddings=[q_vec], n_results=k)
#
#   hits = []
#   for doc, meta, dist in zip(
#       res["documents"][0], res["metadatas"][0], res["distances"][0]
#   ):
#       hits.append({
#           "text": doc,
#           "source": meta["source"],
#           "page": meta["page"],
#           "distance": dist,
#       })
#   return hits


def retrieve(question, k=config.TOP_K):
    q_vec = embed_batch([question])[0]
    res = _qdrant().query_points(
        config.COLLECTION_NAME, query=q_vec, limit=k, with_payload=True
    ).points

    hits = []
    for h in res:
        p = h.payload
        hits.append({
            "text": p["text"],
            "source": p.get("path") or p.get("source_zip"),
            "chunk_index": p.get("chunk_index"),
            "score": h.score,
        })
    return hits