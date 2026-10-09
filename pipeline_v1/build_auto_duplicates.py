"""
Automated deduplication of GESLA4 candidate-duplicate groups
(filtering/Files/Duplicates_GESLA4_2km.csv).

A "candidate group" is just everything within 2km of everything else --
that's a DISTANCE test, not a same-station test. Two genuinely different
gauges (e.g. two different named points on the same river/channel) can
easily land in one group. So before any tagging happens, each group is
first split into name-similarity clusters, and only stations within the
same cluster are ever combined. A cluster with only one station is left
alone entirely (decision LEAVE_AS_IS, no output file) -- there's nothing
to merge, and it certainly shouldn't get folded into a same-2km neighbor
just because they're close together.

For each surviving multi-station cluster, builds ONE combined time series
by TAGGING stations together at native resolution -- literally
concatenating each station's own raw rows over the time range it's chosen
to contribute, with NO resampling, no interpolation, and no
value-shifting/blending. Written in GESLA4 format (41-line header,
5-column data) to duplicates_auto/stations/<anchor_station>_AUTO.

METHOD ("tagging", per project guidance -- not a blended merge)
-----------------------------------------------------------------
0. Name-similarity clustering: stations in a 2km group are only
   considered the same physical site if their header SITE NAME strings
   are similar enough (difflib ratio >= NAME_SIM_THRESHOLD). Groups split
   into more than one cluster this way are handled independently --
   e.g. a 4-station group could yield one 3-station merge and one
   1-station "leave as is".

1. Provider tiers (best to worst), used to rank stations WITHIN a
   name-cluster:
     tier 1: UHSLC research-quality ("*-uhslc_rq") -- best QC
     tier 2: UHSLC fast-delivery ("*-uhslc_fd") -- looser QC, but usually
             extends more recent / longer than the lagged rq product
     tier 3: everything else (national/regional agencies -- default,
             presumed original data producers)
     tier 4: known multi-country aggregators/redistributors that
             repackage other agencies' data and are generally lower
             quality: CMEMS, BODC, GLOSS, ESEAS
   Stations are ranked by (tier, then native time resolution -- finer
   beats coarser, e.g. a 10-minute station outranks an hourly one within
   the same tier, so the higher-resolution record governs any overlap --
   then effective record length -- the project's "Record" column:
   (Year_end-Year_init+1) x Completeness%).

2. The top-ranked station in a cluster becomes its ANCHOR. Every
   lower-ranked station in the SAME cluster is considered, in priority
   order, only for the CALENDAR DAYS its own valid data covers that
   nothing higher-priority already covers -- i.e. it can only extend or
   fill gaps in the record, never override the anchor where the anchor
   has data. Coverage is tracked day-by-day rather than as one overall
   date span, so a candidate whose span merely falls inside the anchor's
   can still contribute wherever the anchor has internal gaps (e.g. an
   old station that's only 50% complete). A contiguous run of
   newly-covered days becomes one tagged segment; a single station can
   contribute several separate runs if it fills more than one gap.

3. Before tagging a candidate's uncovered portion on, a datum-compatibility
   check runs against the anchor:
     - If there's enough direct overlap (>=20 nearest-matched valid
       samples within a 30-minute tolerance), a median offset over the
       matched pairs is estimated.
     - If there's NOT enough direct overlap (e.g. the anchor's record
       ends years before the candidate's begins -- exactly the case that
       let bad merges slip through before this fix), the two series'
       overall means are compared instead as a fallback signal.
   Either way, if the resulting |offset| >= 0.20 m (a likely different
   reference datum, not just duplicate noise), the candidate is NOT
   aligned/corrected -- it is either dropped entirely (if the anchor's
   own effective record is longer) or it REPLACES the anchor outright
   (if the candidate is longer), and every other station in the cluster
   is re-evaluated against the new anchor from scratch. If the offset is
   extreme (>=10 m -- far beyond any plausible benchmark/sensor
   difference between duplicates of the same station), no replacement is
   considered at all: that's treated as evidence the name-similarity
   clustering false-matched two different physical stations, and that
   station is pulled back out as its own standalone LEAVE_AS_IS entry.

   Tier-4 (aggregator) candidates are skipped entirely -- not even
   considered as gap-fillers -- whenever a tier 1-3 station is present in
   the cluster; they're only eligible when nothing better exists at all.

4. The final output is the union of the surviving stations' own raw rows
   (values, QC flags, and gaps included verbatim, exactly as each source
   file recorded them) within their assigned segment, concatenated in
   chronological order. Native resolution is preserved per segment --
   segments from different stations may have different sampling
   intervals; nothing is invented at the seams.

OUTPUT
------
  duplicates_auto/stations/<anchor_name>_AUTO      one file per surviving
                                                     multi-station cluster
  duplicates_auto/Duplicates_GESLA4_2km_AUTO.csv    per-row AUTO_Role /
      AUTO_Tier / AUTO_DatumOffset_m / AUTO_OverlapCorr / AUTO_SegmentRange,
      and on each cluster's anchor row (or, for a singleton, on its own
      row): AUTO_Decision / AUTO_Confidence / AUTO_OutputFile

Usage:
  py build_auto_duplicates.py            # all groups, skip cached
  py build_auto_duplicates.py 30         # only the first 30 groups
  py build_auto_duplicates.py --force    # reprocess everything
"""

