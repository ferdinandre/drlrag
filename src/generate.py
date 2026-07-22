"""
Generation: feed retrieved chunks to the LLM and get a grounded answer.

The system prompt does two things that matter for a RAG system:
  1. Forces the model to answer from the provided context.
  2. Tells it to say when the context doesn't contain the answer, so its able to say idk

"""
from openai import OpenAI

import config

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


SYSTEM_PROMPT = """You are a study assistant that answers questions about \
university lecture material. Answer using ONLY the context provided below. \
If the answer is not in the context, say so plainly rather than guessing. \
Cite the source and page for each claim, like [source, p.N]."""


def build_context(hits):
    #Formatd retrieved chunks into a numbered context block with source tags.
    blocks = []
    for h in hits:
        blocks.append(f"[{h['source']}, p.{h['page']}]\n{h['text']}")
    return "\n\n---\n\n".join(blocks)


def generate(question, hits):
    context = build_context(hits)
    user_msg = f"Context:\n\n{context}\n\nQuestion: {question}"

    resp = _get_client().chat.completions.create(
        model=config.CHAT_MODEL,
        temperature=config.TEMPERATURE,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    )
    return resp.choices[0].message.content
