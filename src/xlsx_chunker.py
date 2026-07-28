import io, zipfile
from pathlib import Path
import openpyxl
 
IMAGE_EXTS = {".png",".jpg",".jpeg",".bmp",".gif",".tif",".tiff"}
 
def xlsx_chunks(file_bytes, rows_per_chunk=40):
    """Sheet-aware chunks: never cross a sheet boundary; each chunk carries the
    sheet name + column header so it's self-describing. Returns list of dicts."""
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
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
            lines = [" | ".join(c for c in row if c.strip()) for row in body[i:i+rows_per_chunk]]
            text = f"[sheet: {ws.title}]\ncolumns: {header}\n" + "\n".join(lines)
            out.append({"text": text, "sheet": ws.title})
    wb.close()
    return out