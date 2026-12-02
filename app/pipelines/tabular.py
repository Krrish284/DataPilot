"""Exploration, cleaning, dashboards, statistics and format conversion."""
import json
from itertools import combinations

import numpy as np
import pandas as pd
from scipy import stats

from ..config import ROOT
from .common import (PipelineError, chart, files, is_date, is_id_like, is_num, md, metrics, notes, save_csv,
                     smart_types, spreadsheet_safe, table)


def typed(ctx, params):
    return smart_types(ctx.frame(params))[0]


def _numeric(df):
    return [c for c in df.columns if is_num(df[c]) and not is_id_like(c, df[c])]


def _categorical(df, most=30):
    return [c for c in df.columns if not is_num(df[c]) and not is_date(df[c]) and 1 < df[c].nunique() <= most]


def _histogram(s, bins=20):
    s = s.dropna().astype(float)
    s = s[np.isfinite(s)]
    counts, edges = np.histogram(s, bins=min(bins, max(1, s.nunique())))
    return [f"{e:.4g}" for e in edges[:-1]], counts.tolist()


def correlation_block(df, nums):
    nums = [c for c in nums if df[c].nunique() > 1][:15]
    if len(nums) < 2:
        return None
    corr = df[nums].corr()
    return {"type": "heatmap", "title": "Correlation between numeric columns (Pearson)", "labels": nums,
            "matrix": [[None if pd.isna(v) else round(float(v), 2) for v in row] for row in corr.values]}


def profile(ctx, params):
    df = typed(ctx, params)
    nums, missing = _numeric(df), int(df.isna().sum().sum())
    blocks = [metrics([("Rows", len(df)), ("Columns", df.shape[1]), ("Missing cells", missing),
                       ("Duplicate rows", int(df.astype(str).duplicated().sum()))])]
    cols = []
    for c in df.columns:
        s = df[c]
        kind = "number" if is_num(s) else "date" if is_date(s) else "text/category"
        common = s.mode(dropna=True)
        cols.append({"column": c, "type": kind, "missing %": round(100 * s.isna().mean(), 1),
                     "unique": s.nunique(), "most common": common.iloc[0] if len(common) else None})
    blocks.append(table("Columns", pd.DataFrame(cols), 200))
    if nums:
        d = df[nums].describe().T.reset_index().rename(columns={"index": "column", "50%": "median"})
        d["skew"] = df[nums].skew().values
        blocks.append(table("Numeric summary", d, 100))
    for c in [c for c in nums if df[c].notna().sum() > 1][:4]:
        labels, counts = _histogram(df[c])
        blocks.append(chart(f"Distribution of {c}", "bar", labels, [("Rows", counts)], c, "Rows"))
    for c in _categorical(df)[:3]:
        v = df[c].value_counts().head(10)
        blocks.append(chart(f"Most frequent values: {c}", "bar", v.index, [("Rows", v.values)], "Rows", c, True))
    heat = correlation_block(df, nums)
    if heat:
        blocks.append(heat)
    findings = []
    for c in df.columns:
        if df[c].isna().mean() > 0.2:
            findings.append(f"'{c}' is {df[c].isna().mean():.0%} empty.")
        if df[c].nunique(dropna=False) == 1:
            findings.append(f"'{c}' has a single value, so it carries no information.")
    for c in nums:
        if abs(df[c].skew() or 0) > 2:
            findings.append(f"'{c}' is heavily skewed; compare its median as well as its mean.")
    if heat:
        m, names = heat["matrix"], heat["labels"]
        for i, j in combinations(range(len(names)), 2):
            if m[i][j] is not None and abs(m[i][j]) >= 0.7:
                findings.append(f"'{names[i]}' and '{names[j]}' move together (r = {m[i][j]}).")
    if findings:
        blocks.append(notes(findings[:15], "Worth a look"))
    return blocks


