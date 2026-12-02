"""Turn any upload into the same shape: {"tables": {name: DataFrame}, "pages": [{"label", "text"}]}."""
import csv
import io
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

import pandas as pd

MAX_ROWS = 500_000
MAX_OCR_PAGES = 30
MAX_PDF_PAGES = 1000
MAX_UNZIPPED = 400 * 1024 * 1024


class ParseError(Exception):
    pass


def _decode(raw: bytes):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1"), "latin-1"


def _uniq_columns(df: pd.DataFrame) -> pd.DataFrame:
    seen, cols = {}, []
    for i, c in enumerate(df.columns):
        c = str(c).replace("\n", " ") if str(c).strip() else f"column_{i + 1}"
        n = seen.get(c, 0)
        seen[c] = n + 1
        cols.append(f"{c}_{n + 1}" if n else c)
    df.columns = cols
    return df


def _delimited(text: str, sep=None) -> pd.DataFrame:
    if sep is None:
        try:
            sep = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|").delimiter
        except csv.Error:
            sep = ","
    # Keep codes such as 00123 as text instead of silently dropping the zeros.
    head = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, nrows=2000)
    keep = {c: str for c in head.columns if head[c].dropna().str.match(r"^0\d+$").any()}
    return pd.read_csv(io.StringIO(text), sep=sep, dtype=keep or None, nrows=MAX_ROWS + 1, low_memory=False)


def _check_zip(raw: bytes):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
            raise ParseError("This file expands to more than 400 MB, which is over the limit.")


def _ocr(image) -> str:
    try:
        import pytesseract
        return pytesseract.image_to_string(image)
    except Exception:
        return ""


