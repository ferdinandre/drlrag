"""Central configuration. Everything tunable lives here so the rest of the
code stays clean and experiments are one edit away."""
from dotenv import load_dotenv

load_dotenv()


CORPUS_DIR = "corpus"          # lecture PDFs
SAMPLE_CORPUS_DIR = "sample_corpus"  # tiny fake docs, committed, so the repo runs out of the box

# --- Chunking ---
# Slides are short per page, but a page can still hold too much for one embedding.
# For now I use character based chunking, can be extended to pdf based later.
CHUNK_SIZE = 1000       # characters per chunk
CHUNK_OVERLAP = 150     # characters shared between neighbouring chunks to not lose continuity


EMBED_MODEL = "text-embedding-3-small"   # cheap, 1536-dim, good enough for lecture text
EMBED_BATCH = 64                         # how many chunks per embeddings API call


CHROMA_DIR = "chroma_db"    # on-disk persistence (gitignored)
COLLECTION_NAME = "lectures"


TOP_K = 5   # how many chunks to feed the LLM as context

CHAT_MODEL = "gpt-4o-mini"   
TEMPERATURE = 0.1            # low: we want grounded answers, not hallicnations