def clean(ctx, params):
    name = ctx.table_name(params)
    original = ctx.tables[name]
    df, log, flags = smart_types(original)
    renamed = {c: " ".join(str(c).split()) for c in df.columns}
    if len(set(renamed.values())) == len(renamed):
        df = df.rename(columns=renamed)
    before = len(df)
    df = df.dropna(how="all")
    if before - len(df):
        log.append(f"Removed {before - len(df)} completely empty row(s).")
    empty = [c for c in df.columns if df[c].isna().all()]
    if empty:
        df = df.drop(columns=empty)
        log.append(f"Removed empty column(s): {', '.join(empty)}.")
    if params.get("duplicates", "remove") == "remove":
        dup = df.astype(str).duplicated()
        if dup.any():
            df = df[~dup]
            log.append(f"Removed {int(dup.sum())} exact duplicate row(s).")
    for c in _categorical(df, 200):
        values = pd.Series(df[c].dropna().astype(str).unique())
        if values.str.lower().nunique() < len(values):
            flags.append(f"'{c}' has values that differ only by capital letters. They were not merged.")
    outliers = params.get("outliers", "flag")
    for c in _numeric(df):
        q1, q3 = df[c].quantile([0.25, 0.75])
        iqr = q3 - q1
        if not iqr > 0:
            continue
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        n = int(((df[c] < lo) | (df[c] > hi)).sum())
        if not n:
            continue
        if outliers == "cap" and c not in ctx.protected:
            df[c] = df[c].clip(lo, hi)
            log.append(f"Capped {n} outlier(s) in '{c}' to the range {lo:.4g} to {hi:.4g}.")
        else:
            flags.append(f"'{c}' has {n} possible outlier(s) outside {lo:.4g} to {hi:.4g}.")
    # Later modelling steps use this version, before any gap filling, to avoid leaking information.
    ctx.working[name] = df.reset_index(drop=True)
    filled = df.copy()
    if params.get("missing", "fill") == "fill":
        for c in filled.columns:
            n = int(filled[c].isna().sum())
            if not n:
                continue
            if c in ctx.protected or is_date(filled[c]) or is_id_like(c, filled[c]) or filled[c].isna().mean() > 0.5:
                flags.append(f"'{c}': {n} gap(s) left empty (target, date, ID, or more than half missing).")
                continue
            if is_num(filled[c]):
                value, how = filled[c].median(), "median"
                if pd.api.types.is_integer_dtype(filled[c]):
                    value = int(round(value))
            else:
                value, how = filled[c].mode().iloc[0], "most common value"
            filled[c] = filled[c].fillna(value)
            log.append(f"Filled {n} gap(s) in '{c}' with the {how} ({value}).")
    elif params.get("missing") == "drop":
        n = len(filled)
        filled = filled.dropna()
        log.append(f"Dropped {n - len(filled)} row(s) containing gaps.")
        ctx.working[name] = filled.reset_index(drop=True)
    out = [save_csv(ctx, filled, "cleaned_data.csv")]
    if len(filled) <= 100_000:
        out.append(ctx.save("cleaned_data.xlsx", lambda p: spreadsheet_safe(filled).to_excel(p, index=False)))
    blocks = [metrics([("Rows before", len(original)), ("Rows after", len(filled)),
                       ("Gaps before", int(original.isna().sum().sum())), ("Gaps after", int(filled.isna().sum().sum()))]),
              notes(log or ["No changes were needed."], "Changes made")]
    if flags:
        blocks.append(notes(flags, "Flagged for you to check"))
    return blocks + [table("Cleaned data preview", filled, 20), files(out)]


def _pretty(v):
    return float(f"{v:.6g}")


