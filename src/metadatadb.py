# builds a little sqlite db with info about each file (path, folder, version, date, sheets)
# the vector search cant do "how many" / "what folders are there" / "latest version" type stuff
# so we keep this on the side and answer those questions from here instead
# no embeddings or ai here, just reading the zips

import io
import os
import re
import sqlite3
import zipfile
import argparse
from pathlib import Path

try:
    import openpyxl
except ImportError:
    openpyxl = None

DOC_EXTS = {".xlsx", ".xlsm", ".docx", ".doc", ".one"}   # same types the ingest script handles


# tries to find a version in the path/filename
# gives back (label, sortkey). sortkey is padded so text sorting still works like numbers
def parse_version(path: str):
    m = re.search(r'[_\-/ ]r(\d+)\b', path, re.I)             # rNNN like r700
    if m:
        return f"r{m.group(1)}", _pad([m.group(1)])
    m = re.search(r'\bv?(\d+(?:\.\d+)+)\b', path)             # 1.2.3 / v2.0
    if m:
        return m.group(0), _pad(m.group(1).split("."))
    return None, None


# pad every number to 6 digits so "9" doesnt end up bigger than "700" when compared as text
def _pad(parts):
    return ".".join(p.zfill(6) for p in parts)


def _zip_date(info: zipfile.ZipInfo) -> str:
    y, mo, d = info.date_time[:3]
    return f"{y:04d}-{mo:02d}-{d:02d}"


# just the sheet names, read_only so it doesnt load the whole workbook
def _sheet_names(blob: bytes) -> list[str]:
    if openpyxl is None:
        return []
    try:
        wb = openpyxl.load_workbook(io.BytesIO(blob), read_only=True)
        names = list(wb.sheetnames)
        wb.close()
        return names
    except Exception:
        return []


# nuke and rebuild the db every time, easiest
def build_metadata_db(zip_paths, db_path):
    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    # one table per file, one per sheet
    con.executescript("""
        CREATE TABLE documents (
            doc_id       INTEGER PRIMARY KEY,
            source_zip   TEXT,
            path         TEXT UNIQUE,
            folder       TEXT,
            filename     TEXT,
            filetype     TEXT,
            version      TEXT,
            version_key  TEXT,
            file_date    TEXT
        );
        CREATE TABLE sheets (
            doc_id INTEGER,
            sheet  TEXT,
            FOREIGN KEY (doc_id) REFERENCES documents(doc_id)
        );
    """)
    cur = con.cursor()
    for zp in zip_paths:
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                ext = Path(info.filename).suffix.lower()
                if ext not in DOC_EXTS:      # skip stuff we dont care about
                    continue
                path = info.filename
                version, vkey = parse_version(path)
                cur.execute(
                    "INSERT OR IGNORE INTO documents "
                    "(source_zip,path,folder,filename,filetype,version,version_key,file_date) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (Path(zp).name, path, str(Path(path).parent), Path(path).name,
                     ext, version, vkey, _zip_date(info)))
                doc_id = cur.lastrowid
                # if its an excel grab the sheet names too
                if ext in (".xlsx", ".xlsm") and doc_id:
                    for s in _sheet_names(z.read(info)):
                        cur.execute("INSERT INTO sheets (doc_id, sheet) VALUES (?,?)",
                                    (doc_id, s))
    con.commit()
    return con


# --- the actual queries ---

# how many docs, or how many of one type
def count_documents(con, filetype=None):
    if filetype:
        return con.execute("SELECT COUNT(*) FROM documents WHERE filetype=?", (filetype,)).fetchone()[0]
    return con.execute("SELECT COUNT(*) FROM documents").fetchone()[0]


def count_by_type(con):
    return dict(con.execute(
        "SELECT filetype, COUNT(*) FROM documents GROUP BY filetype ORDER BY 2 DESC").fetchall())


# folders sitting directly under some parent folder
# this is the "what applications does Testdokumentation cover" one
def subfolders_under(con, parent):
    kids = set()
    for (path,) in con.execute("SELECT path FROM documents"):
        parts = Path(path).parts
        # walk the parts, when we find the parent take whatever comes right after
        for i, seg in enumerate(parts[:-1]):
            if seg.lower() == parent.lower() and i + 1 < len(parts) - 0:
                if i + 1 < len(parts):
                    kids.add(parts[i + 1])
    return sorted(kids)


# latest = biggest version_key
def latest_version(con, path_like=None):
    q = "SELECT version, path, file_date FROM documents WHERE version_key IS NOT NULL"
    args = []
    if path_like:
        q += " AND path LIKE ?"
        args.append(f"%{path_like}%")
    q += " ORDER BY version_key DESC LIMIT 1"
    return con.execute(q, args).fetchone()


def sheets_of(con, filename_like):
    rows = con.execute(
        "SELECT d.filename, s.sheet FROM sheets s JOIN documents d ON d.doc_id=s.doc_id "
        "WHERE d.path LIKE ? OR d.filename LIKE ?",
        (f"%{filename_like}%", f"%{filename_like}%")).fetchall()
    return [r[1] for r in rows]


# dumb keyword router. looks for words and picks a query.
# returns None if it doesnt look like one of these -> then just use normal rag
# TODO this is gonna miss phrasings, should probably be a small classifier later
def answer_structural(con, question):
    q = question.lower()

    if any(w in q for w in ("latest", "newest", "most recent")) or "version" in q or "release" in q:
        row = latest_version(con)
        if row:
            return f"Latest version: {row[0]}  ({row[1]}, dated {row[2]})."

    if "how many" in q or q.startswith("count"):
        if "sheet" in q:
            return None  # need to know which file, let caller deal with it
        by = count_by_type(con)
        total = sum(by.values())
        return f"{total} documents total: " + ", ".join(f"{n}× {t}" for t, n in by.items())

    if any(w in q for w in ("applications", "apps", "folders", "cover", "subfolders")):
        parent = "Testdokumentation" if "testdok" in q else None
        if not parent:
            m = re.search(r"(?:under|in|below)\s+([A-Za-z0-9_ \-]+)", question)
            parent = m.group(1).strip() if m else "Testdokumentation"
        kids = subfolders_under(con, parent)
        if kids:
            return f"Folders directly under {parent}: " + ", ".join(kids)

    if "sheet" in q:
        m = re.search(r"(?:in|of|for)\s+([A-Za-z0-9_\-]+)", question)
        if m:
            names = sheets_of(con, m.group(1))
            if names:
                return f"Sheets in {m.group(1)}: " + ", ".join(names)

    return None  # not a structural question


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("zips", nargs="*")
    ap.add_argument("-o", "--out", default="corpus_meta.db")
    ap.add_argument("--db", help="query an existing db instead of building")
    ap.add_argument("--ask")
    args = ap.parse_args()

    # either build it or ask it something
    if args.db and args.ask:
        con = sqlite3.connect(args.db)
        print(answer_structural(con, args.ask) or "(not a structural question — would fall back to vector RAG)")
    else:
        con = build_metadata_db(args.zips, args.out)
        print(f"built {args.out}: {count_documents(con)} documents, "
              f"{con.execute('SELECT COUNT(*) FROM sheets').fetchone()[0]} sheet rows")