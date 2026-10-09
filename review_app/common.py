"""
Shared paths and helpers for the version 2 duplicate review app.

Version 2 leaves version 1 (Python/review_app) and its review file untouched.
It reads the same inputs, applies a quality screening, and writes its own
cache and its own review file:

  review_app/cache/index.json              groups that pass the screening
  review_app/cache/groups/<gid>.json.gz    per-group plot data (compressed)
  review_app/data/screening_v2.csv         every candidate station, with its
                                              quality label and whether it is reviewed
  review_app/data/review_v2.csv            reviewer decisions, one row per station

Paths can be overridden with environment variables (see below), so the folder
can later be packaged for colleagues like version 1.
"""

import gzip
import json
import os

import numpy as np
import pandas as pd

APP_DIR = os.path.dirname(os.path.abspath(__file__))
# Data folder: GESLA_ROOT if set; else the review-data package unzipped into the repository
# (review_data/, for reviewing on another computer); else the folder that contains the repository.
_PACKAGE = os.path.abspath(os.path.join(APP_DIR, "..", "review_data"))
GESLA_ROOT = os.environ.get("GESLA_ROOT") or (
    _PACKAGE if os.path.isdir(_PACKAGE) else os.path.abspath(os.path.join(APP_DIR, "..", "..")))

GESLA_DIR = os.environ.get("GESLA_STATIONS_DIR", os.path.join(GESLA_ROOT, "GESLA4.1"))
FILES_DIR = os.environ.get("GESLA_FILES_DIR", os.path.join(GESLA_ROOT, "old", "filtering", "Files"))
DUPLICATES_CSV = os.path.join(FILES_DIR, "Duplicates_GESLA4_2km.csv")  # read only (version 1 decisions live here)
AUTO_ROOT = os.environ.get("GESLA_AUTO_DIR", os.path.join(GESLA_ROOT, "duplicates_auto"))
AUTO_STATIONS_DIR = os.path.join(AUTO_ROOT, "stations")
AUTO_RESULTS_CACHE = os.path.join(AUTO_ROOT, "results_cache")
# automated pipeline version 2 (pipeline/): used wherever it has a result for a group
AUTO_V2_ROOT = os.environ.get("GESLA_AUTO_V2_DIR", os.path.join(GESLA_ROOT, "deduplicated_auto_v2"))
AUTO_V2_STATIONS_DIR = os.path.join(AUTO_V2_ROOT, "stations")
AUTO_V2_RESULTS_CACHE = os.path.join(AUTO_V2_ROOT, "results_cache")
V1_CACHE_GROUPS = os.environ.get(
    "GESLA_V1_CACHE", os.path.join(GESLA_ROOT, "Python", "review_app", "cache", "groups"))

CACHE_DIR = os.path.join(APP_DIR, "cache")
GROUPS_DIR = os.path.join(CACHE_DIR, "groups")
INDEX_FILE = os.path.join(CACHE_DIR, "index.json")
DATA_DIR = os.path.join(APP_DIR, "data")
SCREENING_CSV = os.path.join(DATA_DIR, "screening_v2.csv")
REVIEW_CSV = os.path.join(DATA_DIR, "review_v2.csv")

# Screening rule: only stations whose header says this are reviewed.
GOOD_QUALITY = "No obvious issues"

HEADER_LINES = 41
MAX_POINTS = 15000                      # overview: points per trace (min/max envelope)
DETAIL_POINTS = 8000                    # zoomed view: points per trace
ASOF_TOLERANCE = pd.Timedelta("30min")  # time matching for residuals
GAP_BREAK_FACTOR = 5                    # gaps wider than this many bins are drawn as breaks


# ----------------------------------------------------------------- station files
QUALITY_PREFIX = "# OVERALL RECORD QUALITY"


def station_quality(name):
    """The OVERALL RECORD QUALITY header value of a GESLA-4.1 station file."""
    with open(os.path.join(GESLA_DIR, name), "r", encoding="utf-8", errors="replace") as f:
        for _ in range(HEADER_LINES):
            line = f.readline()
            if line.startswith(QUALITY_PREFIX):
                return line[len(QUALITY_PREFIX):].strip()
            if not line.startswith("#"):
                break
    return ""


