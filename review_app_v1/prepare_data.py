"""
Precompute time-series data for candidate-duplicate groups so the review
app (app.py) can serve group pages instantly instead of re-reading raw
GESLA4 files (some are 50-100MB+) on every page load.

For each station in a group:
  - loads date/time/sea-level/use-flag from the raw GESLA4.1 file
  - keeps only use-flag == 1 rows, at each station's own NATIVE resolution
    (no resampling/interpolation -- stations at different sampling
    intervals are plotted at their own full native length)
  - decimates for browser-friendly plotting using a shared min/max
    envelope binning (see decimate_envelope below) -- every trace in a
    group (each station, each residual, and later the AUTO overlay) is
    decimated against the SAME fixed time bins, spanning the group's
    overall time range. This matters for two reasons a naive per-trace
    stride decimation gets wrong:
      1. Two traces with IDENTICAL underlying values (e.g. the AUTO
         output over a period where it's just copying its anchor
         station verbatim) must decimate to the SAME displayed points,
         or they visually diverge even though the data is identical.
      2. Picking every Nth raw row (uniform stride) aliases a periodic
         tidal signal into a misleading jagged sawtooth as you zoom
         out. Reporting the true min AND max observed value within each
         shared bin (still real, un-interpolated data points) shows the
         actual envelope instead.
  bin_start/bin_end/n_bins are stored in each group's cache file so a
  later augmentation step (add_auto_trace.py) can decimate the AUTO
  series against the identical bins.

Residuals are computed per-group against a "primary" station (the one with
the most valid native-resolution points in the group), by nearest-time
matching within a tolerance (since stations may have different native
resolutions and don't share timestamps exactly), then decimated the same
shared-bin way.

At full scale (1200+ groups / 3000+ stations) a single JSON blob would be
too large to load into the Flask process's memory and re-parse on every
restart, so each group is written to its own file and the app lazy-loads
groups on request:

  review_app/cache/groups/<group_id>.json   -- per-group station+residual data
  review_app/cache/index.json               -- lightweight list of all groups
                                                (id, station names, primary,
                                                lon/lat bbox) for the index page

Usage:
  py prepare_data.py            # process ALL groups, skip ones already cached
  py prepare_data.py 10         # process only the first 10 groups
  py prepare_data.py --force    # reprocess everything, ignore existing cache
"""

import json
import os
import sys

import numpy as np
import pandas as pd

# Data folder (GESLA4.1, old/filtering/Files, duplicates_auto); paths are relative to it.
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
GESLA_DIR = os.path.join(GESLA_ROOT, "GESLA4.1")
FILES_DIR = os.path.join(GESLA_ROOT, "old", "filtering", "Files")
DUPLICATES_CSV = os.path.join(FILES_DIR, "Duplicates_GESLA4_2km.csv")
RECORD_LENGTHS_CSV = os.path.join(FILES_DIR, "Record_lengths_GESLA4.csv")
CACHE_DIR = os.path.join(os.path.dirname(__file__), "cache")
GROUPS_DIR = os.path.join(CACHE_DIR, "groups")
INDEX_FILE = os.path.join(CACHE_DIR, "index.json")

HEADER_LINES = 41
MAX_POINTS = 15000  # per trace, for browser plotting performance
ASOF_TOLERANCE = pd.Timedelta("30min")  # for matching residuals across stations with different native resolutions


def parse_header_meta(header_lines):
    """Pull SITE NAME / COUNTRY / CONTRIBUTOR (the source institution, not
    its WEBSITE/CONTACT sub-fields) out of the GESLA4 header block."""
    meta = {"site_name": None, "country": None, "contributor": None}
    for ln in header_lines:
        ln = ln.rstrip("\n")
        if ln.startswith("# SITE NAME"):
            meta["site_name"] = ln.split("SITE NAME", 1)[1].strip()
        elif ln.startswith("# COUNTRY"):
            meta["country"] = ln.split("COUNTRY", 1)[1].strip()
        elif ln.startswith("# CONTRIBUTOR WEBSITE") or ln.startswith("# CONTRIBUTOR CONTACT"):
            continue
        elif ln.startswith("# CONTRIBUTOR"):
            meta["contributor"] = ln.split("CONTRIBUTOR", 1)[1].strip()
    return meta


