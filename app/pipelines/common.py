"""Shared context and result-block helpers. Every pipeline returns a list of blocks the UI can draw."""
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd


class PipelineError(Exception):
    pass


@dataclass
class Context:
    tables: dict
    pages: list
    out_dir: Path
    ai: object = None            # callable(system, user) -> str, or None
    purpose: str = ""
    working: dict = field(default_factory=dict)   # table name -> cleaned frame (no imputation)
    protected: set = field(default_factory=set)   # columns cleaning must never fill
    files: list = field(default_factory=list)

    def table_name(self, params) -> str:
        if not self.tables:
            raise PipelineError("This step needs table data, and none was found in the file.")
        name = params.get("table")
        return name if name in self.tables else max(self.tables, key=lambda k: self.tables[k].size)

    def frame(self, params) -> pd.DataFrame:
        name = self.table_name(params)
        df = self.working.get(name, self.tables[name])
        if df.empty:
            raise PipelineError("The selected table has no rows.")
        return df.copy()

    def save(self, name: str, writer) -> dict:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:80]
        stem, _, ext = safe.rpartition(".")
        n = 2
        while (self.out_dir / safe).exists():
            safe = f"{stem}_{n}.{ext}"
            n += 1
        writer(self.out_dir / safe)
        self.files.append(safe)
        return {"name": safe}


def spreadsheet_safe(df: pd.DataFrame) -> pd.DataFrame:
    """Stop text cells from running as formulas when opened in Excel or Sheets."""
    def fix(v):
        if isinstance(v, str) and v[:1] in "=+-@\t\r" and v:
            try:
                float(v.replace(",", ""))
                return v
            except ValueError:
                return "'" + v
        return v
    out = df.copy()
    for c in out.columns:
        if not (pd.api.types.is_numeric_dtype(out[c]) or pd.api.types.is_datetime64_any_dtype(out[c])):
            out[c] = out[c].astype(object).map(fix)
    out.columns = [fix(str(c)) for c in out.columns]
    return out


def save_csv(ctx, df, name):
    return ctx.save(name, lambda p: spreadsheet_safe(df).to_csv(p, index=False, encoding="utf-8-sig"))


def clean_value(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if not math.isfinite(v) else float(f"{float(v):.6g}")
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d" if v == v.normalize() else "%Y-%m-%d %H:%M")
    s = str(v)
    return s if len(s) <= 300 else s[:297] + "..."


def md(text):
    return {"type": "markdown", "text": text}


def notes(items, title="Notes"):
    return {"type": "notes", "title": title, "items": [str(i) for i in items]}


def metrics(items):
    return {"type": "metrics", "items": [{"label": a, "value": clean_value(b)} for a, b in items]}


def table(title, df: pd.DataFrame, limit=50):
    return {"type": "table", "title": title, "columns": [str(c) for c in df.columns],
            "rows": [[clean_value(v) for v in row] for row in df.head(limit).astype(object).itertuples(index=False)],
            "total": int(len(df))}


def chart(title, kind, labels, series, x="", y="", horizontal=False):
    return {"type": "chart", "title": title, "kind": kind,
            "labels": [str(clean_value(v)) for v in labels],
            "series": [{"name": n, "data": [p if isinstance(p, dict) else clean_value(p) for p in d]}
                       for n, d in series], "x": x, "y": y, "horizontal": horizontal}


def files(items):
    return {"type": "files", "items": items}


def is_num(s):
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)


def is_date(s):
    return pd.api.types.is_datetime64_any_dtype(s)


def is_id_like(name, s):
    named = bool(re.search(r"(^|[_\s-])(id|uuid|index|serial|sno)$|[a-z](Id|ID)$|^(id|ID|Id)$", str(name))) \
        or str(name).lower().startswith("unnamed")
    unique = s.nunique(dropna=True) >= 0.95 * max(1, s.notna().sum())
    return (named and unique) or (not is_num(s) and not is_date(s) and unique and len(s) > 20
                                  and s.dropna().astype(str).str.len().mean() < 40)