import datetime
import difflib
import json
import os
import sys
import time

import numpy as np
import pandas as pd

# Data folder (GESLA4.1, old/filtering/Files, duplicates_auto); paths are relative to it.
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
GESLA_DIR = os.path.join(GESLA_ROOT, "GESLA4.1")
FILES_DIR = os.path.join(GESLA_ROOT, "old", "filtering", "Files")
DUPLICATES_CSV = os.path.join(FILES_DIR, "Duplicates_GESLA4_2km.csv")
OUT_ROOT = os.path.join(GESLA_ROOT, "duplicates_auto")
STATIONS_DIR = os.path.join(OUT_ROOT, "stations")
RESULTS_CACHE_DIR = os.path.join(OUT_ROOT, "results_cache")
OUT_CSV = os.path.join(OUT_ROOT, "Duplicates_GESLA4_2km_AUTO.csv")

HEADER_LINES = 41
MIN_OVERLAP_SAMPLES = 20     # matched valid samples needed to trust a direct-overlap offset estimate
DATUM_MISMATCH_M = 0.20      # meters; offset/mean-difference at/above this -> different reference level.
                              # Tide gauge duplicates of the SAME physical station should track within a
                              # few cm; real datum differences between distinct sensors/benchmarks were
                              # observed as small as ~0.4-0.6m, so 1.0m was too lenient.
HIGH_CONF_RESID_STD = 0.30   # meters
HIGH_CONF_MIN_CORR = 0.90
EXTREME_MISMATCH_M = 10.0    # meters; an offset this large isn't "different datum/benchmark" (those run
                              # well under a few meters, e.g. Acapulco's ~3.3m sensor-benchmark gap), it's
                              # evidence the name-similarity clustering grouped two genuinely different
                              # physical stations together -- reclassify the whole cluster as LEAVE_AS_IS
                              # instead of silently keeping just the anchor
ASOF_TOLERANCE = pd.Timedelta("30min")
MAX_ANCHOR_RESTARTS = 10     # safety cap; record length strictly increases each restart so this can't cycle
NAME_SIM_THRESHOLD = 0.5     # difflib ratio on normalized SITE NAME below which two stations in the
                              # same 2km group are treated as different physical sites, not duplicates


def source_tag(station_name):
    return station_name.rsplit("-", 1)[-1]


def tier_of(station_name):
    tag = source_tag(station_name)
    if tag == "uhslc_rq":
        return 1
    if tag == "uhslc_fd":
        return 2
    if tag in {"cmems", "bodc", "gloss", "eseas"}:
        return 4
    return 3


def normalize_name(s):
    return (s or "").strip().lower().replace("_", " ").replace("-", " ")


def name_similarity(a, b):
    """Plain SequenceMatcher ratio penalizes a short base name against a
    decorated variant (e.g. "Ambes" vs "AmbesTG_60minute" -- just a tide-
    gauge marker and resolution suffix appended) more than it should,
    since ratio scales with the LENGTH difference, not whether the extra
    text is meaningful. If the shorter name is fully contained in the
    longer one, boost toward a match; genuinely different names sharing
    a substring by coincidence get caught later by the datum-magnitude
    safety net instead (see EXTREME_MISMATCH_M), so it's fine to be
    generous here."""
    na, nb = normalize_name(a), normalize_name(b)
    base_ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(shorter) >= 4 and shorter in longer:
        containment_ratio = len(shorter) / len(longer)
        return max(base_ratio, min(1.0, containment_ratio + 0.35))
    return base_ratio


