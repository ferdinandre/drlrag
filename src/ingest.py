#!/usr/bin/env python3
"""
    Corpus ingestion for a RAG pipeline.

    Walks a set of zip files (each with nested folders), pulls text out of every
    Excel / Word / OneNote document, OCRs any embedded screenshots, chunks the
    result, and writes a normalized JSONL file.

    Design choices worth knowing:
    * Files are read *from inside the zip* as in-memory bytes. Nothing is
        extracted to disk, so the whole corpus never has to fit on one machine --
        only one file is in memory at a time.
    * The output is a plain JSONL of chunks. Embedding/indexing is a separate step that reads this file.
"""

import io
import os
import json
import zipfile
import hashlib
import argparse
import atexit
import tempfile
import subprocess
from pathlib import Path

# ---- optional deps: fail loudly only when actually needed --------------------
try:
    import openpyxl
except ImportError:
    openpyxl = None
try:
    import docx  # python-docx
except ImportError:
    docx = None
try:
    from PIL import Image
    import pytesseract
except ImportError:
    Image = None
    pytesseract = None
try:
    from pyOneNote.OneDocument import OneDocment  # note: library's own spelling
except ImportError:
    OneDocment = None

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".emf", ".wmf"}
MIN_OCR_CHARS = 3          # ignore OCR output shorter than this (noise)
OCR_ENABLED = True         # flip to False to skip screenshots entirely (faster/cheaper)


# ==============================================================================
# OCR helper
# ==============================================================================
def ocr_image(img_bytes: bytes) -> str:
    """Best-effort OCR. Returns '' on any failure so one bad image can't kill a run."""
    if not (OCR_ENABLED and Image and pytesseract):
        return ""
    try:
        img = Image.open(io.BytesIO(img_bytes))
        # EMF/WMF (common in pasted Office screenshots) aren't readable by PIL; skip them.
        if img.format in (None, "WMF", "EMF"):
            return ""
        text = pytesseract.image_to_string(img)
        text = text.strip()
        return text if len(text) >= MIN_OCR_CHARS else ""
    except Exception:
        return ""


def _images_from_office_zip(file_bytes: bytes, media_prefix: str) -> list[bytes]:
    """Office files are zips; embedded pictures live under e.g. xl/media/ or word/media/."""
    out = []
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            for name in z.namelist():
                if name.startswith(media_prefix) and Path(name).suffix.lower() in IMAGE_EXTS:
                    out.append(z.read(name))
    except Exception:
        pass
    return out