MISSING = {"", "na", "n/a", "null", "none", "nan", "-", "--", "?", "#n/a"}


def to_number(s: pd.Series):
    """Parse '1,200', '₹ 45', '12%', '(300)'. Returns NaN where a value isn't a number."""
    t = s.astype(str).str.strip().str.replace(r"^\((.*)\)$", r"-\1", regex=True)
    t = t.str.replace(r"^(-?)\s*(?:[$€£₹¥]|Rs\.?|INR|USD)\s*", r"\1", regex=True).str.replace(r"\s*%$", "", regex=True)
    grouped = t.str.match(r"^-?(\d{1,3}(,\d{3})+|\d{1,2}(,\d{2})*,\d{3})(\.\d+)?$")
    t = t.where(~grouped, t.str.replace(",", "", regex=False))
    return pd.to_numeric(t, errors="coerce").where(s.notna())


def to_date(s: pd.Series):
    """Returns (parsed, note) when every value is a date, otherwise (None, None)."""
    v = s.dropna().astype(str).str.strip()
    if v.empty or not v.str.match(r"^(\d{4}[-/]\d{1,2}([-/]\d{1,2})?([ T].*)?|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}([ T].*)?"
                                  r"|\d{1,2}[ -][A-Za-z]{3,9}[ -,]+\d{2,4}|[A-Za-z]{3,9}[ -]\d{1,2},?[ -]\d{2,4}"
                                  r"|[A-Za-z]{3,9}[ -]\d{4})$").all():
        return None, None
    note, dayfirst = None, False
    m = v.str.extract(r"^(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}").dropna().astype(int)
    if len(m):
        if (m[0] > 12).any():
            dayfirst = True
        elif not (m[1] > 12).any():
            dayfirst = True
            note = "day/month order is ambiguous, so day-first (DD/MM) was assumed"
    # ISO dates are always year-month-day, so day-first must not apply to them.
    try:
        parsed = pd.to_datetime(v, errors="coerce", format="mixed", dayfirst=dayfirst)
    except (ValueError, TypeError):  # for example, a mix of time zones
        return None, None
    if parsed.isna().any() or not pd.api.types.is_datetime64_any_dtype(parsed):
        return None, None
    if parsed.dt.tz is not None:
        parsed = parsed.dt.tz_localize(None)
        note = "time zone removed; clock times kept as written"
    return parsed.reindex(s.index), note


def smart_types(df: pd.DataFrame):
    """Convert text columns only when every non-missing value converts, so nothing is lost."""
    df, log, flags = df.copy(), [], []
    for c in df.columns:
        s = df[c]
        if isinstance(s.dtype, pd.DatetimeTZDtype):
            df[c] = s.dt.tz_localize(None)
            log.append(f"'{c}': time zone removed; clock times kept as written.")
            continue
        if is_num(s) or is_date(s) or pd.api.types.is_bool_dtype(s):
            continue
        s = s.astype(object).map(lambda v: v.strip() if isinstance(v, str) else v)
        s = s.mask(s.map(lambda v: isinstance(v, str) and v.lower() in MISSING))
        present = s.notna().sum()
        if not present:
            df[c] = s
            continue
        text = s.dropna().astype(str)
        if text.str.match(r"^0\d+$").any():
            df[c] = s
            continue
        nums = to_number(s)
        if nums.notna().sum() == present:
            df[c] = nums
            pct = " (percent sign removed; values stay on the 0-100 scale)" if text.str.endswith("%").any() else ""
            log.append(f"'{c}' converted to numbers{pct}.")
            continue
        dates, note = to_date(s)
        if dates is not None:
            df[c] = dates
            log.append(f"'{c}' converted to dates" + (f" ({note})." if note else "."))
            continue
        if nums.notna().sum() >= 0.9 * present:
            bad = text[nums.dropna().reindex(text.index).isna()].unique()[:5]
            flags.append(f"'{c}' is mostly numeric but was left as text because of values like {', '.join(map(repr, bad))}.")
        df[c] = s
    return df, log, flags