def cluster_by_name(station_names, site_name_of):
    """Union-find over pairwise SITE NAME similarity. Returns a list of
    clusters (each a list of station names), order-preserving."""
    parent = {n: n for n in station_names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i, a in enumerate(station_names):
        for b in station_names[i + 1:]:
            if name_similarity(site_name_of[a], site_name_of[b]) >= NAME_SIM_THRESHOLD:
                union(a, b)

    groups = {}
    for n in station_names:
        groups.setdefault(find(n), []).append(n)
    return list(groups.values())


def parse_header(header_lines):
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


def load_station_raw(name):
    """Full raw rows, unmodified -- including the source's own gap/missing
    rows and QC flags. Also returns the valid (use==1) subset as a Series
    for range/offset/correlation bookkeeping."""
    path = os.path.join(GESLA_DIR, name)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        header = [next(f) for _ in range(HEADER_LINES)]
        meta = parse_header(header)
        df = pd.read_csv(
            f, sep=r"\s+", header=None, usecols=[0, 1, 2, 3, 4],
            names=["date", "time", "sl", "qc", "use"],
            dtype={"date": str, "time": str, "sl": float, "qc": int, "use": np.int8},
            engine="c",
        )
    dt = pd.to_datetime(df["date"] + " " + df["time"], format="%Y/%m/%d %H:%M:%S")
    df = df.set_index(dt).sort_index()
    df = df[~df.index.duplicated(keep="first")]
    valid = df.loc[df["use"] == 1, "sl"]
    return df, valid, meta


def native_resolution_seconds(index):
    """Modal positive time step of a station's own raw grid (e.g. 3600s
    for hourly, 600s for 10-minute). None if it can't be determined
    (fewer than 2 timestamps, or all non-positive diffs)."""
    diffs = index.to_series().diff().dropna()
    diffs = diffs[diffs > pd.Timedelta(0)]
    if diffs.empty:
        return None
    return diffs.mode().iloc[0].total_seconds()


def valid_days(index):
    """Set of calendar days (midnight-normalized Timestamps) on which
    there's at least one valid sample."""
    return set(index.normalize())


def days_to_runs(days):
    """Sorted set of calendar days -> list of (run_start, run_end)
    contiguous-day ranges."""
    days_sorted = sorted(days)
    if not days_sorted:
        return []
    runs = []
    run_start = prev = days_sorted[0]
    one_day = pd.Timedelta(days=1)
    for d in days_sorted[1:]:
        if d - prev > one_day:
            runs.append((run_start, prev))
            run_start = d
        prev = d
    runs.append((run_start, prev))
    return runs


def overlap_stats(anchor_valid, cand_valid, window):
    """Nearest-time-matched offset/std/corr between anchor and candidate
    valid values within `window` = (start, end). Returns None if too few
    matched pairs to trust."""
    a = anchor_valid[(anchor_valid.index >= window[0]) & (anchor_valid.index <= window[1])]
    c = cand_valid[(cand_valid.index >= window[0]) & (cand_valid.index <= window[1])]
    if a.empty or c.empty:
        return None
    a_df = a.rename("a").reset_index().rename(columns={"index": "t"}).sort_values("t")
    c_df = c.rename("c").reset_index().rename(columns={"index": "t"}).sort_values("t")
    merged = pd.merge_asof(a_df, c_df, on="t", tolerance=ASOF_TOLERANCE, direction="nearest").dropna()
    if len(merged) < MIN_OVERLAP_SAMPLES:
        return None
    diff = merged["a"] - merged["c"]
    offset = float(diff.median())
    resid_std = float(diff.std())
    corr = float(merged["a"].corr(merged["c"])) if merged["a"].nunique() > 1 and merged["c"].nunique() > 1 else None
    return {"offset": offset, "resid_std": resid_std, "corr": corr, "n": len(merged), "basis": "overlap"}


def mean_fallback_stats(reference_valid, cand_valid):
    """When there's no usable direct overlap (e.g. a gap between the
    reference's record and the candidate's), compare overall means as a
    coarser datum-compatibility signal."""
    if reference_valid.empty or cand_valid.empty:
        return None
    offset = float(reference_valid.mean() - cand_valid.mean())
    return {"offset": offset, "resid_std": None, "corr": None, "n": 0, "basis": "mean"}


def nearest_kept_reference(kept_bounds, cand_start, cand_end):
    """kept_bounds: {station_name: (min_start, max_end)} for everything
    tagged on so far. Returns whichever is chronologically closest to the
    candidate's own span -- used for the no-overlap mean fallback so a
    candidate's compatibility is judged against a temporally-nearby
    reference, not a (possibly decades-distant) original anchor, which
    would otherwise confuse real long-term drift/seasonal effects for an
    actual datum mismatch."""
    best_name, best_dist = None, None
    for name, (s, e) in kept_bounds.items():
        if e < cand_start:
            dist = cand_start - e
        elif s > cand_end:
            dist = s - cand_end
        else:
            dist = pd.Timedelta(0)
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best_name = name
    return best_name


def build_from_anchor(stations, loaded, anchor_name, restarts=0):
    """stations: priority-ordered list of station names WITHIN ONE
    name-cluster (best first). Returns a dict describing the final tagged
    segments + per-station audit info, or recurses with a new anchor if a
    mismatch replacement occurs.

    Coverage is tracked at the level of individual calendar DAYS (not just
    each station's overall min/max date range) -- otherwise a candidate
    whose date span merely falls inside the anchor's would be discarded
    as "redundant" even if the anchor has substantial internal gaps (e.g.
    an old paper-record station that's only 50% complete) the candidate
    could genuinely fill. A contiguous run of previously-uncovered days
    becomes one tagged segment; a station can contribute several runs if
    it fills more than one gap.

    Tier-4 (known aggregator) candidates are skipped entirely whenever a
    tier 1-3 anchor is already in use -- they're only eligible to anchor
    or contribute when nothing better exists in the cluster at all (see
    tier_of / PROVIDER_TIER docs above)."""
    anchor_valid = loaded[anchor_name]["valid"]
    a_start, a_end = anchor_valid.index.min(), anchor_valid.index.max()
    anchor_record = loaded[anchor_name]["record"]
    anchor_days = valid_days(anchor_valid.index)
    anchor_tier = tier_of(anchor_name)

    kept_segments = [(anchor_name, a_start, a_end)]
    kept_bounds = {anchor_name: (a_start, a_end)}
    covered_days = set(anchor_days)
    audit = {anchor_name: {"role": "PRIMARY", "offset": None, "corr": None, "n_overlap": None, "basis": None}}

    for name in stations:
        if name == anchor_name or name not in loaded:
            continue

        if tier_of(name) == 4 and anchor_tier <= 3:
            audit[name] = {"role": "EXCLUDED_LOW_QUALITY_TIER", "offset": None, "corr": None, "n_overlap": None, "basis": None}
            continue

        cand_valid = loaded[name]["valid"]
        if cand_valid.empty:
            audit[name] = {"role": "NO_VALID_DATA", "offset": None, "corr": None, "n_overlap": None, "basis": None}
            continue

        cand_days = valid_days(cand_valid.index)
        uncovered_days = cand_days - covered_days
        if not uncovered_days:
            audit[name] = {"role": "UNUSED", "offset": None, "corr": None, "n_overlap": None, "basis": None}
            continue

        overlap_days = cand_days & anchor_days
        if overlap_days:
            ov_start, ov_end = min(overlap_days), max(overlap_days) + pd.Timedelta(days=1)
            stats = overlap_stats(anchor_valid, cand_valid, (ov_start, ov_end))
        else:
            stats = None
        if stats is None:
            ref_name = nearest_kept_reference(kept_bounds, cand_valid.index.min(), cand_valid.index.max())
            reference_valid = loaded[ref_name]["valid"] if ref_name else anchor_valid
            stats = mean_fallback_stats(reference_valid, cand_valid)

        if stats is not None and abs(stats["offset"]) >= DATUM_MISMATCH_M:
            is_extreme = abs(stats["offset"]) >= EXTREME_MISMATCH_M
            if not is_extreme and loaded[name]["record"] > anchor_record and restarts < MAX_ANCHOR_RESTARTS:
                return build_from_anchor(stations, loaded, name, restarts + 1)
            audit[name] = {
                "role": "DATUM_MISMATCH_DROPPED", "offset": stats["offset"],
                "corr": stats["corr"], "n_overlap": stats["n"], "basis": stats["basis"],
            }
            continue

        for run_start, run_end in days_to_runs(uncovered_days):
            kept_segments.append((name, run_start, run_end + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)))
        covered_days |= uncovered_days
        kept_bounds[name] = (cand_valid.index.min(), cand_valid.index.max())
        audit[name] = {
            "role": "CONTRIBUTOR",
            "offset": stats["offset"] if stats else None,
            "corr": stats["corr"] if stats else None,
            "n_overlap": stats["n"] if stats else 0,
            "basis": stats["basis"] if stats else None,
        }

    kept_segments.sort(key=lambda seg: seg[1])
    return {
        "anchor": anchor_name,
        "segments": kept_segments,
        "audit": audit,
    }


