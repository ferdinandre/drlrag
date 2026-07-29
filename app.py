"""Streamlit chat UI. Run with:  streamlit run app.py

Deliberately thin: all the RAG logic lives in src/. The UI just collects a
question, calls the pipeline, and shows the answer plus the exact sources it
was grounded in — so during a demo you can point at where every answer came
from."""
import streamlit as st
import cv2
from src.rag import answer_question

st.set_page_config(page_title="CargoNET Chatbot", page_icon="📦", layout="wide")
st.title("Cargonet chatbot")
st.caption("Ask any question about cargonet")

image = cv2.imread("cargonet_logo.webp")
rgb_image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
st.image(rgb_image)

header = cv2.imread("Header-cargoNET.webp")
rgb_header = cv2.cvtColor(header, cv2.COLOR_RGB2BGR)
st.image(rgb_header)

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
                        f"**{s['source']}"
                    )

question = st.chat_input("")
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
                    f"**{s['source']}** "
                )

    st.session_state.history.append(
        {"role": "assistant", "content": answer, "sources": hits}
    )
