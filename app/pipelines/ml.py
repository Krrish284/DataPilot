"""Prediction, forecasting, clustering and anomaly detection."""
import warnings

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.compose import ColumnTransformer
from sklearn.decomposition import PCA
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import (HistGradientBoostingClassifier, HistGradientBoostingRegressor, IsolationForest,
                              RandomForestClassifier, RandomForestRegressor)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score,
                             mean_absolute_error, r2_score, root_mean_squared_error, silhouette_score)
from sklearn.model_selection import KFold, StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .common import (PipelineError, chart, files, is_date, is_id_like, is_num, md, metrics, notes, save_csv,
                     smart_types, table)

CAP = 20_000


def features(df, exclude=()):
    """Build a model-ready frame and explain what was left out."""
    X, nums, cats, dropped = {}, [], [], []
    for c in df.columns:
        s = df[c]
        if c in exclude:
            continue
        if s.nunique(dropna=True) <= 1:
            dropped.append(f"'{c}' (constant or empty)")
        elif is_id_like(c, s):
            dropped.append(f"'{c}' (looks like an ID)")
        elif is_date(s):
            for part, v in (("year", s.dt.year), ("month", s.dt.month), ("weekday", s.dt.dayofweek)):
                if v.nunique() > 1:
                    X[f"{c} ({part})"] = v.astype(float)
                    nums.append(f"{c} ({part})")
        elif is_num(s) or pd.api.types.is_bool_dtype(s):
            X[c] = s.astype(float).replace([np.inf, -np.inf], np.nan)
            nums.append(c)
        elif s.nunique() > 100 and s.dropna().astype(str).str.len().mean() > 30:
            dropped.append(f"'{c}' (free text)")
        else:
            X[c] = s.astype(object).where(s.notna(), np.nan).map(lambda v: v if pd.isna(v) else str(v))
            cats.append(c)
    if not X:
        raise PipelineError("No usable input columns were found.")
    return pd.DataFrame(X, index=df.index), nums, cats, dropped


def preprocessor(nums, cats):
    return ColumnTransformer([
        ("num", Pipeline([("fill", SimpleImputer(strategy="median", keep_empty_features=True)), ("scale", StandardScaler())]), nums),
        ("cat", Pipeline([("fill", SimpleImputer(strategy="most_frequent")),
                          ("hot", OneHotEncoder(handle_unknown="infrequent_if_exist", max_categories=30, sparse_output=False))]), cats),
    ])