def load_station_series(name):
    path = os.path.join(GESLA_DIR, name)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        header = [next(f) for _ in range(HEADER_LINES)]
        meta = parse_header_meta(header)
        df = pd.read_csv(
            f,
            sep=r"\s+",
            header=None,
            usecols=[0, 1, 2, 4],
            names=["date", "time", "sl", "use"],
            dtype={"date": str, "time": str, "sl": float, "use": np.int8},
            engine="c",
        )
    dt = pd.to_datetime(df["date"] + " " + df["time"], format="%Y/%m/%d %H:%M:%S")
    s = pd.Series(df["sl"].to_numpy(), index=dt)
    s = s[df["use"].to_numpy() == 1]
    s = s[~s.index.duplicated(keep="first")].sort_index()
    return s, meta


def compute_residual(primary_valid, other_valid):
    """Nearest-time-matched residual (other - primary) at native
    resolution -- no shared grid assumed, since stations can differ in
    sampling interval."""
    p = primary_valid.rename("p").reset_index().rename(columns={"index": "t"}).sort_values("t")
    o = other_valid.rename("o").reset_index().rename(columns={"index": "t"}).sort_values("t")
    merged = pd.merge_asof(p, o, on="t", tolerance=ASOF_TOLERANCE, direction="nearest").dropna()
    if merged.empty:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    return pd.Series((merged["o"] - merged["p"]).to_numpy(), index=pd.DatetimeIndex(merged["t"]))