def dashboard_blocks(df, params, filters=None):
    nums, cats = _numeric(df), _categorical(df)
    dates = [c for c in df.columns if is_date(df[c])]
    measure = params.get("measure") if params.get("measure") in nums else None
    if not measure and nums:
        preferred = ("revenue", "sales", "amount", "total", "profit", "value", "price")
        measure = next((c for k in preferred for c in nums if k in c.lower()), nums[0])
    agg = params.get("aggregate")
    if agg not in ("sum", "mean"):
        agg = "mean" if measure and any(k in measure.lower() for k in
                                        ("price", "rate", "age", "score", "percent", "ratio", "avg", "rating", "temp")) else "sum"
    filterable = [c for c in cats if df[c].nunique() <= 30][:4]
    options = {c: sorted(df[c].dropna().astype(str).unique().tolist()) for c in filterable}
    for c, v in (filters or {}).items():
        if c in df.columns and v:
            df = df[df[c].astype(str) == v]
    blocks = []
    kpis = [("Records", len(df))]
    if measure and len(df):
        kpis += [(f"Total {measure}" if agg == "sum" else f"Average {measure}", _pretty(df[measure].agg(agg))),
                 (f"Median {measure}", _pretty(df[measure].median()))]
    for c in [c for c in nums if c != measure][:2]:
        if len(df):
            kpis.append((f"Average {c}", _pretty(df[c].mean())))
    blocks.append(metrics(kpis))
    label = f"{'Total' if agg == 'sum' else 'Average'} {measure}" if measure else "Records"
    if dates and len(df):
        d = df.dropna(subset=[dates[0]]).set_index(dates[0]).sort_index()
        if len(d):
            span = (d.index.max() - d.index.min()).days
            freq, unit = ("D", "day") if span <= 62 else ("W", "week") if span <= 400 else ("MS", "month") if span <= 3700 else ("YS", "year")
            r = d.resample(freq)
            t = r[measure].agg(agg) if measure else r.size()
            if measure and agg == "sum":
                t = r[measure].sum(min_count=1)
            blocks.append(chart(f"{label} by {unit}", "line", t.index, [(label, t.values)], dates[0], label))
    for c in cats[:4]:
        if not len(df):
            break
        g = df.groupby(c, observed=True)
        v = (g[measure].agg(agg) if measure else g.size()).sort_values(ascending=False)
        title = f"{label} by {c}" + (" (top 10)" if len(v) > 10 else "")
        v = v.head(10)
        blocks.append(chart(title, "bar", v.index, [(label, v.values)], label, c, True))
    if measure and df[measure].notna().sum() > 1:
        x, y = _histogram(df[measure])
        blocks.append(chart(f"Spread of {measure}", "bar", x, [("Records", y)], measure, "Records"))
    if len(nums) >= 2 and measure:
        other = [c for c in nums if c != measure]
        strength = df[other].corrwith(df[measure]).abs().dropna()
        if len(strength):
            o = strength.idxmax()
            s = df[[o, measure]].dropna()
            s = s.sample(min(400, len(s)), random_state=0)
            blocks.append(chart(f"{measure} against {o}", "scatter", [],
                                [("Records", [{"x": float(a), "y": float(b)} for a, b in s.values])], o, measure))
    return blocks, options, {"measure": measure, "aggregate": agg}


def export_dashboard(blocks, title):
    """A single self-contained HTML file that opens offline."""
    js = (ROOT / "static" / "vendor" / "chart.umd.js").read_text()
    render = (ROOT / "static" / "blocks.js").read_text()
    css = (ROOT / "static" / "app.css").read_text().split("/*fonts-end*/")[-1]
    data = json.dumps(blocks).replace("<", "\\u003c")
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;")
    return (f"<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            f"<title>{safe_title}</title><style>{css}</style><main class='export'><h1>{safe_title}</h1>"
            f"<div id='out'></div></main><script>{js}</script><script>{render}</script>"
            f"<script>renderBlocks(document.getElementById('out'),{data});</script>")


def dashboard(ctx, params):
    name = ctx.table_name(params)
    df = typed(ctx, params)
    blocks, options, used = dashboard_blocks(df, params)
    html = export_dashboard(blocks, "Dashboard")
    out = ctx.save("dashboard.html", lambda p: p.write_text(html, encoding="utf-8"))
    head = []
    if options:
        head.append({"type": "filters", "options": options, "table": name, "params": used})
    note = f"The headline measure is '{used['measure']}' ({used['aggregate']}). Change it in the step settings if that's wrong." \
        if used["measure"] else "No numeric measure was found, so charts count records."
    return head + [{"type": "group", "blocks": blocks}, notes([note]), files([out])]