def merge_group(station_rows, record_lengths):
    """Loads every station in a 2km candidate group, splits it into
    name-similarity clusters, and returns a list of per-cluster results:
    {"singleton": True, "station": name, "tier": n} for a lone/left-as-is
    station, or the full build_from_anchor() result (plus bookkeeping)
    for a multi-station cluster. Returns [] if nothing loaded."""
    loaded = {}
    for _, row in station_rows.iterrows():
        name = row["Tides"]
        try:
            raw_df, valid, meta = load_station_raw(name)
        except Exception as e:
            print(f"    FAILED {name}: {e}", flush=True)
            continue
        if valid.empty:
            print(f"    SKIP {name}: no valid data", flush=True)
            continue
        record = row["Record"] if not pd.isna(row["Record"]) else 0.0
        resolution_s = native_resolution_seconds(valid.index)
        loaded[name] = {"raw": raw_df, "valid": valid, "meta": meta, "record": record, "resolution_s": resolution_s}

    if not loaded:
        return []

    site_name_of = {n: loaded[n]["meta"]["site_name"] or n for n in loaded}
    clusters = cluster_by_name(list(loaded.keys()), site_name_of)

    results = []
    for cluster in clusters:
        if len(cluster) == 1:
            name = cluster[0]
            results.append({"singleton": True, "station": name, "tier": tier_of(name)})
            continue

        result = _build_cluster_result(cluster, loaded)

        # A datum offset this large isn't "same station, different
        # benchmark" -- it's evidence the name-similarity clustering
        # false-matched two genuinely different physical stations. Pull
        # those back out as their own standalone entries instead of
        # silently keeping just the anchor under a MERGE/KEEP_SINGLE
        # label that implies they were legitimate duplicate candidates.
        extreme_names = [
            n for n, a in result["audit"].items()
            if a["role"] == "DATUM_MISMATCH_DROPPED" and a["offset"] is not None
            and abs(a["offset"]) >= EXTREME_MISMATCH_M
        ]
        if extreme_names:
            for n in extreme_names:
                results.append({"singleton": True, "station": n, "tier": tier_of(n)})
            remaining = [n for n in cluster if n not in extreme_names]
            if len(remaining) <= 1:
                if remaining:
                    results.append({"singleton": True, "station": remaining[0], "tier": tier_of(remaining[0])})
                continue
            result = _build_cluster_result(remaining, loaded)

        results.append(result)

    return results