def _frame_from_rows(rows):
    rows = [[(c or "").strip() if isinstance(c, str) or c is None else c for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2 or len(rows[0]) < 2:
        return None
    return _uniq_columns(pd.DataFrame(rows[1:], columns=rows[0])).replace("", None)


def _pdf(raw, out):
    import pdfplumber
    import pypdfium2 as pdfium
    ocr_done = ocr_skipped = 0
    renderer = None
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        total = len(pdf.pages)
        for i, page in enumerate(pdf.pages[:MAX_PDF_PAGES]):
            text = page.extract_text() or ""
            if len(text.strip()) < 25 and (page.images or not text.strip()):
                if ocr_done < MAX_OCR_PAGES:
                    renderer = renderer or pdfium.PdfDocument(raw)
                    scanned = _ocr(renderer[i].render(scale=2).to_pil())
                    ocr_done += 1
                    if len(scanned.strip()) > len(text.strip()):
                        text = scanned
                else:
                    ocr_skipped += 1
            out["pages"].append({"label": f"p. {i + 1}", "text": text})
            if i < 200:
                for j, rows in enumerate(page.extract_tables() or []):
                    df = _frame_from_rows(rows)
                    if df is not None:
                        out["tables"][f"Page {i + 1} table {j + 1}"] = df
            page.flush_cache()
    if ocr_done:
        out["notes"].append(f"{ocr_done} page(s) had little or no text layer and were checked with OCR.")
    if ocr_skipped:
        out["notes"].append(f"{ocr_skipped} scanned page(s) were skipped (OCR limit is {MAX_OCR_PAGES}).")
    if total > MAX_PDF_PAGES:
        out["notes"].append(f"Only the first {MAX_PDF_PAGES} of {total} pages were read.")
    if total > 200:
        out["notes"].append("Tables were extracted from the first 200 pages only.")


def _docx(raw, out):
    import docx
    d = docx.Document(io.BytesIO(raw))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for i, t in enumerate(d.tables):
        rows = [[c.text for c in r.cells] for r in t.rows]
        parts += [" | ".join(r) for r in rows]
        df = _frame_from_rows(rows)
        if df is not None:
            out["tables"][f"Table {i + 1}"] = df
    # Word files have no fixed pages, so split into numbered sections.
    buf, size = [], 0
    for p in parts:
        buf.append(p)
        size += len(p)
        if size > 3000:
            out["pages"].append({"label": f"section {len(out['pages']) + 1}", "text": "\n".join(buf)})
            buf, size = [], 0
    if buf:
        out["pages"].append({"label": f"section {len(out['pages']) + 1}", "text": "\n".join(buf)})


def _pptx(raw, out):
    from pptx import Presentation
    for n, slide in enumerate(Presentation(io.BytesIO(raw)).slides, 1):
        text = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                text.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                rows = [[c.text for c in r.cells] for r in shape.table.rows]
                text += [" | ".join(r) for r in rows]
                df = _frame_from_rows(rows)
                if df is not None:
                    out["tables"][f"Slide {n} table"] = df
        out["pages"].append({"label": f"slide {n}", "text": "\n".join(text)})


def _json(text, ext, out):
    if ext in (".jsonl", ".ndjson"):
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        data = json.loads(text)
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
        out["tables"]["data"] = pd.json_normalize(data)
        return
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                out["tables"][str(k)] = pd.json_normalize(v)
        if not out["tables"] and data and all(isinstance(v, list) for v in data.values()):
            if len({len(v) for v in data.values()}) == 1:
                out["tables"]["data"] = pd.DataFrame(data)
    if not out["tables"]:
        out["pages"].append({"label": "file", "text": json.dumps(data, indent=2, ensure_ascii=False)})


def _sqlite(raw, out):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "upload.db"
        path.write_bytes(raw)
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for name in names[:30]:
                quoted = '"' + name.replace('"', '""') + '"'
                out["tables"][name] = pd.read_sql_query(f"SELECT * FROM {quoted} LIMIT {MAX_ROWS + 1}", con)
        finally:
            con.close()


def _zip(raw, out, depth):
    if depth:
        raise ParseError("Nested archives aren't supported.")
    _check_zip(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
        skipped = max(0, len(members) - 25)
        for info in members[:25]:
            name = Path(info.filename).name
            try:
                sub = parse(name, z.read(info), depth + 1)
            except ParseError:
                skipped += 1
                continue
            for k, v in sub["tables"].items():
                out["tables"][f"{name} / {k}"] = v
            out["pages"] += [{"label": f"{name} {p['label']}", "text": p["text"]} for p in sub["pages"]]
            out["notes"] += sub["notes"]
    if skipped:
        out["notes"].append(f"{skipped} file(s) in the archive were skipped.")


def parse(filename: str, raw: bytes, depth: int = 0) -> dict:
    ext = Path(filename).suffix.lower()
    out = {"tables": {}, "pages": [], "notes": []}
    try:
        if ext in (".csv", ".tsv"):
            text, enc = _decode(raw)
            out["tables"]["data"] = _delimited(text, "\t" if ext == ".tsv" else None)
            if enc != "utf-8-sig":
                out["notes"].append(f"Read using {enc} encoding.")
        elif ext in (".xlsx", ".xlsm", ".xls", ".ods"):
            if ext != ".xls":
                _check_zip(raw)
            sheets = pd.read_excel(io.BytesIO(raw), sheet_name=None, nrows=MAX_ROWS + 1)
            out["tables"] = {k: v for k, v in sheets.items() if not v.empty}
        elif ext == ".parquet":
            out["tables"]["data"] = pd.read_parquet(io.BytesIO(raw))
        elif ext in (".json", ".jsonl", ".ndjson"):
            _json(_decode(raw)[0], ext, out)
        elif ext == ".xml":
            from defusedxml.ElementTree import fromstring
            fromstring(raw)  # rejects entity-expansion attacks
            try:
                out["tables"]["data"] = pd.read_xml(io.BytesIO(raw))
            except ValueError:
                out["pages"].append({"label": "file", "text": _decode(raw)[0]})
        elif ext in (".db", ".sqlite", ".sqlite3"):
            _sqlite(raw, out)
        elif ext == ".pdf":
            _pdf(raw, out)
        elif ext == ".docx":
            _check_zip(raw)
            _docx(raw, out)
        elif ext == ".pptx":
            _check_zip(raw)
            _pptx(raw, out)
        elif ext == ".zip":
            _zip(raw, out, depth)
        elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"):
            from PIL import Image
            out["pages"].append({"label": "image", "text": _ocr(Image.open(io.BytesIO(raw)))})
            out["notes"].append("Text was read from the image with OCR. Check it against the original.")
        else:
            if b"\x00" in raw[:4096] and raw[:2] not in (b"\xff\xfe", b"\xfe\xff"):
                raise ParseError(f"'{ext or filename}' is a binary format DataPilot can't read. "
                                 "Export it as CSV, Excel, PDF or text and upload that.")
            text = _decode(raw)[0]
            if ext in (".html", ".htm"):
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(text, "html.parser")
                for i, t in enumerate(soup.find_all("table")[:30]):
                    df = _frame_from_rows([[c.get_text(" ", strip=True) for c in r.find_all(["td", "th"])]
                                           for r in t.find_all("tr")])
                    if df is not None:
                        out["tables"][f"Table {i + 1}"] = df
                for tag in soup(["script", "style"]):
                    tag.decompose()
                text = soup.get_text("\n", strip=True)
            for i in range(0, len(text), 3000):
                out["pages"].append({"label": f"section {i // 3000 + 1}", "text": text[i:i + 3000]})
    except ParseError:
        raise
    except Exception as e:
        raise ParseError(f"Couldn't read this {ext or 'file'}: {str(e)[:200] or type(e).__name__}. "
                         "It may be damaged or password-protected.")

    for name, df in list(out["tables"].items()):
        if len(df) > MAX_ROWS:
            df = df.head(MAX_ROWS)
            out["notes"].append(f"'{name}' was cut to the first {MAX_ROWS:,} rows.")
        out["tables"][name] = _uniq_columns(df.reset_index(drop=True))
    out["pages"] = [p for p in out["pages"] if p["text"].strip()]
    if not out["tables"] and not out["pages"]:
        raise ParseError("No readable text or tables were found in this file.")
    return out
