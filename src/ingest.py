"""
    Ingestion pipeline: read documents -> chunk -> embed -> store.

    Run once or whenever the corpus changes

    Each chunk is stored with metadata (source filename + page number) so answers
    can cite exactly where they came from, so it can be verified if they seem sus
"""
import argparse
import os
import sys

import chromadb
from openai import OpenAI
from pypdf import PdfReader

import config

# the client is only created when first needed, so the module can be
# imported (and its pure functions tested) without an API key present.
_client = None


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI()  # i use openAs endpoint bc it offers both embedding and inference
    return _client


def read_document(path):
    """Return a list of (page_number, text) for a .pdf or .txt file."""
    if path.lower().endswith(".pdf"):
        reader = PdfReader(path)
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
    if path.lower().endswith(".txt"):
        with open(path, "r", encoding="utf-8") as f:
            return [(1, f.read())]
    return []


def chunk_text(text, size=config.CHUNK_SIZE, overlap=config.CHUNK_OVERLAP):
    #overlap gives facts more chance to not be cut between two chunks

    text = " ".join(text.split())
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        end = start + size
        chunks.append(text[start:end])
        start += size - overlap
    return chunks


def embed(texts):
    #Embed a list of strings, batched to keep API calls efficient.
    vectors = []
    for i in range(0, len(texts), config.EMBED_BATCH):
        batch = texts[i:i + config.EMBED_BATCH]
        resp = _get_client().embeddings.create(model=config.EMBED_MODEL, input=batch)
        vectors.extend(d.embedding for d in resp.data)
    return vectors


def ingest(corpus_dir):
    files = [
        os.path.join(corpus_dir, f)
        for f in sorted(os.listdir(corpus_dir))
        if f.lower().endswith((".pdf", ".txt"))
    ]
    if not files:
        print(f"No .pdf or .txt files found in '{corpus_dir}/'. Add some and re-run.")
        sys.exit(1)

    # Build the full list of chunks + metadata first, then embed in batches.
    ids, documents, metadatas = [], [], []
    for path in files:
        name = os.path.basename(path)
        for page_num, page_text in read_document(path):
            for j, chunk in enumerate(chunk_text(page_text)):
                ids.append(f"{name}:p{page_num}:c{j}")
                documents.append(chunk)
                metadatas.append({"source": name, "page": page_num})
        print(f"  read {name}")

    print(f"Embedding {len(documents)} chunks from {len(files)} file(s)...")
    embeddings = embed(documents)

    # Fresh collection each run so re-ingesting doesn't create duplicates.
    chroma = chromadb.PersistentClient(path=config.CHROMA_DIR)
    try:
        chroma.delete_collection(config.COLLECTION_NAME)
    except Exception:
        pass
    collection = chroma.create_collection(config.COLLECTION_NAME)
    collection.add(ids=ids, embeddings=embeddings, documents=documents, metadatas=metadatas)

    print(f"Done. Stored {len(documents)} chunks in '{config.CHROMA_DIR}/'.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true",
                        help="ingest the committed sample corpus instead of your real one")
    args = parser.parse_args()
    ingest(config.SAMPLE_CORPUS_DIR if args.sample else config.CORPUS_DIR)