def _build_cluster_result(members, loaded):
    """Priority-sort a name-cluster's members, tag them together via
    build_from_anchor, and derive the cluster-level decision/confidence.
    Split out so merge_group can re-run it on a reduced member list after
    pulling out an extreme-mismatch false positive."""
    # within a provider tier, finer native resolution wins (e.g. 10-min
    # beats hourly); unknown resolution sorts last within its tier.
    # Record length is still the final tie-break.
    priority = sorted(
        members,
        key=lambda n: (tier_of(n), loaded[n]["resolution_s"] or float("inf"), -loaded[n]["record"]),
    )
    result = build_from_anchor(priority, loaded, priority[0])
    result["loaded"] = loaded
    result["priority"] = priority
    result["tiers"] = {n: tier_of(n) for n in priority}
    result["singleton"] = False

    contributors = set(seg[0] for seg in result["segments"])
    result["decision"] = "MERGE" if len(contributors) > 1 else "KEEP_SINGLE"

    confs = []
    for name, a in result["audit"].items():
        if a["role"] != "CONTRIBUTOR":
            continue
        if a["basis"] == "overlap" and a["n_overlap"] and a["n_overlap"] >= MIN_OVERLAP_SAMPLES:
            confs.append("HIGH" if (a["offset"] is not None and abs(a["offset"]) < 0.05
                                     and a["corr"] is not None and a["corr"] >= HIGH_CONF_MIN_CORR)
                         else "LOW")
        else:
            confs.append("NO_OVERLAP")
    if not confs:
        result["confidence"] = "N/A"
    elif all(c == "HIGH" for c in confs):
        result["confidence"] = "HIGH"
    else:
        result["confidence"] = "LOW"

    return result


def extract_runs(raw, runs):
    """Pull rows for a station's assigned day-runs via searchsorted-based
    integer positions instead of many separate .loc[] label slices --
    a station with dozens/hundreds of small gap-filling runs (e.g. it's
    plugging holes in a sparse anchor) would otherwise mean that many
    slow label lookups."""
    idx = raw.index
    parts = []
    for s, e in runs:
        lo = idx.searchsorted(s, side="left")
        hi = idx.searchsorted(e, side="right")
        if hi > lo:
            parts.append(np.arange(lo, hi))
    if not parts:
        return raw.iloc[0:0]
    return raw.iloc[np.concatenate(parts)]


def format_data_lines(full):
    """Vectorized line formatting -- looping over plain numpy arrays
    instead of DataFrame.iterrows() (which wraps every row in a Series)
    is substantially faster for large merged outputs."""
    date_s = full.index.strftime("%Y/%m/%d").to_numpy()
    time_s = full.index.strftime("%H:%M:%S").to_numpy()
    sl = full["sl"].to_numpy()
    qc = full["qc"].to_numpy()
    use = full["use"].to_numpy()
    return [f"{d} {t} {v:9.4f} {int(q)} {int(u)}" for d, t, v, q, u in zip(date_s, time_s, sl, qc, use)]


ROLE_LABELS = {
    "PRIMARY": "PRIMARY/ANCHOR (kept as-is, unmodified, wins wherever it has data)",
    "CONTRIBUTOR": "CONTRIBUTOR (gap-filled only where the anchor/higher-priority stations had none)",
    "UNUSED": "NOT USED (fully redundant -- every day it covers was already covered by a higher-priority station)",
    "DATUM_MISMATCH_DROPPED": "EXCLUDED (datum/reference-level mismatch)",
    "EXCLUDED_LOW_QUALITY_TIER": "EXCLUDED (known-aggregator source; a better-tier station was available in this group)",
    "NO_VALID_DATA": "EXCLUDED (no valid data in source file)",
    "FAILED_TO_LOAD": "EXCLUDED (source file failed to load)",
}