def load_series(path):
    """Usable observations (use flag 1) of a GESLA-format file as a sorted Series."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for _ in range(HEADER_LINES):
            next(f)
        df = pd.read_csv(
            f, sep=r"\s+", header=None, usecols=[0, 1, 2, 4],
            names=["date", "time", "sl", "use"],
            dtype={"date": str, "time": str, "sl": float, "use": np.int8}, engine="c",
        )
    t = pd.to_datetime(df["date"] + " " + df["time"], format="%Y/%m/%d %H:%M:%S")
    s = pd.Series(df["sl"].to_numpy(), index=t)
    s = s[df["use"].to_numpy() == 1]
    return s[~s.index.duplicated(keep="first")].sort_index()


def residual(primary, other):
    """other minus primary, matched to the nearest time within ASOF_TOLERANCE."""
    p = primary.rename("p").rename_axis("t").reset_index()
    o = other.rename("o").rename_axis("t").reset_index()
    m = pd.merge_asof(p, o, on="t", tolerance=ASOF_TOLERANCE, direction="nearest").dropna()
    return pd.Series((m["o"] - m["p"]).to_numpy(), index=pd.DatetimeIndex(m["t"]))


# ------------------------------------------------------------------ decimation
def bin_edges(start, end, max_points=MAX_POINTS):
    return pd.date_range(pd.Timestamp(start), pd.Timestamp(end), periods=max(1, max_points // 2) + 1)


def envelope(series, edges):
    """Real minimum and maximum observation in each shared time bin."""
    n_bins = len(edges) - 1
    if len(series) <= n_bins * 2:
        return series.sort_index()
    codes = pd.cut(series.index, bins=edges, labels=False, include_lowest=True)
    ok = ~pd.isna(codes)
    if not ok.any():
        return series.sort_index()
    s = series[ok]
    frame = pd.DataFrame({"v": s.to_numpy(), "bin": np.asarray(codes[ok])}, index=s.index)
    agg = frame.groupby("bin")["v"].agg(["idxmin", "idxmax"])
    both = pd.concat([s.loc[agg["idxmin"]], s.loc[agg["idxmax"]]]).sort_index()
    return both[~both.index.duplicated(keep="first")]


def to_plot(series, edges):
    """{"times", "values"} with null breaks across gaps wider than GAP_BREAK_FACTOR bins."""
    s = envelope(series.dropna(), edges)
    times = s.index.strftime("%Y-%m-%dT%H:%M:%S").tolist()
    values = [round(float(v), 4) for v in s.to_numpy()]
    if len(edges) > 1 and len(s) > 1:
        gap = (edges[-1] - edges[0]) / (len(edges) - 1) * GAP_BREAK_FACTOR
        out_t, out_v = [times[0]], [values[0]]
        idx = s.index
        for i in range(1, len(idx)):
            if idx[i] - idx[i - 1] > gap:
                out_t.append((idx[i - 1] + (idx[i] - idx[i - 1]) / 2).strftime("%Y-%m-%dT%H:%M:%S"))
                out_v.append(None)
            out_t.append(times[i])
            out_v.append(values[i])
        times, values = out_t, out_v
    return {"times": times, "values": values}


def raw_plot(series):
    """Every observation, unchanged. The line is broken where the gap between
    two observations exceeds GAP_BREAK_FACTOR times the typical sampling interval."""
    s = series.dropna().sort_index()
    if s.empty:
        return {"times": [], "values": []}
    t = s.index
    times = t.strftime("%Y-%m-%dT%H:%M:%S").to_numpy()
    values = np.round(s.to_numpy().astype(float), 4)
    if len(s) < 3:
        return {"times": times.tolist(), "values": values.tolist()}
    steps = np.diff(t.asi8)
    gap = np.median(steps) * GAP_BREAK_FACTOR
    breaks = np.flatnonzero(steps > gap) + 1
    mids = (t[breaks - 1] + (t[breaks] - t[breaks - 1]) / 2).strftime("%Y-%m-%dT%H:%M:%S").to_numpy()
    out_t = np.insert(times.astype(object), breaks, mids.astype(object)).tolist()
    out_v = np.insert(values.astype(object), breaks, None).tolist()
    return {"times": out_t, "values": out_v}


# ---------------------------------------------------------------- cache files
def group_path(gid):
    return os.path.join(GROUPS_DIR, f"{gid}.json.gz")


def write_group(gid, data):
    os.makedirs(GROUPS_DIR, exist_ok=True)
    tmp = group_path(gid) + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, group_path(gid))


def read_group(gid):
    path = group_path(gid)
    if not os.path.exists(path):
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)
