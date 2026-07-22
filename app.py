"""Streamlit chat UI. Run with:  streamlit run app.py

Deliberately thin: all the RAG logic lives in src/. The UI just collects a
question, calls the pipeline, and shows the answer plus the exact sources it
was grounded in — so during a demo you can point at where every answer came
from."""
import streamlit as st

from src.rag import answer_question

st.set_page_config(page_title="Lecture RAG", page_icon="🎓")
st.title("Lectures")
st.caption("Ask a question about the lecture material. Answers are grounded in "
           "the source slides and cite where they came from.")

if "history" not in st.session_state:
    st.session_state.history = []

# Streamlit rerun bs on each interaction
for turn in st.session_state.history:
    with st.chat_message(turn["role"]):
        st.markdown(turn["content"])
        if turn.get("sources"):
            with st.expander("Sources used"):
                for s in turn["sources"]:
                    st.markdown(
                        f"**{s['source']}, p.{s['page']}** "
                        f"(distance {s['distance']:.3f})\n\n> {s['text'][:300]}…"
                    )

question = st.chat_input("e.g. What is the bias-variance tradeoff?")
if question:
    st.session_state.history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Retrieving and answering..."):
            answer, hits = answer_question(question)
        st.markdown(answer)
        with st.expander("Sources used"):
            for s in hits:
                st.markdown(
                    f"**{s['source']}, p.{s['page']}** "
                    f"(distance {s['distance']:.3f})\n\n> {s['text'][:300]}…"
                )

    st.session_state.history.append(
        {"role": "assistant", "content": answer, "sources": hits}
    )