METHOD_SUMMARY = (
    "GESLA4-AUTO-DEDUP method: candidate stations within 2km of each other, judged (by SITE NAME "
    "similarity) to be the same physical site, are TAGGED together -- the top-priority station (by "
    "provider tier, then native time resolution, then effective record length) is kept verbatim as the "
    "anchor; every other station only contributes the exact calendar days the anchor doesn't already "
    "cover, using that station's own raw rows unmodified (no interpolation, resampling, or blending). "
    "A candidate is excluded if its values differ from the nearest already-kept reference by >=0.20m "
    "(likely a different benchmark/datum) or is a lower-tier aggregator (CMEMS/BODC/GLOSS/ESEAS) when a "
    "better-tier alternative exists in the group. See the NOTE field below for this file's specific "
    "per-station outcome."
)


def write_gesla_file(gid, result, out_path):
    loaded = result["loaded"]
    segments = result["segments"]
    anchor_name = result["anchor"]
    meta = loaded[anchor_name]["meta"]
    audit = result["audit"]

    by_station = {}
    for name, seg_start, seg_end in segments:
        by_station.setdefault(name, []).append((seg_start, seg_end))

    rows_parts = []
    for name, runs in by_station.items():
        runs.sort()
        rows_parts.append(extract_runs(loaded[name]["raw"], runs))

    station_notes = []
    for name in result["priority"]:
        a = audit.get(name)
        if a is None:
            continue
        label = ROLE_LABELS.get(a["role"], a["role"])
        detail = ""
        if a["role"] == "CONTRIBUTOR":
            runs = sorted(by_station.get(name, []))
            if len(runs) <= 3:
                rng = "; ".join(f"{s.strftime('%Y-%m-%d')}..{e.strftime('%Y-%m-%d')}" for s, e in runs)
            else:
                rng = f"{len(runs)} separate runs {runs[0][0].strftime('%Y-%m-%d')}..{runs[-1][1].strftime('%Y-%m-%d')}"
            off = f", offset {a['offset']:+.3f}m vs. {a['basis']} reference" if a["offset"] is not None else ", no compatibility check needed (no overlap with anything kept)"
            detail = f" -- filled {rng}{off}"
        elif a["role"] == "DATUM_MISMATCH_DROPPED":
            detail = f" -- offset {a['offset']:+.3f}m vs. {a['basis']} reference"
        station_notes.append(f"{name} [tier {result['tiers'].get(name, tier_of(name))}]: {label}{detail}")

    full = pd.concat(rows_parts).sort_index()
    full = full[~full.index.duplicated(keep="first")]

    valid_all = full.loc[full["use"] == 1]
    n_years = valid_all.index.year.nunique() if not valid_all.empty else 0
    start_dt = full.index.min()
    end_dt = full.index.max()
    creation = datetime.date.today().strftime("%Y/%m/%d")

    lat_str = lon_str = None
    with open(os.path.join(GESLA_DIR, anchor_name), "r", encoding="utf-8", errors="replace") as f:
        for _ in range(HEADER_LINES):
            ln = f.readline()
            if ln.startswith("# LATITUDE"):
                lat_str = ln.split("LATITUDE", 1)[1].strip()
            elif ln.startswith("# LONGITUDE"):
                lon_str = ln.split("LONGITUDE", 1)[1].strip()

    note = (f"AUTO-DEDUP RESULT for candidate group {gid}: {result['decision']} "
            f"(confidence: {result['confidence']}) from {len(result['priority'])} candidate station(s). "
            "Per-station outcome -- " + " | ".join(station_notes))

    header = [
        "# FORMAT VERSION 5.0 Web: https://gesla.org Email: gesla.help@gmail.com\n",
        f"# SITE NAME {meta['site_name']}_AUTO\n",
        f"# SITE CODE AUTO-GROUP-{gid}\n",
        f"# COUNTRY {meta['country']}\n",
        f"# CONTRIBUTOR GESLA4-AUTO-DEDUP pipeline, tagged from {len(result['priority'])} candidate station(s); "
        f"primary/anchor source: {meta['contributor']} ({anchor_name})\n",
        "# CONTRIBUTOR WEBSITE \n",
        "# CONTRIBUTOR CONTACT \n",
        f"# ORGINATOR {METHOD_SUMMARY}\n",
        "# ORIGINATOR WEBSITE \n",
        "# ORIGINATOR CONTACT \n",
        f"# LATITUDE      {lat_str}\n",
        f"# LONGITUDE   {lon_str}\n",
        "# COORDINATE SYSTEM Unspecified\n",
        f"# START DATE/TIME {start_dt.strftime('%Y/%m/%d %H:%M:%S')}\n",
        f"# END DATE/TIME {end_dt.strftime('%Y/%m/%d %H:%M:%S')}\n",
        f"# NUMBER OF YEARS {n_years}\n",
        "# TIME ZONE HOURS 0\n",
        "# DATUM INFORMATION Not adjusted -- each contributing segment below is copied verbatim from its own source; see NOTE for per-station detail\n",
        "# INSTRUMENT Unspecified\n",
        "# PRECISION Unspecified\n",
        "# NULL VALUE -99.9999\n",
        "# GAUGE TYPE Coastal\n",
        "# OVERALL RECORD QUALITY Auto-tagged from candidate-duplicate group, unreviewed by domain expert\n",
        "# \n",
        f"# CREATION DATE UTC {creation}\n",
        f"# NOTE {note}\n",
        "# COLUMN 1 Date yyyy/mm/dd\n",
        "# COLUMN 2 Time hh:mm:ss\n",
        "# COLUMN 3 Observed sea level (m)\n",
        "# COLUMN 4 Observed sea level QC flag\n",
        "# COLUMN 5 Use-in-analysis flag (1 = use, 0 = do not use)\n",
        "# \n",
        "# Quality-control (QC) flags for column 4\n",
        "# \n",
        "# 0 - no quality control\n",
        "# 1 - correct value \n",
        "# 2 - interpolated value\n",
        "# 3 - doubtful value\n",
        "# 4 - isolated spike or wrong value\n",
        "# 5 - missing value\n",
        "# \n",
    ]
    assert len(header) == HEADER_LINES, f"header has {len(header)} lines, expected {HEADER_LINES}"

    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(header)
        lines = format_data_lines(full)
        f.write("\n".join(lines) + "\n")

    return full


