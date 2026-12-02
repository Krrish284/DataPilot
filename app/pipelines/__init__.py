"""The pipeline registry. To add a capability, write a function and register it here."""
from . import documents as d
from . import ml, tabular as t


def P(key, label, type="column", options=None, default=""):
    return {"key": key, "label": label, "type": type, "options": options or [], "default": default}


def S(id, name, needs, does, fn, params=()):
    return {"id": id, "name": name, "needs": needs, "does": does, "fn": fn, "params": list(params)}


TABLE = P("table", "Table", "table")

# Listed in the order steps run.
STEPS = [
    S("read_document", "Read document", "text", "Extract the text page by page, with OCR for scans.", d.read_document),
    S("extract_tables", "Extract tables", "table", "Pull every detected table into one Excel workbook.", d.extract_tables),
    S("clean", "Clean data", "table", "Fix types, remove duplicates, handle gaps and outliers.", t.clean,
      [TABLE, P("missing", "Gaps", "select", ["fill", "keep", "drop"], "fill"),
       P("duplicates", "Duplicate rows", "select", ["remove", "keep"], "remove"),
       P("outliers", "Outliers", "select", ["flag", "cap"], "flag")]),
    S("profile", "Explore data", "table", "Summarise columns, distributions and relationships.", t.profile, [TABLE]),
    S("statistics", "Statistical tests", "table", "Test correlations and differences between groups.", t.statistics,
      [TABLE, P("group", "Compare groups by")]),
    S("dashboard", "Dashboard", "table", "Headline numbers and charts, with filters and an HTML export.", t.dashboard,
      [TABLE, P("measure", "Main measure"), P("aggregate", "Combine by", "select", ["", "sum", "mean"])]),
    S("predict", "Predict a column", "table", "Train and compare machine learning models.", ml.predict,
      [TABLE, P("target", "Column to predict"), P("task", "Problem type", "select", ["", "classification", "regression"])]),
    S("forecast", "Forecast", "table", "Project a value forward in time, with backtesting.", ml.forecast,
      [TABLE, P("date", "Date column"), P("value", "Value to forecast"),
       P("aggregate", "Combine by", "select", ["sum", "mean"], "sum"),
       P("frequency", "Period", "select", ["", "D", "W", "MS", "QS", "YS"]), P("horizon", "Periods ahead", "number")]),
    S("cluster", "Find segments", "table", "Group similar rows, such as customer segments.", ml.cluster,
      [TABLE, P("clusters", "Number of groups (blank = auto)", "number")]),
    S("anomaly", "Detect anomalies", "table", "Rank unusual rows and say why they stand out.", ml.anomaly,
      [TABLE, P("share", "Percent of rows to flag", "number", default="2")]),
    S("text_analysis", "Analyse text", "any", "Common terms, themes and, with AI, sentiment.", d.text_analysis,
      [TABLE, P("column", "Text column")]),
    S("summarize", "Summarise document", "text", "Write the key points of a document.", d.summarize),
    S("document_qa", "Ask the document", "text", "Search the document and answer with page references.", d.document_qa,
      [P("question", "Question", "text")]),
    S("ask_data", "Ask the data", "table", "Answer a question with a checked, read-only query (needs AI).", d.ask_data,
      [TABLE, P("question", "Question", "text")]),
    S("convert", "Convert format", "table", "Export to Excel, CSV, JSON or Parquet.", t.convert,
      [TABLE, P("format", "Format", "select", ["xlsx", "csv", "json", "parquet"], "xlsx")]),
]
BY_ID = {s["id"]: s for s in STEPS}


def public_catalog():
    return [{k: v for k, v in s.items() if k != "fn"} for s in STEPS]


def applicable(step, has_tables, has_text):
    return {"table": has_tables, "text": has_text, "any": has_tables or has_text}[step["needs"]]