def make_bin_edges(start, end, max_points=MAX_POINTS):
    n_bins = max(1, max_points // 2)
    return pd.date_range(start, end, periods=n_bins + 1)


def decimate_envelope(series, edges):
    """Keep the true min and max (real, observed values -- never
    synthesized) within each shared bin. Falls back to returning the
    series untouched if it already fits under the point budget."""
    n_bins = len(edges) - 1
    if len(series) <= n_bins * 2:
        return series.sort_index()

    codes = pd.cut(series.index, bins=edges, labels=False, include_lowest=True)
    valid = ~pd.isna(codes)
    if not valid.any():
        return series.sort_index()
    s = series[valid]
    codes = pd.Series(codes[valid], index=s.index)

    grouped = pd.DataFrame({"v": s.to_numpy(), "bin": codes.to_numpy()}, index=s.index)
    agg = grouped.groupby("bin")["v"].agg(["idxmin", "idxmax"])
    mins = s.loc[agg["idxmin"]]
    maxs = s.loc[agg["idxmax"]]
    combined = pd.concat([mins, maxs]).sort_index()
    return combined[~combined.index.duplicated(keep="first")]


GAP_BREAK_FACTOR = 5  # a real time gap wider than this many bin-widths gets an explicit line break,
                       # so Plotly doesn't draw a straight connector across genuinely missing data
                       # (e.g. a station/segment that was dropped, or a real multi-year outage)


def to_json_with_breaks(s, edges):
    """Serialize a (possibly gappy) series to times/values, inserting a
    null value at the midpoint of any gap wider than GAP_BREAK_FACTOR
    bins -- Plotly treats a null y-value as a line break instead of
    connecting straight across the gap."""
    times = s.index.strftime("%Y-%m-%dT%H:%M:%S").tolist()
    values = [round(float(v), 4) for v in s.to_numpy()]
    if len(edges) > 1 and len(s) > 1:
        bin_width = (edges[-1] - edges[0]) / (len(edges) - 1)
        gap_threshold = bin_width * GAP_BREAK_FACTOR
        out_t, out_v = [times[0]], [values[0]]
        idx = s.index
        for i in range(1, len(idx)):
            if idx[i] - idx[i - 1] > gap_threshold:
                mid = idx[i - 1] + (idx[i] - idx[i - 1]) / 2
                out_t.append(mid.strftime("%Y-%m-%dT%H:%M:%S"))
                out_v.append(None)
            out_t.append(times[i])
            out_v.append(values[i])
        times, values = out_t, out_v
    return times, values


def series_to_json(s, edges):
    s = s.dropna()
    s = decimate_envelope(s, edges)
    times, values = to_json_with_breaks(s, edges)
    return {"times": times, "values": values}


def process_group(gid, rows, record_lengths):
    stations_raw = {}
    for _, row in rows.iterrows():
        name = row["Tides"]
        try:
            native, meta = load_station_series(name)
        except Exception as e:
            print(f"    FAILED {name}: {e}", flush=True)
            continue
        stations_raw[name] = (row, native, meta)

    if not stations_raw:
        return None

    primary_name = max(stations_raw, key=lambda n: stations_raw[n][1].count())

    bin_start = min(native.index.min() for _, native, _ in stations_raw.values())
    bin_end = max(native.index.max() for _, native, _ in stations_raw.values())
    edges = make_bin_edges(bin_start, bin_end)

    stations_out = []
    for name, (row, native, meta) in stations_raw.items():
        completeness = record_lengths.loc[name, "Completeness"] if name in record_lengths.index else None
        entry = series_to_json(native, edges)
        entry.update(
            {
                "name": name,
                "record": None if pd.isna(row["Record"]) else float(row["Record"]),
                "completeness": None if completeness is None or pd.isna(completeness) else round(float(completeness), 1),
                "year_init": None if pd.isna(row["Year_init"]) else int(row["Year_init"]),
                "year_end": None if pd.isna(row["Year_end"]) else int(row["Year_end"]),
                "lon": float(row["lon"]),
                "lat": float(row["lat"]),
                "site_name": meta["site_name"],
                "country": meta["country"],
                "contributor": meta["contributor"],
            }
        )
        stations_out.append(entry)

    primary_native = stations_raw[primary_name][1]
    residuals_out = []
    for name, (row, native, meta) in stations_raw.items():
        if name == primary_name:
            continue
        resid = compute_residual(primary_native, native)
        r_json = series_to_json(resid, edges)
        r_json["name"] = name
        residuals_out.append(r_json)

    return {
        "stations": stations_out,
        "residuals": residuals_out,
        "primary": primary_name,
        "bin_start": bin_start.isoformat(),
        "bin_end": bin_end.isoformat(),
    }


def main():
    args = sys.argv[1:]
    force = "--force" in args
    args = [a for a in args if a != "--force"]
    n_groups = int(args[0]) if args else None

    dup = pd.read_csv(DUPLICATES_CSV)
    dup = dup.dropna(subset=["Group"])
    dup["Group"] = dup["Group"].astype(int)
    all_group_ids = list(dict.fromkeys(dup["Group"].tolist()))
    group_ids = all_group_ids[:n_groups] if n_groups is not None else all_group_ids

    record_lengths = pd.read_csv(RECORD_LENGTHS_CSV).set_index("Name")

    os.makedirs(GROUPS_DIR, exist_ok=True)

    # start from whatever's already indexed so a partial/limited run (e.g.
    # `prepare_data.py 30`) updates just those groups instead of truncating
    # the index down to only the groups processed this run
    index_by_gid = {}
    if os.path.exists(INDEX_FILE):
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            for e in json.load(f):
                index_by_gid[e["group"]] = e

    total = len(group_ids)
    print(f"{total} groups to process (force={force})", flush=True)

    n_done = n_skipped = n_failed = 0
    import time
    t0 = time.time()

    for i, gid in enumerate(group_ids, 1):
        out_path = os.path.join(GROUPS_DIR, f"{gid}.json")

        if not force and os.path.exists(out_path):
            n_skipped += 1
            with open(out_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            index_by_gid[gid] = {
                "group": gid,
                "stations": [s["name"] for s in cached["stations"]],
                "primary": cached["primary"],
                "n_stations": len(cached["stations"]),
            }
        else:
            rows = dup[dup["Group"] == gid]
            result = process_group(gid, rows, record_lengths)
            if result is None:
                n_failed += 1
            else:
                with open(out_path, "w", encoding="utf-8") as f:
                    json.dump(result, f)
                n_done += 1
                index_by_gid[gid] = {
                    "group": gid,
                    "stations": [s["name"] for s in result["stations"]],
                    "primary": result["primary"],
                    "n_stations": len(result["stations"]),
                }

        if i % 25 == 0 or i == total:
            elapsed = time.time() - t0
            rate = i / elapsed if elapsed > 0 else 0
            eta = (total - i) / rate if rate > 0 else float("nan")
            print(f"{i}/{total}  done={n_done} skipped={n_skipped} failed={n_failed}  "
                  f"({rate:.1f} groups/s, ETA {eta/60:.1f} min)", flush=True)
            # write the index incrementally so the app can serve already-cached
            # groups while the rest of a long run is still in progress
            ordered = [index_by_gid[g] for g in all_group_ids if g in index_by_gid]
            with open(INDEX_FILE, "w", encoding="utf-8") as f:
                json.dump(ordered, f)

    ordered = [index_by_gid[g] for g in all_group_ids if g in index_by_gid]
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(ordered, f)

    print(f"\nWrote {len(ordered)} group index entries -> {INDEX_FILE}")
    print(f"done={n_done} skipped(existing)={n_skipped} failed(no usable stations)={n_failed}")


if __name__ == "__main__":
    main()