def safe_to_csv(df, path, retries=3, wait_s=5):
    for attempt in range(retries):
        try:
            df.to_csv(path, index=False)
            return path
        except PermissionError:
            print(f"    (CSV locked, attempt {attempt + 1}/{retries}, retrying in {wait_s}s)", flush=True)
            time.sleep(wait_s)
    fallback = path.replace(".csv", f"_{int(time.time())}.csv")
    try:
        df.to_csv(fallback, index=False)
        print(f"    CSV still locked -- saved checkpoint to {fallback} instead", flush=True)
        return fallback
    except Exception as e:
        print(f"    CSV save failed entirely, checkpoint lost this round: {e}", flush=True)
        return None


def cluster_to_cache(out_name, result):
    return {
        "out_name": out_name,
        "primary_name": result["anchor"],
        "decision": result["decision"],
        "confidence": result["confidence"],
        "priority": result["priority"],
        "tiers": result["tiers"],
        "resolutions": {n: result["loaded"][n]["resolution_s"] for n in result["priority"]},
        "audit": result["audit"],
        "segments": [[s[0], s[1].isoformat(), s[2].isoformat()] for s in result["segments"]],
    }


def result_to_cache(gid, cluster_caches):
    """cluster_caches: list of either cluster_to_cache(...) dicts or
    {"singleton": True, "station": name, "tier": n}."""
    return {"group": gid, "clusters": cluster_caches}


def apply_cached_result(dup_full, gid, cached):
    group_row_idx = dup_full.index[dup_full["Group"] == gid]
    station_to_row = {dup_full.loc[ridx, "Tides"]: ridx for ridx in group_row_idx}

    for cluster in cached["clusters"]:
        if cluster.get("singleton"):
            ridx = station_to_row.get(cluster["station"])
            if ridx is None:
                continue
            dup_full.loc[ridx, "AUTO_Role"] = "LEAVE_AS_IS_DIFFERENT_STATION"
            dup_full.loc[ridx, "AUTO_Tier"] = cluster["tier"]
            dup_full.loc[ridx, "AUTO_Decision"] = "LEAVE_AS_IS"
            dup_full.loc[ridx, "AUTO_Confidence"] = "N/A"
            continue

        for name, a in cluster["audit"].items():
            ridx = station_to_row.get(name)
            if ridx is None:
                continue
            role = a["role"]
            tier = cluster["tiers"].get(name, tier_of(name))
            offset = "" if a["offset"] is None else round(a["offset"], 4)
            corr = "" if a["corr"] is None else round(a["corr"], 4)
            own_segs = [s for s in cluster["segments"] if s[0] == name]
            if len(own_segs) <= 3:
                seg_ranges = "; ".join(f"{s[1][:10]}..{s[2][:10]}" for s in own_segs)
            elif own_segs:
                seg_ranges = f"{len(own_segs)} runs spanning {own_segs[0][1][:10]}..{own_segs[-1][2][:10]}"
            else:
                seg_ranges = ""
            res_s = cluster.get("resolutions", {}).get(name)
            dup_full.loc[ridx, "AUTO_Role"] = role
            dup_full.loc[ridx, "AUTO_Tier"] = tier
            dup_full.loc[ridx, "AUTO_ResolutionSec"] = "" if res_s is None else int(res_s)
            dup_full.loc[ridx, "AUTO_DatumOffset_m"] = offset
            dup_full.loc[ridx, "AUTO_OverlapCorr"] = corr
            dup_full.loc[ridx, "AUTO_SegmentRange"] = seg_ranges

        anchor_ridx = station_to_row.get(cluster["primary_name"])
        if anchor_ridx is not None:
            dup_full.loc[anchor_ridx, "AUTO_Decision"] = cluster["decision"]
            dup_full.loc[anchor_ridx, "AUTO_Confidence"] = cluster["confidence"]
            dup_full.loc[anchor_ridx, "AUTO_OutputFile"] = cluster["out_name"]

    # any station present in the group but absent from every cluster's audit
    # (shouldn't normally happen, but keep the CSV informative if it does)
    for name, ridx in station_to_row.items():
        if dup_full.loc[ridx, "AUTO_Role"] == "":
            dup_full.loc[ridx, "AUTO_Role"] = "FAILED_TO_LOAD"
            dup_full.loc[ridx, "AUTO_Tier"] = tier_of(name)