def predict(ctx, params):
    df = smart_types(ctx.frame(params))[0]
    target = params.get("target")
    if target not in df.columns:
        raise PipelineError("Choose the column you want to predict in the step settings.")
    unlabeled = df[df[target].isna()]
    data = df[df[target].notna()]
    info = []
    if len(data) > CAP:
        data = data.sample(CAP, random_state=42)
        info.append(f"Trained on a random sample of {CAP:,} rows to keep run time reasonable.")
    if len(data) < 30:
        raise PipelineError("Prediction needs at least 30 rows with a known target value.")
    y = data[target]
    task = params.get("task")
    if task not in ("classification", "regression"):
        task = "regression" if is_num(y) and y.nunique() > 10 else "classification"
    if task == "regression":
        if not is_num(y):
            raise PipelineError(f"'{target}' isn't numeric, so it can't be predicted with regression.")
        y = y.astype(float)
    else:
        y = y.astype(str)
        counts = y.value_counts()
        rare = counts[counts < 5].index
        if len(rare):
            data, y = data[~y.isin(rare)], y[~y.isin(rare)]
            info.append(f"{len(rare)} class(es) with fewer than 5 examples were excluded.")
        if y.nunique() < 2:
            raise PipelineError("The target needs at least two classes with 5 or more examples each.")
        if y.nunique() > 50:
            raise PipelineError(f"'{target}' has more than 50 different values. Pick another target or use regression.")
    X, nums, cats, dropped = features(data, exclude={target})
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42,
                                          stratify=y if task == "classification" else None)
    if task == "classification":
        models = {"Baseline (most common class)": DummyClassifier(),
                  "Logistic regression": LogisticRegression(max_iter=2000, class_weight="balanced"),
                  "Random forest": RandomForestClassifier(150, min_samples_leaf=2, random_state=42, n_jobs=-1),
                  "Gradient boosting": HistGradientBoostingClassifier(random_state=42)}
        scoring, cv = "balanced_accuracy", StratifiedKFold(min(5, int(ytr.value_counts().min())), shuffle=True, random_state=42)
    else:
        models = {"Baseline (average)": DummyRegressor(), "Ridge regression": Ridge(),
                  "Random forest": RandomForestRegressor(150, min_samples_leaf=2, random_state=42, n_jobs=-1),
                  "Gradient boosting": HistGradientBoostingRegressor(random_state=42)}
        scoring, cv = "neg_mean_absolute_error", KFold(5, shuffle=True, random_state=42)
    scores, fitted = [], {}
    for name, model in models.items():
        pipe = Pipeline([("prep", preprocessor(nums, cats)), ("model", model)])
        s = cross_val_score(pipe, Xtr, ytr, cv=cv, scoring=scoring)
        fitted[name] = pipe
        scores.append((name, abs(s.mean()), s.std(), s.mean()))
    best = max(scores[1:], key=lambda r: r[3])[0]
    model = fitted[best].fit(Xtr, ytr)
    pred = model.predict(Xte)
    metric_name = "Balanced accuracy" if task == "classification" else "Mean absolute error"
    blocks = [md(f"Predicting **{target}** as a **{task}** problem. **{best}** did best in cross-validation. "
                 f"The scores below come from {len(Xte):,} rows it never saw during training.")]
    base = fitted["Baseline (most common class)" if task == "classification" else "Baseline (average)"].fit(Xtr, ytr).predict(Xte)
    if task == "classification":
        acc, bal = accuracy_score(yte, pred), balanced_accuracy_score(yte, pred)
        blocks.append(metrics([("Accuracy", acc), ("Balanced accuracy", bal), ("F1 (weighted)", f1_score(yte, pred, average="weighted")),
                               ("Baseline accuracy", accuracy_score(yte, base))]))
        beat, perfect = bal > balanced_accuracy_score(yte, base) + 0.03, bal > 0.99
    else:
        mae, r2 = mean_absolute_error(yte, pred), r2_score(yte, pred)
        blocks.append(metrics([("Mean absolute error", mae), ("RMSE", root_mean_squared_error(yte, pred)), ("R²", r2),
                               ("Baseline error", mean_absolute_error(yte, base))]))
        beat, perfect = mae < 0.95 * mean_absolute_error(yte, base), r2 > 0.99
    if not beat:
        info.append("This model barely beats a simple baseline. Don't rely on its predictions.")
    if perfect:
        info.append("The score is suspiciously high. Check whether an input column already contains the answer (data leakage).")
    blocks.append(table("Model comparison (cross-validation on training rows)", pd.DataFrame(
        [{"model": n, metric_name: m, "spread (std)": s} for n, m, s, _ in scores])))
    imp = permutation_importance(model, Xte, yte, n_repeats=5, random_state=42, scoring=scoring)
    order = np.argsort(imp.importances_mean)[::-1][:12]
    blocks.append(chart("What the model relies on (score lost when a column is shuffled)", "bar", [X.columns[i] for i in order],
                        [("Importance", [max(0.0, float(imp.importances_mean[i])) for i in order])], "Importance", "Column", True))
    if task == "classification":
        labels = sorted(y.unique())
        if len(labels) <= 12:
            cm = pd.DataFrame(confusion_matrix(yte, pred, labels=labels), columns=[f"predicted {l}" for l in labels])
            cm.insert(0, "actual", labels)
            blocks.append(table("Confusion matrix", cm))
    else:
        pts = [{"x": float(a), "y": float(b)} for a, b in list(zip(yte, pred))[:500]]
        blocks.append(chart("Actual against predicted", "scatter", [], [("Test rows", pts)], "Actual", "Predicted"))
    result = data.loc[Xte.index].copy()
    result[f"predicted_{target}"] = pred
    outs = [save_csv(ctx, result, "test_predictions.csv")]
    if len(unlabeled):
        model.fit(X, y)
        Xu = features(df, exclude={target})[0].reindex(columns=X.columns).loc[unlabeled.index]
        new = unlabeled.copy()
        new[f"predicted_{target}"] = model.predict(Xu)
        outs.append(save_csv(ctx, new, "predictions_for_missing_target.csv"))
        info.append(f"Also predicted {len(new):,} row(s) where '{target}' was empty.")
    if dropped:
        info.append("Left out: " + ", ".join(dropped) + ".")
    info.append("The test split is random. For data ordered in time, this can overstate how well it will predict the future.")
    return blocks + [notes(info), files(outs)]