# ==============================================================================
# Per-format extractors  ->  each returns a single plain-text string
# ==============================================================================
def extract_xlsx(file_bytes: bytes) -> str:
    if openpyxl is None:
        return ""
    parts = []
    # data_only=True -> cached computed values instead of formula strings.
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception:
        return ""
    for ws in wb.worksheets:
        parts.append(f"### sheet: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c not in (None, "")]
            if cells:
                parts.append(" | ".join(cells))
    wb.close()

    # embedded screenshots
    for i, img in enumerate(_images_from_office_zip(file_bytes, "xl/media/")):
        t = ocr_image(img)
        if t:
            parts.append(f"[screenshot {i} OCR]\n{t}")
    return "\n".join(parts)


def extract_docx(file_bytes: bytes) -> str:
    if docx is None:
        return ""
    parts = []
    try:
        d = docx.Document(io.BytesIO(file_bytes))
    except Exception:
        return ""
    for p in d.paragraphs:
        if p.text.strip():
            parts.append(p.text)
    for tbl in d.tables:
        for row in tbl.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    for i, img in enumerate(_images_from_office_zip(file_bytes, "word/media/")):
        t = ocr_image(img)
        if t:
            parts.append(f"[screenshot {i} OCR]\n{t}")
    return "\n".join(parts)


def extract_one(file_bytes: bytes) -> str:
    """OneNote .one via pyOneNote. This is the fragile one -- see notes in the reply."""
    if OneDocment is None:
        return ""
    parts = []
    try:
        doc = OneDocment(io.BytesIO(file_bytes))
        data = doc.get_json()
    except Exception:
        return ""

    # text: walk property sets, collect any RichEditTextUnicode runs
    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "RichEditTextUnicode" and isinstance(v, str) and v.strip():
                    parts.append(v)
                else:
                    walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(data.get("properties", []))

    # embedded images -> OCR
    for i, (guid, f) in enumerate(data.get("files", {}).items()):
        ext = ("." + f.get("extension", "").lstrip(".")).lower()
        if ext in IMAGE_EXTS:
            try:
                img_bytes = bytes.fromhex(f["content"])
            except Exception:
                continue
            t = ocr_image(img_bytes)
            if t:
                parts.append(f"[onenote image {i} OCR]\n{t}")
    return "\n".join(parts)


_word_app = None   # reused across the whole run so Word starts once, not per file


def _get_word():
    """Lazily start one hidden Word instance (Windows, needs pywin32 + Word)."""
    global _word_app
    if _word_app is None:
        import win32com.client  # imported lazily: absent on Linux -> caller falls back
        _word_app = win32com.client.Dispatch("Word.Application")
        _word_app.Visible = False
        atexit.register(_quit_word)
    return _word_app


def _quit_word():
    global _word_app
    if _word_app is not None:
        try:
            _word_app.Quit()
        except Exception:
            pass
        _word_app = None


def _doc_to_docx_bytes(doc_bytes: bytes) -> bytes | None:
    """Convert legacy .doc bytes to .docx bytes.

    Primary : Microsoft Word via win32com directly -- uses whatever pywin32 is
              already in your environment (no version pin, unlike doc2docx).
    Fallback: headless LibreOffice -- cross-platform, no Word needed; used
              automatically if win32com/Word is unavailable (e.g. a Linux box)
              or the Word conversion fails.
    Returns None if both routes fail.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        src = os.path.abspath(os.path.join(tmp, "in.doc"))
        dst = os.path.abspath(os.path.join(tmp, "in.docx"))
        with open(src, "wb") as f:
            f.write(doc_bytes)

        # primary: drive installed Word through COM
        try:
            word = _get_word()
            d = word.Documents.Open(src)
            try:
                d.SaveAs2(dst, FileFormat=16)   # 16 = wdFormatDocumentDefault (.docx)
            finally:
                d.Close(False)
            if os.path.exists(dst):
                with open(dst, "rb") as f:
                    return f.read()
        except Exception:
            pass  # fall through to LibreOffice

        # fallback: LibreOffice headless
        try:
            subprocess.run(
                ["soffice", "--headless",
                 f"-env:UserInstallation=file://{os.path.join(tmp, 'lo')}",
                 "--convert-to", "docx", "--outdir", tmp, src],
                check=True, capture_output=True, timeout=180)
            if os.path.exists(dst):
                with open(dst, "rb") as f:
                    return f.read()
        except Exception:
            pass
        return None


def extract_doc(file_bytes: bytes) -> str:
    """Legacy .doc (Word 97-2003): convert to .docx, then reuse extract_docx
    so paragraphs, tables, AND embedded-screenshot OCR all work the same way."""
    docx_bytes = _doc_to_docx_bytes(file_bytes)
    if not docx_bytes:
        return ""
    return extract_docx(docx_bytes)


EXTRACTORS = {
    ".xlsx": extract_xlsx,
    ".xlsm": extract_xlsx,
    ".docx": extract_docx,
    ".doc":  extract_doc,
    ".one":  extract_one,
}


# ==============================================================================
# Chunking
# ==============================================================================
def chunk_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    """Simple word-based sliding window. Swap for a token-aware splitter later if needed."""
    words = text.split()
    if not words:
        return []
    chunks, step = [], max(1, size - overlap)
    for start in range(0, len(words), step):
        window = words[start:start + size]
        if window:
            chunks.append(" ".join(window))
        if start + size >= len(words):
            break
    return chunks


# ==============================================================================
# Driver
# ==============================================================================
def iter_documents(zip_paths):
    """Yield (source_zip, internal_path, ext, file_bytes) for every supported doc."""
    for zp in zip_paths:
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                ext = Path(info.filename).suffix.lower()
                if ext in EXTRACTORS:
                    yield Path(zp).name, info.filename, ext, z.read(info)


def xlsx_chunks(file_bytes, rows_per_chunk=40):
    """Sheet-aware chunks: never cross a sheet boundary; each chunk carries the
    sheet name + column header so it stays self-describing for the embedder."""
    if openpyxl is None:
        return []
    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    except Exception:
        return []
    out = []
    for ws in wb.worksheets:
        rows = []
        for r in ws.iter_rows(values_only=True):
            cells = [("" if c is None else str(c)) for c in r]
            if any(c.strip() for c in cells):
                rows.append(cells)
        if not rows:
            continue
        header = " | ".join(c for c in rows[0] if c.strip())
        body = rows[1:] or rows
        for i in range(0, len(body), rows_per_chunk):
            lines = [" | ".join(c for c in row if c.strip()) for row in body[i:i + rows_per_chunk]]
            text = f"[sheet: {ws.title}]\ncolumns: {header}\n" + "\n".join(lines)
            out.append({"text": text, "sheet": ws.title})
    wb.close()
    return out


def build_chunks(ext, blob, chunk_size, overlap):
    """Return a list of {text, sheet} dicts for one document.

    Spreadsheets are chunked sheet-by-sheet (each chunk carries its sheet name +
    header), plus one chunk per OCR'd embedded screenshot. Everything else is
    extracted to a single string and split by the generic word-window chunker.
    """
    if ext in (".xlsx", ".xlsm"):
        chunks = xlsx_chunks(blob)                      # sheet-aware, already chunked
        for j, img in enumerate(_images_from_office_zip(blob, "xl/media/")):
            t = ocr_image(img)                          # keep the screenshot OCR
            if t:
                chunks.append({"text": f"[screenshot {j} OCR]\n{t}", "sheet": None})
        return chunks

    text = EXTRACTORS[ext](blob)                         # docx / one -> one string
    return [{"text": t, "sheet": None}
            for t in chunk_text(text, chunk_size, overlap)]


def run(zip_paths, out_path, chunk_size, overlap):
    stats = {"docs": 0, "empty": 0, "chunks": 0, "by_type": {}}
    with open(out_path, "w", encoding="utf-8") as out:
        for src_zip, internal, ext, blob in iter_documents(zip_paths):
            stats["docs"] += 1
            stats["by_type"][ext] = stats["by_type"].get(ext, 0) + 1

            chunks = build_chunks(ext, blob, chunk_size, overlap)
            if not chunks:                               # nothing extracted (likely image-only)
                stats["empty"] += 1
                print(f"  [empty] {internal}")
                continue

            for i, ch in enumerate(chunks):
                cid = hashlib.sha1(f"{src_zip}/{internal}/{i}".encode()).hexdigest()[:16]
                out.write(json.dumps({
                    "id": cid,
                    "source_zip": src_zip,
                    "path": internal,       # nested folder path, kept for citations
                    "filetype": ext,
                    "chunk_index": i,
                    "sheet": ch.get("sheet"),   # sheet name for xlsx, else None
                    "text": ch["text"],
                }, ensure_ascii=False) + "\n")
                stats["chunks"] += 1
            print(f"  [ok]    {internal}  ({stats['by_type'][ext]})")
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Ingest zipped Office/OneNote corpus into JSONL chunks.")
    ap.add_argument("zips", nargs="+", help="paths to the .zip files")
    ap.add_argument("-o", "--out", default="chunks.jsonl")
    ap.add_argument("--chunk-size", type=int, default=1000, help="words per chunk")
    ap.add_argument("--overlap", type=int, default=150, help="word overlap between chunks")
    ap.add_argument("--no-ocr", action="store_true", help="skip screenshot OCR (faster)")
    args = ap.parse_args()

    if args.no_ocr:
        OCR_ENABLED = False

    s = run(args.zips, args.out, args.chunk_size, args.overlap)
    print("\n" + "=" * 60)
    print(f"documents processed : {s['docs']}")
    print(f"  empty (no text)   : {s['empty']}   <-- watch this: likely image-only files")
    print(f"  by type           : {s['by_type']}")
    print(f"chunks written      : {s['chunks']}  ->  {args.out}")