def main():
    args = sys.argv[1:]
    force = "--force" in args
    args = [a for a in args if a != "--force"]
    n_groups = int(args[0]) if args else None

    dup = pd.read_csv(DUPLICATES_CSV)
    dup_full = dup.copy()
    dup = dup.dropna(subset=["Group"]).copy()
    dup["Group"] = dup["Group"].astype(int)
    group_ids = list(dict.fromkeys(dup["Group"].tolist()))
    if n_groups is not None:
        group_ids = group_ids[:n_groups]

    record_lengths = pd.read_csv(os.path.join(FILES_DIR, "Record_lengths_GESLA4.csv")).set_index("Name")

    os.makedirs(STATIONS_DIR, exist_ok=True)
    os.makedirs(RESULTS_CACHE_DIR, exist_ok=True)

    for col in ["AUTO_Decision", "AUTO_Confidence", "AUTO_OutputFile", "AUTO_Role",
                "AUTO_Tier", "AUTO_ResolutionSec", "AUTO_DatumOffset_m", "AUTO_OverlapCorr", "AUTO_SegmentRange"]:
        dup_full[col] = pd.Series([""] * len(dup_full), index=dup_full.index, dtype=object)

    total = len(group_ids)
    print(f"{total} groups to process (force={force})", flush=True)

    t0 = time.time()
    n_ok = n_failed = n_resumed = n_singleton = 0

    for i, gid in enumerate(group_ids, 1):
        cache_path = os.path.join(RESULTS_CACHE_DIR, f"{gid}.json")

        if not force and os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            files_ok = all(
                os.path.exists(os.path.join(STATIONS_DIR, c["out_name"]))
                for c in cached["clusters"] if not c.get("singleton")
            )
            if files_ok:
                apply_cached_result(dup_full, gid, cached)
                n_ok += 1
                n_resumed += 1
                continue

        rows = dup[dup["Group"] == gid]
        cluster_results = merge_group(rows, record_lengths)
        if not cluster_results:
            n_failed += 1
            print(f"  Group {gid}: ALL STATIONS FAILED, skipped", flush=True)
            continue

        cluster_caches = []
        for result in cluster_results:
            if result["singleton"]:
                cluster_caches.append(result)
                n_singleton += 1
                continue
            out_name = f"{result['anchor']}_AUTO"
            out_path = os.path.join(STATIONS_DIR, out_name)
            write_gesla_file(gid, result, out_path)
            cluster_caches.append(cluster_to_cache(out_name, result))
        n_ok += 1

        cached = result_to_cache(gid, cluster_caches)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cached, f)
        apply_cached_result(dup_full, gid, cached)

        if i % 10 == 0 or i == total:
            elapsed = time.time() - t0
            rate = i / elapsed if elapsed > 0 else 0
            eta = (total - i) / rate if rate > 0 else float("nan")
            print(f"{i}/{total}  ok={n_ok} (resumed={n_resumed}) failed={n_failed} "
                  f"singleton_leave_as_is={n_singleton}  ({rate:.2f} groups/s, ETA {eta/60:.1f} min)", flush=True)
            safe_to_csv(dup_full, OUT_CSV)

    saved_path = safe_to_csv(dup_full, OUT_CSV)
    print(f"\nWrote {n_ok} groups ({n_resumed} resumed from cache) -> {STATIONS_DIR}")
    print(f"{n_singleton} stations left as-is (different site name from their 2km neighbors)")
    print(f"Wrote annotated duplicates table -> {saved_path}")
    print(f"failed groups (no usable station): {n_failed}")


if __name__ == "__main__":
    main()