def statistics(ctx, params):
    df = typed(ctx, params)
    nums, cats = _numeric(df), _categorical(df, 12)
    rows = []
    for a, b in combinations(nums[:15], 2):
        s = df[[a, b]].dropna()
        if len(s) < 8 or s[a].nunique() < 2 or s[b].nunique() < 2:
            continue
        r, p = stats.pearsonr(s[a], s[b])
        rho = stats.spearmanr(s[a], s[b]).statistic
        rows.append({"test": "Correlation", "variables": f"{a} / {b}", "effect": f"r={r:.3f}, rho={rho:.3f}", "p": p, "n": len(s)})
    group = params.get("group")
    groups = [group] if group in df.columns and 1 < df[group].nunique() <= 30 else cats[:4]
    for g in groups:
        for v in nums[:8]:
            samples = [x[v].dropna().values for _, x in df.groupby(g, observed=True)]
            samples = [x for x in samples if len(x) >= 5]
            if len(samples) < 2 or all(np.ptp(x) == 0 for x in samples):
                continue
            if len(samples) == 2:
                res = stats.ttest_ind(*samples, equal_var=False)
                a, b = samples
                pooled = np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2)
                name, effect = "Welch t-test", f"Cohen's d={(a.mean() - b.mean()) / pooled:.3f}" if pooled else "-"
            else:
                res = stats.kruskal(*samples)
                n, k = sum(map(len, samples)), len(samples)
                name, effect = "Kruskal-Wallis", f"epsilon²={max(0, (res.statistic - k + 1) / (n - k)):.3f}"
            rows.append({"test": name, "variables": f"{v} across {g}", "effect": effect, "p": res.pvalue, "n": sum(map(len, samples))})
    sparse = 0
    for a, b in combinations(cats[:6], 2):
        ct = pd.crosstab(df[a], df[b])
        if min(ct.shape) < 2:
            continue
        res = stats.chi2_contingency(ct)
        if (res.expected_freq < 5).mean() > 0.2:
            sparse += 1
            continue
        n = int(ct.values.sum())
        v = np.sqrt(res.statistic / (n * (min(ct.shape) - 1)))
        rows.append({"test": "Chi-square", "variables": f"{a} / {b}", "effect": f"Cramér's V={v:.3f}", "p": res.pvalue, "n": n})
    if not rows:
        raise PipelineError("Not enough suitable columns or rows to run statistical tests.")
    r = pd.DataFrame(rows)
    r["adjusted p"] = stats.false_discovery_control(np.nan_to_num(r["p"].to_numpy(), nan=1.0))
    r = r.sort_values("adjusted p")
    sig = int((r["adjusted p"] < 0.05).sum())
    shown = r.copy()
    for c in ("p", "adjusted p"):
        shown[c] = shown[c].map(lambda v: "<0.0001" if v < 1e-4 else f"{v:.4f}")
    info = ["p-values are adjusted for running many tests (Benjamini-Hochberg).",
            "A small p-value doesn't mean a large or causal effect. Read the effect size too.",
            "These tests assume rows are independent of each other."]
    if sparse:
        info.append(f"{sparse} category pair(s) had too few observations for a chi-square test.")
    out = [metrics([("Tests run", len(r)), ("Significant after adjustment", sig)]),
           table("Test results, strongest evidence first", shown, 60), notes(info),
           files([save_csv(ctx, r, "statistical_tests.csv")])]
    heat = correlation_block(df, nums)
    if heat:
        out.insert(1, heat)
    return out


def convert(ctx, params):
    df = ctx.frame(params)
    fmt = params.get("format", "xlsx")
    if fmt == "csv":
        out = save_csv(ctx, df, "converted.csv")
    elif fmt == "json":
        out = ctx.save("converted.json", lambda p: df.to_json(p, orient="records", date_format="iso", indent=2, force_ascii=False))
    elif fmt == "parquet":
        safe = df.copy()
        for c in safe.columns:
            if safe[c].dtype == object:
                safe[c] = safe[c].map(lambda v: None if pd.isna(v) else str(v)) if safe[c].map(type).nunique() > 1 else safe[c]
        out = ctx.save("converted.parquet", lambda p: safe.to_parquet(p, index=False))
    else:
        if len(df) > 1_000_000:
            raise PipelineError("Excel can't hold this many rows. Choose CSV or Parquet.")
        out = ctx.save("converted.xlsx", lambda p: spreadsheet_safe(df).to_excel(p, index=False))
    return [md(f"Converted {len(df):,} rows to **{fmt.upper()}**."), files([out])]
