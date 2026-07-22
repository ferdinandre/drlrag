Lecture RAG — Question Answering over Lecture Slides

A retrieval-augmented generation (RAG) system that answers questions about
university lecture material. Ask a question, get an answer grounded in the
source slides — with citations pointing to the exact file and page.

Built to run fully locally against a private corpus, using a cloud LLM API for
embeddings and generation.

What it does

1. Ingest: reads PDF/TXT lecture files, splits them into overlapping
   chunks, embeds each chunk, and stores them in a local vector database with
   source + page metadata. This only runs once, or if the corpus changes
2. Retrieve: embeds the user's question and pulls the most similar chunks.
3. Generate: feeds those chunks to an LLM with a prompt that forces it to
   answer only from the retrieved context and to cite its sources.
4. Evaluate: a small harness measures retrieval hit rate and answer
   quality so changes can be measured, not guessed. Could be imporved

Architecture
```
question
   │
   ├─► embed query ──► vector search (Chroma) ──► top-k chunks (+ source/page)
   │                                                      │
   └──────────────────────────────────────────────────►  LLM (grounded prompt)
                                                          │
                                                          ▼
                                              answer with [source, p.N] citations ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎  ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ ‎ 
```

| Component   | Choice                        | Why                                         |
|-------------|-------------------------------|---------------------------------------------|
| Chunking    | char window + overlap         | Keeps facts whole across chunk boundaries   |
| Embeddings  | OpenAI `text-embedding-3-small` | Cheap, solid quality for text             |
| Vector store| Chroma (persistent, on disk)  | Zero-setup, survives restarts               |
| Generation  | OpenAI `gpt-4o-mini`          | Fast and cheap; provider-swappable          |

Design decisions worth calling out

- Source citations are first-class. Every chunk carries its filename and
  page, so answers can point back to the slide they came from. This makes
  it easier to identify hallucinations.
- Grounded prompting. The system prompt instructs the model to answer only
  from context and to say "I don't know" when the context lacks the answer
  reducing hallucination.
- Provider-agnostic boundary. Generation is isolated in `src/generate.py`,
  switching from OpenAI to Anthropic or smth else is a localized change, not a rewrite.
- `eval/` reports retrieval hit@k separately
  from answer quality, so a regression in either is visible.

How to set up

```bash
pip install -r requirements.txt
cp .env.example .env      # then paste your OpenAI API key into .env
```

Run it

Out of the box, against the committed sample corpus:

```bash
python -m src.ingest --sample     # ingest the sample corpus thats just two short texts
streamlit run app.py              # Run the UI
python -m eval.run_eval           # print retrieval + answer metrics
```

Against your own pdfs if you want to:

```bash
# drop your PDFs into corpus/
python -m src.ingest
streamlit run app.py
```

A note on the corpus

The `corpus/` folder is `.gitignore`d. The pdf-s i ingested into it locally are copyrighted material,
im not gonna upload it to github. I am happy to do a demonstration with screen sharing as I can run it locally legally.


Room for improvement:

Right now I do character based chunking, this might cut words in half, better alternative: token based chunking
Could also use another LLM as a judge for evaluation 
Use a cross-encoder with question+chunk = relevance score instead of only precomputed embeddings
Rn the search is only meaning focused, could do a keyword based search too
