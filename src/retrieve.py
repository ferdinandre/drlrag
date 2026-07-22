"""Retrieval: turn a question into an embedding and pull the most similar
chunks from the vector store."""
import chromadb
from openai import OpenAI

import config

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


def retrieve(question, k=config.TOP_K):
    #Return the top-k chunks as a list of dicts: text, source, page, distance.
    q_vec = _get_client().embeddings.create(
        model=config.EMBED_MODEL, input=[question]
    ).data[0].embedding

    chroma = chromadb.PersistentClient(path=config.CHROMA_DIR)
    collection = chroma.get_collection(config.COLLECTION_NAME)
    res = collection.query(query_embeddings=[q_vec], n_results=k)

    hits = []
    for doc, meta, dist in zip(
        res["documents"][0], res["metadatas"][0], res["distances"][0]
    ):
        hits.append({
            "text": doc,
            "source": meta["source"],
            "page": meta["page"],
            "distance": dist,
        })
    return hits
