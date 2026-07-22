"""
    Evaluation harness, measures two things:

    1. Retrieval hit rate (hit@k): for each question, did the chunk from the
        correct source document appear in the top-k retrieved chunks? This
        isolates the retriever from the generator — if retrieval misses, no
        amount of prompting saves the answer.

    2. Answer keyword coverage: does the generated answer mention the terms we'd
        expect a correct answer to contain? A crude proxy for correctness, but it
        catches regressions cheaply without a human in the loop. (A stronger
        version would use an LLM-as-judge; noted as future work.)

    Report both as percentages so a change to chunk size, k, or the prompt can be
    measured instead of guessed.
"""
import json
import os

from src.rag import answer_question
from src.retrieve import retrieve

HERE = os.path.dirname(__file__)


def load_questions():
    with open(os.path.join(HERE, "questions.json"), encoding="utf-8") as f:
        return json.load(f)


def run():
    questions = load_questions()
    retrieval_hits = 0
    answer_hits = 0

    for q in questions:
        hits = retrieve(q["question"])
        sources = {h["source"] for h in hits}
        retrieved_ok = q["expected_source"] in sources
        retrieval_hits += retrieved_ok

        answer, _ = answer_question(q["question"])
        low = answer.lower()
        answer_ok = all(term.lower() in low for term in q["answer_must_mention"])
        answer_hits += answer_ok

        print(f"Q: {q['question']}")
        print(f"   retrieval {'HIT ' if retrieved_ok else 'MISS'} | "
              f"answer {'OK  ' if answer_ok else 'WEAK'}")

    n = len(questions)
    print("\n--- Summary ---")
    print(f"Retrieval hit@{len(hits)}: {retrieval_hits}/{n} = {retrieval_hits / n:.0%}")
    print(f"Answer coverage:    {answer_hits}/{n} = {answer_hits / n:.0%}")


if __name__ == "__main__":
    run()
