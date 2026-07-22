"""
    The RAG entry point: retrieve, then generate. One function the UI and the
    eval harness both call, so there's a single source of truth for the pipeline.
"""
from src.retrieve import retrieve
from src.generate import generate


def answer_question(question, k=None):
    hits = retrieve(question, k=k) if k else retrieve(question)
    answer = generate(question, hits)
    return answer, hits
