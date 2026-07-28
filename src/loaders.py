"""Document loading strategies.

Each format needs a different extraction approach, but they all answer the same
question: "give me this file's text as a list of (unit_label, text) pairs."
The unit is whatever a natural citable location is for that format -- a page for
PDFs, a slide for PPTX, a sheet for XLSX, a section for DOCX -- so answers can
cite where they came from.

Design: `Loader` is a typing.Protocol (structural typing -- a loader just needs
the right shape, no inheritance required), and LOADERS maps file extension to
the concrete strategy. Adding a format = write a function, add one dict entry.
Nothing else in the pipeline changes.
"""
from typing import Protocol, List, Tuple

Unit = Tuple[str, str]  # (unit_label, text) e.g. ("p.12", "..."), ("slide 4", "...")


class Loader(Protocol):
    """The contract every format loader satisfies."""

    def __call__(self, path: str) -> List[Unit]:
        ...


# --------------------------------------------------------------------------
# PDF -- one unit per page.
# --------------------------------------------------------------------------
def load_pdf(path: str) -> List[Unit]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    out = []
    for i, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        if text:
            out.append((f"p.{i + 1}", text))
    return out


# --------------------------------------------------------------------------
# PPTX -- one unit per slide. Includes speaker notes, which are often the
# richest prose in a deck (slides are bullets; notes are sentences).
# --------------------------------------------------------------------------
def load_pptx(path: str) -> List[Unit]:
    from pptx import Presentation

    prs = Presentation(path)
    out = []
    for i, slide in enumerate(prs.slides):
        parts = []

        for shape in slide.shapes:
            # Text frames: titles, bullets, text boxes.
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    parts.append(t)
            # Tables on slides carry real content -- flatten row-wise.
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))

        # Speaker notes: usually full sentences explaining the slide.
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"[Speaker notes] {notes}")

        text = "\n".join(parts).strip()
        if text:
            out.append((f"slide {i + 1}", text))
    return out


# --------------------------------------------------------------------------
# DOCX -- group paragraphs under their most recent heading, so each unit is a
# semantically coherent section rather than an arbitrary character window.
# --------------------------------------------------------------------------
def load_docx(path: str) -> List[Unit]:
    import docx

    doc = docx.Document(path)
    sections: List[Unit] = []
    current_heading = "start"
    buffer: List[str] = []

    def flush():
        text = "\n".join(buffer).strip()
        if text:
            sections.append((current_heading, text))
        buffer.clear()

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        if para.style.name.startswith("Heading"):
            flush()
            current_heading = text
            buffer.append(text)  # keep the heading in the chunk text for context
        else:
            buffer.append(text)
    flush()

    # Tables live outside the paragraph flow in python-docx.
    for t_i, table in enumerate(doc.tables):
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            sections.append((f"table {t_i + 1}", "\n".join(rows)))

    return sections


# --------------------------------------------------------------------------
# XLSX -- the special case. See notes in the README / conversation: dumping all
# cells as prose embeds terribly. Instead serialise each ROW as a self-describing
# record ("Header: value | Header: value"), so a retrieved chunk is meaningful
# on its own without the reader needing the header row.
# --------------------------------------------------------------------------
def load_xlsx(path: str, rows_per_unit: int = 25) -> List[Unit]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)  # data_only: values, not formulas
    out = []

    for sheet in wb.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            continue

        header = [str(h) if h is not None else "" for h in rows[0]]
        records = []
        for row in rows[1:]:
            if not any(c is not None and str(c).strip() for c in row):
                continue
            pairs = [
                f"{header[i]}: {val}"
                for i, val in enumerate(row)
                if i < len(header) and val is not None and str(val).strip()
            ]
            if pairs:
                records.append(" | ".join(pairs))

        # Group rows into units so each chunk holds several related records.
        for start in range(0, len(records), rows_per_unit):
            block = records[start:start + rows_per_unit]
            label = f"{sheet.title} rows {start + 2}-{start + 1 + len(block)}"
            out.append((label, "\n".join(block)))

    return out


# --------------------------------------------------------------------------
# Registry: extension -> strategy. This IS the strategy pattern in Python.
# --------------------------------------------------------------------------
LOADERS: dict[str, Loader] = {
    ".pdf": load_pdf,
    ".pptx": load_pptx,
    ".docx": load_docx,
    ".xlsx": load_xlsx,
    ".txt": lambda path: [("full", open(path, encoding="utf-8").read())],
}

SUPPORTED = tuple(LOADERS.keys())


def load_document(path: str) -> List[Unit]:
    """Dispatch to the right loader based on file extension."""
    ext = "." + path.rsplit(".", 1)[-1].lower()
    loader = LOADERS.get(ext)
    if loader is None:
        raise ValueError(f"No loader registered for '{ext}'. Supported: {SUPPORTED}")
    return loader(path)