# ---------- forecasting ----------

def _season(freq):
    return {"D": 7, "W": 52, "MS": 12, "QS": 4}.get(freq, 1)


def _naive(y, h, m):
    return np.repeat(y[-1], h)


def _seasonal_naive(y, h, m):
    return np.resize(y[-m:], h)


def _trend_season(y, h, m):
    n = len(y)
    def design(t):
        cols = [np.ones(len(t)), t]
        if m > 1 and n >= 2 * m:
            cols += [(t % m == i).astype(float) for i in range(1, m)]
        return np.column_stack(cols)
    coef = np.linalg.lstsq(design(np.arange(n)), y, rcond=None)[0]
    return design(np.arange(n, n + h)) @ coef


def _holt(y, h, m):
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    seasonal = "add" if m > 1 and len(y) >= 2 * m else None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal=seasonal,
                                   seasonal_periods=m if seasonal else None, initialization_method="estimated").fit()
    return np.asarray(fit.forecast(h))


def forecast(ctx, params):
    df = smart_types(ctx.frame(params))[0]
    dates = [c for c in df.columns if is_date(df[c])]
    date = params.get("date") if params.get("date") in dates else (dates[0] if dates else None)
    if not date:
        raise PipelineError("Forecasting needs a column of dates, and none was found.")
    nums = [c for c in df.columns if is_num(df[c]) and not is_id_like(c, df[c])]
    value = params.get("value") if params.get("value") in nums else (nums[0] if nums else None)
    if not value:
        raise PipelineError("Forecasting needs a numeric column to predict.")
    how = params.get("aggregate") if params.get("aggregate") in ("sum", "mean") else "sum"
    s = df[[date, value]].dropna().set_index(date)[value].astype(float).sort_index()
    stamps = pd.Series(s.index.unique())
    if len(stamps) < 8:
        raise PipelineError("Forecasting needs at least 8 different dates.")
    gap = stamps.diff().median().days
    freq = params.get("frequency")
    if freq not in ("D", "W", "MS", "QS", "YS"):
        freq = "D" if gap <= 2 else "W" if gap <= 10 else "MS" if gap <= 45 else "QS" if gap <= 135 else "YS"
    def group(f):
        r = s.resample(f)
        return r.sum(min_count=1) if how == "sum" else r.mean()

    series = group(freq)
    if params.get("frequency") not in ("D", "W", "MS", "QS", "YS"):
        # Automatic mode: use a coarser period rather than invent many missing values.
        order = ["D", "W", "MS", "QS", "YS"]
        while series.isna().mean() > 0.3 and freq != "YS" and len(group(order[order.index(freq) + 1])) >= 8:
            freq = order[order.index(freq) + 1]
            series = group(freq)
    partial = None
    if how == "sum" and freq != "D" and len(series) > 8:
        # A period that the data only partly covers would look like a sudden drop.
        last = s.index.max().normalize()
        usual_gap = max(pd.Timedelta(days=1), stamps.diff().median())
        offset = pd.tseries.frequencies.to_offset(series.index.freq or freq)
        end = series.index[-1] if freq == "W" else offset.rollforward(series.index[-1] + pd.Timedelta(days=1)) - pd.Timedelta(days=1)
        if end - last > usual_gap:
            partial = series.index[-1]
            series = series.iloc[:-1]
    holes = int(series.isna().sum())
    series = series.interpolate().dropna()
    if len(series) < 8:
        raise PipelineError("There are fewer than 8 time periods after grouping. Choose a finer frequency.")
    series = series.tail(3000)
    unit = {"D": "day", "W": "week", "MS": "month", "QS": "quarter", "YS": "year"}[freq]
    try:
        horizon = int(params.get("horizon") or 0)
    except (TypeError, ValueError):
        horizon = 0
    horizon = max(1, min(horizon or min(12, max(3, len(series) // 5)), 365))
    y, m = series.to_numpy(), _season(freq)
    test = max(2, min(horizon, len(y) // 4))
    methods = {"Last value": _naive, "Trend + season": _trend_season, "Exponential smoothing": _holt}
    if m > 1 and len(y) - test >= m:
        methods["Same period last cycle"] = _seasonal_naive
    results, resid = [], {}
    for name, fn in methods.items():
        try:
            p = fn(y[:-test], test, m)
            if np.isfinite(p).all():
                err = y[-test:] - p
                nz = y[-test:] != 0
                results.append({"method": name, "mean absolute error": np.abs(err).mean(),
                                "error %": np.abs(err[nz] / y[-test:][nz]).mean() * 100 if nz.any() else None})
                resid[name] = err
        except Exception:
            continue
    results.sort(key=lambda x: x["mean absolute error"])
    best = results[0]["method"]
    future = methods[best](y, horizon, m)
    sigma = float(np.sqrt(np.mean(resid[best] ** 2)))
    width = 1.28 * sigma * np.sqrt(1 + np.arange(horizon) / test)
    idx = pd.date_range(series.index[-1], periods=horizon + 1, freq=series.index.freq or freq)[1:]
    low, high = future - width, future + width
    if (y >= 0).all():
        future, low = np.maximum(future, 0), np.maximum(low, 0)
    hist = series.tail(max(60, horizon * 4))
    pad = [None] * len(hist)
    labels = list(hist.index) + list(idx)
    fc = pd.DataFrame({"period": idx, "forecast": future, "likely low": low, "likely high": high})
    info = [f"'{value}' was grouped by {unit} using the {how}.",
            f"Method chosen by testing on the last {test} {unit}(s) of history.",
            "The range is a rough 80% band based on that test's errors. It is not a guarantee."]
    if holes:
        info.append(f"{holes} period(s) with no data were filled by interpolation. If a gap really means zero, this overstates those periods.")
    if partial is not None:
        info.append(f"The last {unit} ({partial:%Y-%m-%d}) looks incomplete, so it was left out and is forecast instead.")
    if how == "sum":
        info.append("Check that the first period is complete. A partly covered period gives a total that is too low.")
    if len(y) < 2 * m:
        info.append("There's less than two full cycles of history, so seasonality can't be estimated reliably.")
    return [metrics([("Best method", best), (f"Backtest error per {unit}", results[0]["mean absolute error"]),
                     ("Backtest error %", results[0]["error %"])]),
            chart(f"{value}: history and forecast", "line", labels,
                  [("Actual", list(hist.values) + [None] * horizon), ("Forecast", pad + list(future)),
                   ("Likely low", pad + list(low)), ("Likely high", pad + list(high))], "Period", value),
            table("Forecast", fc, 100), table("Methods compared", pd.DataFrame(results)), notes(info),
            files([save_csv(ctx, fc, "forecast.csv")])]


# ---------- unsupervised ----------

def cluster(ctx, params):
    df = smart_types(ctx.frame(params))[0]
    if len(df) < 10:
        raise PipelineError("Clustering needs at least 10 rows.")
    work = df.sample(min(len(df), CAP), random_state=42)
    X, nums, cats, dropped = features(work)
    cats = [c for c in cats if X[c].nunique() <= 15]
    Z = preprocessor(nums, cats).fit_transform(X[nums + cats]) if nums or cats else None
    if Z is None or len(np.unique(Z, axis=0)) < 3:
        raise PipelineError("There isn't enough variation in this data to form groups.")
    top = min(8, len(np.unique(Z, axis=0)) - 1)
    wanted = str(params.get("clusters") or "")
    candidates = [int(wanted)] if wanted.isdigit() and 2 <= int(wanted) <= top else range(2, top + 1)
    best = None
    for k in candidates:
        labels = KMeans(k, n_init=10, random_state=42).fit_predict(Z)
        if len(set(labels)) < 2:
            continue
        score = silhouette_score(Z, labels, sample_size=min(4000, len(Z)), random_state=42)
        if best is None or score > best[0]:
            best = (score, k, labels)
    if best is None:
        raise PipelineError("No separate groups could be found.")
    score, k, labels = best
    work = work.assign(cluster=[f"Group {i + 1}" for i in labels]) if "cluster" not in work else work.assign(cluster_group=labels + 1)
    key = "cluster" if "cluster_group" not in work else "cluster_group"
    summary = []
    for g, part in work.groupby(key):
        row = {"group": g, "rows": len(part), "share %": round(100 * len(part) / len(work), 1)}
        for c in nums[:6]:
            if c in part:
                row[f"avg {c}"] = part[c].mean()
        for c in cats[:3]:
            mode = part[c].mode()
            row[f"typical {c}"] = mode.iloc[0] if len(mode) else None
        summary.append(row)
    pca = PCA(min(2, Z.shape[1]), random_state=42)
    pts = pca.fit_transform(Z)
    if pts.shape[1] == 1:
        pts = np.column_stack([pts[:, 0], np.zeros(len(pts))])
    take = np.random.RandomState(0).choice(len(pts), min(600, len(pts)), replace=False)
    series = [(f"Group {i + 1}", [{"x": float(pts[j, 0]), "y": float(pts[j, 1])} for j in take if labels[j] == i]) for i in range(k)]
    strength = "clearly separated" if score > 0.5 else "moderately separated" if score > 0.25 else "weakly separated, so treat them as loose segments"
    return [metrics([("Groups", k), ("Silhouette score", score), ("Rows grouped", len(work))]),
            md(f"The groups are **{strength}**."), table("What defines each group", pd.DataFrame(summary)),
            chart("Groups shown in two dimensions (PCA)", "scatter", [], series, "Component 1", "Component 2"),
            notes(["Inputs were standardised so large-valued columns don't dominate."] +
                  ([f"Clustered a sample of {CAP:,} rows."] if len(df) > CAP else []) +
                  (["Left out: " + ", ".join(dropped) + "."] if dropped else [])),
            files([save_csv(ctx, work.sort_index(), "clustered_data.csv")])]


def anomaly(ctx, params):
    df = smart_types(ctx.frame(params))[0]
    nums = [c for c in df.columns if is_num(df[c]) and not is_id_like(c, df[c]) and df[c].nunique() > 1]
    if not nums or len(df) < 20:
        raise PipelineError("Anomaly detection needs a numeric column and at least 20 rows.")
    try:
        share = min(0.2, max(0.005, float(params.get("share") or 2) / 100))
    except (TypeError, ValueError):
        share = 0.02
    X = df[nums].replace([np.inf, -np.inf], np.nan)
    X = X.fillna(X.median()).fillna(0)
    model = IsolationForest(n_estimators=200, random_state=42).fit(X)
    score = -model.score_samples(X)
    n = max(1, int(round(share * len(df))))
    order = np.argsort(score)[::-1][:n]
    med = X.median()
    spread = ((X - med).abs().median() * 1.4826).replace(0, np.nan).fillna(X.std()).replace(0, 1)
    z = (X - med) / spread
    found = df.iloc[order].copy()
    why = []
    for i in order:
        top = z.iloc[i].abs().sort_values(ascending=False).head(2).index
        why.append("; ".join(f"{c} is {'high' if z.iloc[i][c] > 0 else 'low'}" for c in top if abs(z.iloc[i][c]) > 1.5) or "unusual combination")
    found.insert(0, "why it stands out", why)
    found.insert(0, "row number", order + 1)
    return [metrics([("Rows checked", len(df)), ("Rows flagged", n), ("Columns used", len(nums))]),
            table("Most unusual rows", found, 50),
            notes([f"You set the share to flag at {share:.1%}. The method ranks rows; it doesn't discover how many are truly wrong.",
                   "An unusual row isn't necessarily an error. Check each one before removing it."]),
            files([save_csv(ctx, found, "anomalies.csv")])]
