"""
    The RAG entry point: retrieve, then generate. One function the UI and the
    eval harness both call, so there's a single source of truth for the pipeline.
"""
from src.retrieve import retrieve
from src.generate import generate

import config
import sqlite3
from metadatadb import answer_structural

# open once, reuse. check_same_thread=False bc streamlit runs in threads
_con = sqlite3.connect(config.METADATA_DB, check_same_thread=False)

def answer_question(question, k=None):
    structured = answer_structural(_con, question)
    if structured is not None:
        return structured, [{"source": "document metadata", "text": structured}]
    hits = retrieve(question, k=k) if k else retrieve(question)
    answer = generate(question, hits)
    return answer, hits


#TODO 
# periodic re-ingestion to keep up-to-date
# ingest code repos too (can start my own test repos) -> clone reop. ingest -> deete repo (to save space)
# MAKE SEPARATE CHATS maybe?
