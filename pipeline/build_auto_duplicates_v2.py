"""
Automated deduplication of GESLA-4.1 candidate groups, version 2.

Version 1 (pipeline_v1/build_auto_duplicates.py, output in duplicates_auto/)
is left untouched. Version 2 reuses its file reading, overlap statistics,
day-based tagging and file formatting, and changes the decision rules after
the first round of manual review (review_app/, data/review_v2.csv).

RULE CHANGES FROM VERSION 1
---------------------------
1. Quality screening first. Only stations whose header says "No obvious
   issues" take part (review_app/data/screening_v2.csv). In version 1 a
   screened-out station could become the base record (group 26).

2. Same site or different site, from the SITE NAME (version 1 used a
   character similarity that counted "Albany" inside
   "Hudson_River_At_Albany_Ny" as a match):
   - names are split into words (also at camelCase and digits); ignored are
     tide-gauge and sensor labels (TG, Radar, Flotador, Nivel...), CMEMS
     gauge numbers (Almeria2TG), sampling labels (60minute), harbour and
     island words, spelled-out US states, link words (at, near, of...) and
     words of three letters or fewer (CA, PR, NY, Gro, API...);
   - both names must mention the same water body words (river, creek,
     inlet, bay...; "Mystic_R_At" counts as river) or none;
   - same words (small spelling differences allowed, numbers exact) -> same
     site; one name adds words to the other ("Ajaccio_Aspretto" /
     "AjaccioTG") -> same site, EXCEPT when both come from the same provider
     with different station codes and record at the same time
     (Prosperpolder, Washington Navy Yard): then they are different gauges;
   - matching pairs are chained into clusters (Apra Harbor - Apra Harbor
     Guam - Guam);
   - NOAA and USGS gauges are never the same station, even 70 m apart
     (reviewed: Bangor, Barnegat Inlet, Mantoloking, Waretown); nor are NOAA
     and SFWMD gauges (Boynton Beach, Biscayne Bay / Cutler);
   - names that differ by a number are different gauges when both record at
     the same time (Breach 1 / Breach 2 at Cape Coral); in sequence they may
     be a renamed gauge (Barnegat Chanl1 / Chanl2, merged by the reviewer).

3. Ranking: UHSLC research quality > UHSLC fast delivery > original
   providers > aggregators (BODC, GLOSS, ESEAS) > CMEMS; then finer sampling;
   then longer effective record. When records overlap and their levels
   differ by 0.20 m or more, the higher-ranked one stays; a longer record
   replaces the base record only if it has the SAME rank (version 1 let any
   longer record replace it, so NOAA copies replaced UHSLC records).

4. Records that never overlap are compared through their record means, with
   a tolerance that shrinks as the gap grows (sea-level change and datum
   drift accumulate over the gap):
     - up to 1 year apart: means within 0.20 m (Arrecife 205A-205B, Alafia);
     - 1 to 8 years apart: means within 0.05 m (Seaside Heights, Base Prat
       merged; Arrecife 205D and Arica not);
     - more than 8 years apart: never joined; the LONGER record is kept
       whatever its rank (Ascension 9.8, Angra 14, Alexandria 33, Antalya 72
       years).
   UHSLC exception (reviewer, Arica): when research quality and fast delivery
   cannot be joined, research quality is kept unless the fast-delivery record
   is more than 5 years longer.

5. A record from another provider that is identical to the base record where
   they overlap (median difference < 1 mm, correlation >= 0.999) is dropped
   if the years it would fill are covered by other records of the base
   record's own provider that were not used (Acapulco: the UNAM copy of
   UHSLC 316A would have filled the 316B and fast-delivery years).

6. Two sensors of the same provider and site code with different sensor
   names (UNAM Radar / Flotador) recording at the same time are not mixed:
   the lower-ranked one is dropped.

OUTPUT (deduplicated_auto_v2/)
------------------------------
  stations/<base station>_AUTO      merged files written by version 2
  results_cache/<group>.json         per-group result (same layout as version 1)
  Duplicates_GESLA4_2km_AUTO_v2.csv  version 1's annotated table, filled from
                                     version 2 for processed groups (AUTO_Version)
  decisions_v2.csv                   one row per reviewed station: final action,
                                     output file, and whether it comes from
                                     version 2 or is carried over from version 1
  comparison_v2.csv                  rules versus version 1 versus the reviewer

Every group in the processed range is recomputed with the version 2 rules.
For groups the reviewer has seen (review_app/data/review_v2.csv), the outcome
the reviewer saw (AutoAction) is the baseline for every station and the
reviewer's decisions (Action) override it. Then:
  - approved while seeing version 1: version 1's file, unchanged, unless it
    used a station the quality screening excluded (then rebuilt without it as
    an individual fix);
  - approved while seeing version 2: the version 2 rules' output, if the rules
    still produce that outcome, otherwise an individual fix reproducing it;
  - corrected by the reviewer: always an INDIVIDUAL FIX that builds exactly the
    reviewed outcome (stations marked Merge tagged together, Keep kept, Drop
    left out and documented);
  - never reviewed: the version 2 rules' output, marked "pending review" and
    left out of the final dataset (build_gesla_dedup.py).

Usage (Anaconda Python, from this folder):
  python build_auto_duplicates_v2.py          # first 50 reviewed groups
  python build_auto_duplicates_v2.py 120      # first 120 reviewed groups
"""

import datetime
import difflib
import json
import os
import re
import shutil
import sys
import time

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(REPO, "..")))  # data folder
sys.path.insert(0, os.path.join(REPO, "pipeline_v1"))
import build_auto_duplicates as v1  # noqa: E402  (reused helpers; version 1 is not modified)

GESLA_DIR = os.path.join(GESLA_ROOT, "GESLA4.1")
REVIEW_DIR = os.path.join(REPO, "review_app", "data")
SCREENING_CSV = os.path.join(REVIEW_DIR, "screening_v2.csv")
REVIEW_CSV = os.path.join(REVIEW_DIR, "review_v2.csv")
V1_ROOT = os.path.join(GESLA_ROOT, "duplicates_auto")
V1_RESULTS = os.path.join(V1_ROOT, "results_cache")
OUT_ROOT = os.path.join(GESLA_ROOT, "deduplicated_auto_v2")
OUT_STATIONS = os.path.join(OUT_ROOT, "stations")
OUT_RESULTS = os.path.join(OUT_ROOT, "results_cache")
DECISIONS_CSV = os.path.join(OUT_ROOT, "decisions_v2.csv")
COMPARISON_CSV = os.path.join(OUT_ROOT, "comparison_v2.csv")
AUTO_CSV = os.path.join(OUT_ROOT, "Duplicates_GESLA4_2km_AUTO_v2.csv")  # same layout as version 1's table
DUPLICATES_CSV = os.path.join(GESLA_ROOT, "old", "filtering", "Files", "Duplicates_GESLA4_2km.csv")

DATUM_MISMATCH_M = v1.DATUM_MISMATCH_M                # 0.20 m, unchanged
# rule 4: records that never overlap
NEAR_GAP = pd.Timedelta(days=366)                     # up to 1 year apart: record means may differ by < 0.20 m
NEAR_GAP_MEAN_LIMIT_M = DATUM_MISMATCH_M
ADJACENT_MAX_GAP = pd.Timedelta(days=round(8 * 365.25))  # 1-8 years apart: record means must differ by < 0.05 m
FAR_GAP_MEAN_LIMIT_M = 0.05
                                                      # more than 8 years apart: never joined, longer record kept
FD_OVER_RQ_YEARS = 5.0                                # UHSLC: fast delivery replaces research quality only if
                                                      # its record is more than 5 years longer (reviewer, Arica)
SEPARATE_AGENCIES = {                                 # rule 2: gauges of these agencies are never the same station
    frozenset({"noaa", "usgs"}),                      # Bangor, Barnegat, Mantoloking, Waretown
    frozenset({"noaa", "sfwmd"}),                     # Boynton Beach, Biscayne Bay / Cutler
}
COPY_MAX_OFFSET_M = 0.001                             # rule 5
COPY_MIN_CORR = 0.999                                 # rule 5
TOKEN_SIMILARITY = 0.8                                # rule 2: spelling tolerance per word
MAX_RESTARTS = 10

# ------------------------------------------------------------------ rule 3
def rank_class(name):
    tag = v1.source_tag(name)
    if tag == "uhslc_rq":
        return 1
    if tag == "uhslc_fd":
        return 2
    if tag == "cmems":
        return 5
    if tag in {"bodc", "gloss", "eseas"}:
        return 4
    return 3


def is_aggregator(name):
    return rank_class(name) >= 4


# ------------------------------------------------------------------ rule 2
WATER_WORDS = {
    "river", "creek", "bayou", "inlet", "channel", "canal", "slough", "diversion", "lake", "estuary",
    "rio", "bay", "sound", "lagoon", "laguna", "ria", "kill", "cove", "fjord", "strait",
}
QUALIFIERS = {
    # tide-gauge and sensor labels
    "tg", "tide", "tidal", "gauge", "gage", "station", "radar", "flotador", "nivel", "burbujeador",
    "presion", "sensor", "float", "pressure", "acoustic", "hist", "historic", "historical",
    # harbour and island words
    "harbour", "harbor", "port", "outer", "inner", "pier", "dock", "wharf",
    "island", "islands", "isla", "isle", "ile", "ilha",
    # spelled-out US states and territories (abbreviations are dropped as short words)
    "alabama", "alaska", "california", "carolina", "connecticut", "delaware", "florida", "georgia", "hawaii",
    "louisiana", "maine", "maryland", "massachusetts", "mississippi", "jersey", "york", "oregon", "texas",
    "virginia", "rhode", "hampshire", "puerto", "rico",
    # link words
    "at", "near", "nr", "of", "the", "de", "del", "la", "el", "le", "and", "di", "da", "do",
}
_SAMPLING = re.compile(r"^\d+(min|minute|minutes|sec|s|h|hour)$")


def words(site_name):
    s = re.sub(r"(?i)\d{1,2}(?=TG)", "", site_name or "")  # CMEMS gauge numbers: Almeria2TG -> AlmeriaTG
    s = re.sub(r"(?i)_?\d+\s*(minutes?|min|sec|hours?)\b", "", s)  # sampling labels: AjaccioTG_60minute
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    s = re.sub(r"([A-Za-z])(\d)", r"\1 \2", s)
    s = re.sub(r"(\d)([A-Za-z])", r"\1 \2", s)
    return [w for w in re.split(r"[^a-z0-9]+", s.lower()) if w]


def name_parts(site_name):
    """(water-body words, core words) of a SITE NAME."""
    ws = words(site_name)
    # "Mystic_R_At_..." : a lone R before at/near is an abbreviated river
    ws = ["river" if w == "r" and i + 1 < len(ws) and ws[i + 1] in {"at", "nr", "near"} else w
          for i, w in enumerate(ws)]
    water = {w for w in ws if w in WATER_WORDS}
    core = [w for w in ws if w not in WATER_WORDS and w not in QUALIFIERS and not _SAMPLING.match(w)
            and not (w.isalpha() and len(w) <= 3)]
    return water, core


def _word_match(a, b):
    if any(ch.isdigit() for ch in a + b):
        return a == b
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= TOKEN_SIMILARITY


def name_relation(site_a, site_b):
    """'same' (same words), 'extra' (one name adds words to the other) or 'different'."""
    water_a, core_a = name_parts(site_a)
    water_b, core_b = name_parts(site_b)
    if water_a != water_b:
        return "different"
    if not core_a or not core_b:
        # only qualifiers left: fall back to the whole names
        ratio = difflib.SequenceMatcher(None, " ".join(words(site_a)), " ".join(words(site_b))).ratio()
        return "same" if ratio >= 0.8 else "different"
    unmatched_a = [w for w in core_a if not any(_word_match(w, x) for x in core_b)]
    unmatched_b = [w for w in core_b if not any(_word_match(w, x) for x in core_a)]
    if not unmatched_a and not unmatched_b:
        return "same"
    if not unmatched_a or not unmatched_b:
        return "extra"
    joined_a, joined_b = "".join(core_a), "".join(core_b)
    # words written together in one name and apart in the other ("Aalesundtg" / "Aalesund TG")
    if difflib.SequenceMatcher(None, joined_a, joined_b).ratio() >= 0.9:
        return "same"
    shorter, longer = sorted((joined_a, joined_b), key=len)
    if len(shorter) >= 5 and shorter in longer:  # "AlteWeser" inside "Leuchtturmalteweser"
        return "extra"
    return "different"


def same_site(site_a, site_b):
    return name_relation(site_a, site_b) != "different"


def provider(name):
    """Provider family: uhslc_rq and uhslc_fd are both UHSLC, rws_hist is RWS."""
    return v1.source_tag(name).split("_")[0]


def simultaneous(a, b, loaded, min_days=30):
    return len(v1.valid_days(loaded[a]["valid"].index) & v1.valid_days(loaded[b]["valid"].index)) > min_days


def same_station(a, b, site_of, loaded):
    """Rule 2 for one pair of stations."""
    if frozenset({provider(a), provider(b)}) in SEPARATE_AGENCIES:
        return False  # e.g. NOAA and USGS run separate gauges (Bangor, Barnegat, Mantoloking, Waretown)
    numbers_a = {w for w in name_parts(site_of[a])[1] if any(ch.isdigit() for ch in w)}
    numbers_b = {w for w in name_parts(site_of[b])[1] if any(ch.isdigit() for ch in w)}
    if numbers_a and numbers_b and numbers_a != numbers_b and simultaneous(a, b, loaded):
        return False  # numbered gauges recording at the same time (Breach 1 / Breach 2 at Cape Coral)
    relation = name_relation(site_of[a], site_of[b])
    if relation == "different":
        return False
    if relation == "extra" and v1.source_tag(a) == v1.source_tag(b) and site_code(a) != site_code(b) \
            and simultaneous(a, b, loaded):
        return False  # same provider, another code, recording at the same time, extra place name: another gauge
    return True


def cluster_by_site(names, site_of, loaded):
    """Stations linked by same_station, chains included."""
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if same_station(a, b, site_of, loaded):
                parent[find(a)] = find(b)
    groups = {}
    for n in names:
        groups.setdefault(find(n), []).append(n)
    return list(groups.values())


# ------------------------------------------------------------- rules 4-6
SENSOR_WORDS = {"radar", "flotador", "nivel", "burbujeador", "presion", "float", "pressure", "acoustic", "sensor"}


def sensor_words(site_name):
    return {w for w in words(site_name) if w in SENSOR_WORDS}


def site_code(name):
    parts = name.rsplit("-", 3)
    return parts[1].lower() if len(parts) == 4 else ""


def gap_to_kept(kept_bounds, start, end):
    best = None
    for s, e in kept_bounds.values():
        gap = start - e if e < start else (s - end if s > end else pd.Timedelta(0))
        best = gap if best is None or gap < best else best
    return best


def longer_replaces(anchor, cand, loaded, same_rank_only):
    """Whether `cand` should replace the base record when the two cannot be combined.

    UHSLC research quality versus fast delivery: fast delivery wins only if its
    record is more than FD_OVER_RQ_YEARS longer, and research quality never
    gives way to a fast-delivery record otherwise. Other pairs: the longer
    record wins (only within the same rank when same_rank_only).
    """
    rec_a, rec_c = loaded[anchor]["record"], loaded[cand]["record"]
    tags = {v1.source_tag(anchor), v1.source_tag(cand)}
    if tags == {"uhslc_rq", "uhslc_fd"}:
        if v1.source_tag(cand) == "uhslc_fd":
            return rec_c - rec_a > FD_OVER_RQ_YEARS
        return rec_c > rec_a or rec_a - rec_c <= FD_OVER_RQ_YEARS
    if same_rank_only and rank_class(cand) != rank_class(anchor):
        return False
    return rec_c > rec_a


def build_cluster(stations, loaded, anchor, restarts=0):
    """Tag a name-cluster together around `anchor` (stations: rank-sorted)."""
    a_valid = loaded[anchor]["valid"]
    a_start, a_end = a_valid.index.min(), a_valid.index.max()
    a_days = v1.valid_days(a_valid.index)
    a_rank = rank_class(anchor)
    segments = [(anchor, a_start, a_end)]
    kept_bounds = {anchor: (a_start, a_end)}
    covered = set(a_days)
    audit = {anchor: {"role": "PRIMARY", "offset": None, "corr": None, "n_overlap": None, "basis": None}}

    def drop(name, role, stats=None):
        audit[name] = {"role": role, "offset": stats["offset"] if stats else None,
                       "corr": stats["corr"] if stats else None, "n_overlap": stats["n"] if stats else None,
                       "basis": stats["basis"] if stats else None}

    for name in stations:
        if name == anchor:
            continue
        cand = loaded[name]["valid"]
        if is_aggregator(name) and a_rank <= 3:
            drop(name, "EXCLUDED_LOW_QUALITY_TIER")
            continue
        c_days = v1.valid_days(cand.index)
        overlap_days = c_days & a_days
        stats = None
        if overlap_days:
            stats = v1.overlap_stats(a_valid, cand, (min(overlap_days), max(overlap_days) + pd.Timedelta(days=1)))
        same_sensor_site = (v1.source_tag(name) == v1.source_tag(anchor) and site_code(name) == site_code(anchor)
                            and len(overlap_days) > 30
                            and sensor_words(loaded[name]["meta"]["site_name"]) != sensor_words(loaded[anchor]["meta"]["site_name"]))
        if same_sensor_site:                                                     # rule 6
            drop(name, "SAME_SITE_OTHER_SENSOR", stats)
            continue
        uncovered = c_days - covered
        if not uncovered:
            drop(name, "UNUSED", stats)
            continue
        if (stats is not None and provider(name) != provider(anchor)                # rule 5
                and abs(stats["offset"]) < COPY_MAX_OFFSET_M and (stats["corr"] or 0) >= COPY_MIN_CORR):
            # a copy of the base record: only suspicious where the base record's own provider has other
            # records for the years the copy would fill, and they were not used
            first, last = min(uncovered), max(uncovered)
            unused_own = [n for n in stations if n != anchor and provider(n) == provider(anchor)
                          and audit.get(n, {}).get("role") not in (None, "CONTRIBUTOR", "PRIMARY")
                          and loaded[n]["valid"].index.min() <= last and loaded[n]["valid"].index.max() >= first]
            if unused_own:
                drop(name, "REDISTRIBUTED_COPY", stats)
                continue
        limit = DATUM_MISMATCH_M
        if stats is None:                                                        # rule 4
            gap = gap_to_kept(kept_bounds, cand.index.min(), cand.index.max())
            if gap is not None and gap > ADJACENT_MAX_GAP:
                # far apart and never overlapping: the longer record is kept (UHSLC: see longer_replaces)
                if longer_replaces(anchor, name, loaded, same_rank_only=False) and restarts < MAX_RESTARTS:
                    return build_cluster(stations, loaded, name, restarts + 1)
                drop(name, "NOT_ADJACENT_NO_OVERLAP", {"offset": None, "corr": None, "n": 0,
                                                      "basis": f"gap {gap.days / 365.25:.1f} years"})
                continue
            ref = v1.nearest_kept_reference(kept_bounds, cand.index.min(), cand.index.max())
            stats = v1.mean_fallback_stats(loaded[ref]["valid"], cand)
            if gap is not None and gap > NEAR_GAP:
                limit = FAR_GAP_MEAN_LIMIT_M
            if stats is not None:
                stats["basis"] = f"mean, gap {max(gap, pd.Timedelta(0)).days / 365.25:.1f} years, limit {limit:.2f} m"
        if stats is not None and abs(stats["offset"]) >= limit:                 # rule 3
            if (abs(stats["offset"]) < v1.EXTREME_MISMATCH_M and restarts < MAX_RESTARTS
                    and longer_replaces(anchor, name, loaded, same_rank_only=True)):
                return build_cluster(stations, loaded, name, restarts + 1)
            drop(name, "DATUM_MISMATCH_DROPPED", stats)
            continue
        for run_start, run_end in v1.days_to_runs(uncovered):
            segments.append((name, run_start, run_end + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)))
        covered |= uncovered
        kept_bounds[name] = (cand.index.min(), cand.index.max())
        audit[name] = {"role": "CONTRIBUTOR", "offset": stats["offset"] if stats else None,
                       "corr": stats["corr"] if stats else None, "n_overlap": stats["n"] if stats else 0,
                       "basis": stats["basis"] if stats else None}

    segments.sort(key=lambda s: s[1])
    contributors = {s[0] for s in segments}
    confs = []
    for a in audit.values():
        if a["role"] != "CONTRIBUTOR":
            continue
        if a["basis"] == "overlap" and (a["n_overlap"] or 0) >= v1.MIN_OVERLAP_SAMPLES:
            confs.append("HIGH" if abs(a["offset"]) < 0.05 and (a["corr"] or 0) >= v1.HIGH_CONF_MIN_CORR else "LOW")
        else:
            confs.append("NO_OVERLAP")
    return {
        "anchor": anchor, "segments": segments, "audit": audit, "priority": stations,
        "tiers": {n: rank_class(n) for n in stations}, "loaded": loaded, "singleton": False,
        "decision": "MERGE" if len(contributors) > 1 else "KEEP_SINGLE",
        "confidence": "N/A" if not confs else ("HIGH" if all(x == "HIGH" for x in confs) else "LOW"),
    }


def rank_order(names, loaded):
    return sorted(names, key=lambda n: (rank_class(n), loaded[n]["resolution_s"] or float("inf"),
                                        -loaded[n]["record"]))


def build_forced(merge, loaded, dropped=()):
    """INDIVIDUAL FIX: merge exactly the stations the reviewer marked Merge
    (or keep the single station the reviewer kept), listing the stations the
    reviewer dropped so the header note documents them.

    Same tagging as build_cluster (top-ranked station kept verbatim, the others
    only fill days it does not cover), but without the automatic level checks:
    the reviewer has already judged these stations to belong together. Level
    differences are still measured and written into the header note.
    """
    anchor = merge[0]
    a_valid = loaded[anchor]["valid"]
    a_days = v1.valid_days(a_valid.index)
    segments = [(anchor, a_valid.index.min(), a_valid.index.max())]
    kept_bounds = {anchor: (a_valid.index.min(), a_valid.index.max())}
    covered = set(a_days)
    audit = {anchor: {"role": "PRIMARY", "offset": None, "corr": None, "n_overlap": None, "basis": None}}
    for name in merge[1:]:
        cand = loaded[name]["valid"]
        c_days = v1.valid_days(cand.index)
        overlap_days = c_days & a_days
        stats = (v1.overlap_stats(a_valid, cand, (min(overlap_days), max(overlap_days) + pd.Timedelta(days=1)))
                 if overlap_days else None)
        if stats is None:
            ref = v1.nearest_kept_reference(kept_bounds, cand.index.min(), cand.index.max())
            stats = v1.mean_fallback_stats(loaded[ref]["valid"], cand)
        uncovered = c_days - covered
        entry = {"offset": stats["offset"] if stats else None, "corr": stats["corr"] if stats else None,
                 "n_overlap": stats["n"] if stats else None, "basis": stats["basis"] if stats else None}
        if not uncovered:
            audit[name] = {"role": "REVIEWER_MERGE_NOT_NEEDED", **entry}
            continue
        for run_start, run_end in v1.days_to_runs(uncovered):
            segments.append((name, run_start, run_end + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)))
        covered |= uncovered
        kept_bounds[name] = (cand.index.min(), cand.index.max())
        audit[name] = {"role": "CONTRIBUTOR", **entry}
    for name in dropped:  # documented, never used
        cand = loaded[name]["valid"]
        overlap_days = v1.valid_days(cand.index) & a_days
        stats = (v1.overlap_stats(a_valid, cand, (min(overlap_days), max(overlap_days) + pd.Timedelta(days=1)))
                 if overlap_days else v1.mean_fallback_stats(a_valid, cand))
        audit[name] = {"role": "REVIEWER_DROPPED", "offset": stats["offset"] if stats else None,
                       "corr": stats["corr"] if stats else None, "n_overlap": stats["n"] if stats else None,
                       "basis": stats["basis"] if stats else None}
    segments.sort(key=lambda s: s[1])
    priority = list(merge) + list(dropped)
    return {"anchor": anchor, "segments": segments, "audit": audit, "priority": priority,
            "tiers": {n: rank_class(n) for n in priority}, "loaded": loaded, "singleton": False,
            "decision": "MERGE" if len(merge) > 1 else "KEEP_SINGLE", "confidence": "REVIEWER",
            "individual_fix": True}


def build_from_actions(actions, loaded):
    """Clusters that implement a per-station decision (MERGE / KEEP / DROP / SPECIAL)."""
    merge = rank_order([n for n, a in actions.items() if a == "MERGE" and n in loaded], loaded)
    if len(merge) < 2:  # a lone Merge has no partner: it is kept as is
        actions = {n: ("KEEP" if a == "MERGE" else a) for n, a in actions.items()}
        merge = []
    keeps = [n for n, a in actions.items() if a == "KEEP" and n in loaded]
    drops = [n for n, a in actions.items() if a == "DROP" and n in loaded]
    results, used = [], set()
    if merge:
        # merged record; the dropped stations are documented in its header note
        results.append(build_forced(merge, loaded, dropped=drops))
        used = set(merge) | set(drops)
    elif drops and len(keeps) == 1:
        # one station kept, the others dropped: written as <kept>_AUTO, like the rules' "keep single"
        results.append(build_forced(keeps, loaded, dropped=drops))
        used = set(keeps) | set(drops)
    for name, action in actions.items():
        if name in used:
            continue
        results.append({"singleton": True, "station": name, "tier": rank_class(name), "action": action,
                        "reason": "reviewer decision (individual fix)"})
    return results


def run_group(names, records):
    """Version 2 rules for one group: (clusters, loaded station data)."""
    loaded = {}
    for name in names:
        try:
            raw, valid, meta = v1.load_station_raw(name)
        except Exception as exc:  # noqa: BLE001
            print(f"    could not read {name}: {exc}", flush=True)
            continue
        if valid.empty:
            continue
        loaded[name] = {"raw": raw, "valid": valid, "meta": meta, "record": records.get(name, 0.0) or 0.0,
                        "resolution_s": v1.native_resolution_seconds(valid.index)}
    ranked = rank_order(list(loaded), loaded)
    site_of = {n: loaded[n]["meta"]["site_name"] or n for n in ranked}
    results = []
    for cluster in cluster_by_site(ranked, site_of, loaded):
        if len(cluster) == 1:
            results.append({"singleton": True, "station": cluster[0], "tier": rank_class(cluster[0])})
        else:
            results.append(build_cluster(cluster, loaded, cluster[0]))
    return results, loaded


# --------------------------------------------------------------- actions
def actions_from_clusters(clusters):
    """Per-station action, the same mapping the review app uses."""
    out = {}
    for cl in clusters:
        if cl.get("singleton"):
            out[cl["station"]] = cl.get("action", "KEEP")  # individual fixes can also keep or drop a station
            continue
        merge = cl["decision"] == "MERGE"
        for name in cl["priority"]:
            role = cl["audit"].get(name, {}).get("role")
            if role == "PRIMARY":
                out[name] = "MERGE" if merge else "KEEP"
            elif role in ("CONTRIBUTOR", "REVIEWER_MERGE_NOT_NEEDED"):
                out[name] = "MERGE"
            else:
                out[name] = "DROP"
    return out


# --------------------------------------------------------------- writing
ROLE_TEXT = {
    "PRIMARY": "base record, kept unchanged",
    "CONTRIBUTOR": "gap filler, its own observations used only where higher-ranked stations had none",
    "UNUSED": "not used, every day already covered by a higher-ranked station",
    "DATUM_MISMATCH_DROPPED": "dropped, level differs beyond the allowed limit (0.20 m; 0.05 m between record means "
                              "1 to 8 years apart), likely a different datum",
    "EXCLUDED_LOW_QUALITY_TIER": "dropped, aggregator copy while an original provider is available",
    "NOT_ADJACENT_NO_OVERLAP": "dropped, no overlap with the kept data and more than 8 years apart; the longer record was kept",
    "REDISTRIBUTED_COPY": "dropped, identical copy of the base record from another provider",
    "SAME_SITE_OTHER_SENSOR": "dropped, second sensor of the same provider at the same site",
    "REVIEWER_MERGE_NOT_NEEDED": "merged by the reviewer's decision, but every day was already covered",
    "REVIEWER_DROPPED": "dropped by the reviewer's decision",
}
METHOD_V2 = (
    "GESLA4-AUTO-DEDUP v2: stations within 2 km that name the same site are tagged together. The top-ranked "
    "station (UHSLC research quality, UHSLC fast delivery, original provider, aggregator, CMEMS; then finer "
    "sampling; then longer record) is kept verbatim; others only fill calendar days it does not cover, using "
    "their own raw rows unmodified. Not used: records whose level differs by 0.20 m or more (0.05 m between "
    "record means 1 to 8 years apart), records more than 8 years away from kept data without overlap, identical "
    "copies from other providers and second sensors. Groups decided individually by the reviewer say so below."
)


def note_text(gid, result):
    if result.get("individual_fix"):
        what = "MERGE" if result["decision"] == "MERGE" else "KEEP (one station kept, the others dropped)"
        parts = [f"Duplicate review v2, candidate group {gid}. {what} as decided by the reviewer for this group "
                 f"(individual fix; automatic level checks not applied, level differences reported below)."]
    else:
        parts = [f"Duplicate review v2, candidate group {gid}. Automated result (v2 rules): {result['decision']}, "
                 f"confidence {result['confidence']}."]
    by_station = {}
    for name, s, e in result["segments"]:
        by_station.setdefault(name, []).append(f"{s:%Y-%m-%d} to {e:%Y-%m-%d}")
    for name in result["priority"]:
        a = result["audit"].get(name)
        if a is None:
            continue
        text = f"{name}: {ROLE_TEXT.get(a['role'], a['role'])}"
        if name in by_station:
            text += f"; data used {', '.join(by_station[name])}"
        if a["offset"] is not None:
            how = "median over overlapping data" if a["basis"] == "overlap" else "difference of record means"
            if abs(a["offset"]) < 0.0005:
                text += f"; same level as the reference ({how}"
            else:
                direction = "lower" if a["offset"] > 0 else "higher"
                text += f"; level {abs(a['offset']):.3f} m {direction} than the reference ({how}"
            text += f", r = {a['corr']:.3f})" if a["corr"] is not None else ")"
        elif a["basis"]:
            text += f"; {a['basis']}"
        parts.append(text + ".")
    return " ".join(parts)


def write_output(gid, result, out_path):
    """Version 1 writer with the version 2 method text and a NOTE listing every period used."""
    saved = v1.METHOD_SUMMARY
    v1.METHOD_SUMMARY = METHOD_V2
    try:
        tmp = out_path + ".tmp"
        v1.write_gesla_file(gid, result, tmp)
    finally:
        v1.METHOD_SUMMARY = saved
    with open(tmp, "r", encoding="utf-8") as f:
        lines = f.readlines()
    for i, line in enumerate(lines[:v1.HEADER_LINES]):
        if line.startswith("# NOTE "):
            lines[i] = "# NOTE " + note_text(gid, result).replace("\n", " ") + "\n"
        elif line.startswith("# OVERALL RECORD QUALITY"):
            lines[i] = "# OVERALL RECORD QUALITY Tagged by GESLA4-AUTO-DEDUP v2 from stations with no obvious issues\n"
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(lines)
    os.remove(tmp)


# ------------------------------------------------------------------ main
def main():
    n_groups = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    t0 = time.time()
    scr = pd.read_csv(SCREENING_CSV)
    included = scr[scr["Included"]]
    order = list(dict.fromkeys(included["Group"]))
    records = dict(zip(scr["Tides"], scr["Record"].fillna(0.0)))
    review = pd.read_csv(REVIEW_CSV, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    review["Group"] = review["Group"].astype(int)
    review["Action"] = review["Action"].str.strip().str.upper()

    os.makedirs(OUT_STATIONS, exist_ok=True)
    os.makedirs(OUT_RESULTS, exist_ok=True)
    decision_rows, comparison_rows = [], []

    for i, gid in enumerate(order):
        names = included.loc[included["Group"] == gid, "Tides"].tolist()
        with open(os.path.join(V1_RESULTS, f"{gid}.json"), encoding="utf-8") as f:
            v1_result = json.load(f)
        v1_actions = {n: a for n, a in actions_from_clusters(v1_result["clusters"]).items() if n in names}
        sub = review[review["Group"] == gid]
        decided = {n: a for n, a in zip(sub["Tides"], sub["Action"]) if a}
        shown = {n: a for n, a in zip(sub["Tides"], sub["AutoAction"]) if a}
        shown_version = next((v for v in sub["AutoVersion"] if v), "")
        if decided:
            # REVIEWED GROUP: the result the reviewer saw is the baseline for every station, and the
            # reviewer's own decisions override it. Undecided stations therefore keep what the reviewer
            # saw (and did not object to), never a different outcome from newer rules.
            baseline = {n: shown.get(n) or v1_actions.get(n, "KEEP") for n in names}
            final = {**baseline, **decided}
            corrected = any(a == "SPECIAL" or a != baseline.get(n) for n, a in decided.items())
            status = "corrected" if corrected else "approved"
        else:
            final, status = None, "not reviewed"

        if i >= n_groups:  # outside the processed range: carried over from version 1
            for n in names:
                decision_rows.append(_decision_row(gid, n, v1_actions.get(n, ""), v1_result, "v1", status))
            continue

        clusters, loaded = run_group(names, records)
        rules = actions_from_clusters(clusters)
        same_as_v1 = all(rules.get(n) == v1_actions.get(n) for n in names)
        rules_equal_final = None if final is None else all(rules.get(n) == final.get(n) for n in names)
        detail = "; ".join(
            f"{n}: v1={v1_actions.get(n)} rules={rules.get(n)} shown={shown.get(n, '-')} reviewer={decided.get(n, '-')}"
            for n in names
            if len({v1_actions.get(n), rules.get(n)} | ({final.get(n)} if final else set())) > 1)

        v1_used = {n for cl in v1_result["clusters"] if not cl.get("singleton")
                   for n, a in cl["audit"].items() if a["role"] in ("PRIMARY", "CONTRIBUTOR")}
        v1_has_screened = bool(v1_used - set(names))  # version 1 used a station the screening excluded
        if final is None:
            # never reviewed: rules output, kept out of the final dataset until reviewed
            source, outcome, individual_fix = "v2", "v2 rules (pending review)", False
        elif status == "approved" and shown_version == "v1" and not v1_has_screened:
            # approved while seeing version 1: exactly the version 1 result that was approved
            source, outcome, individual_fix = "v1", "approved version 1 result (unchanged)", False
        elif status == "approved" and shown_version == "v2" and rules_equal_final:
            source, outcome, individual_fix = "v2", "approved version 2 result", False
        else:
            # corrected groups; approved version 1 results that used a screened-out station; approved
            # results the current rules no longer reproduce: build exactly the reviewed outcome
            source, individual_fix = "v2", True
            outcome = ("INDIVIDUAL FIX: reviewer correction applied" if status == "corrected" else
                       "INDIVIDUAL FIX: approved outcome rebuilt without screened-out stations" if v1_has_screened
                       and shown_version == "v1" else "INDIVIDUAL FIX: approved outcome reproduced")
            clusters = build_from_actions({n: a for n, a in final.items() if n in loaded}, loaded)
            rules = actions_from_clusters(clusters)
        comparison_rows.append({
            "Group": gid, "Status": status, "ShownVersion": shown_version, "Stations": len(names),
            "RulesEqualV1": same_as_v1, "RulesEqualReviewed": rules_equal_final,
            "Conflict": False,
            "IndividualFix": individual_fix, "Outcome": outcome, "Detail": detail,
        })

        stale = os.path.join(OUT_RESULTS, f"{gid}.json")
        if source == "v1":  # never change a reviewed outcome that version 1 already produces
            if os.path.exists(stale):  # remove a version 2 result left by an earlier run
                with open(stale, encoding="utf-8") as f:
                    for cl in json.load(f)["clusters"]:
                        out = os.path.join(OUT_STATIONS, cl.get("out_name", ""))
                        if not cl.get("singleton") and os.path.isfile(out):
                            os.remove(out)
                os.remove(stale)
            for cl in v1_result["clusters"]:  # the version 2 folder holds every output, copied unchanged
                if not cl.get("singleton") and os.path.isfile(os.path.join(V1_ROOT, "stations", cl["out_name"])):
                    shutil.copy2(os.path.join(V1_ROOT, "stations", cl["out_name"]), os.path.join(OUT_STATIONS, cl["out_name"]))
            for n in names:
                decision_rows.append(_decision_row(gid, n, v1_actions[n], v1_result, "v1", status))
            print(f"  [{i + 1}/{n_groups}] group {gid}: {status}; {outcome}  ({time.time() - t0:.0f}s)", flush=True)
            continue

        caches = []
        for cl in clusters:
            if cl.get("singleton"):
                caches.append(cl)
                continue
            out_name = f"{cl['anchor']}_AUTO"
            write_output(gid, cl, os.path.join(OUT_STATIONS, out_name))
            caches.append({**v1.cluster_to_cache(out_name, cl), "individual_fix": bool(cl.get("individual_fix"))})
        cached = {"group": gid, "clusters": caches, "rules": "v2", "individual_fix": individual_fix}
        with open(stale, "w", encoding="utf-8") as f:
            json.dump(cached, f)
        for n in names:
            decision_rows.append(_decision_row(gid, n, rules.get(n, ""), cached, "v2", status))
        print(f"  [{i + 1}/{n_groups}] group {gid}: {status}; {outcome}  ({time.time() - t0:.0f}s)", flush=True)

    decisions = pd.DataFrame(decision_rows)
    decisions.to_csv(DECISIONS_CSV, index=False)
    comp = pd.DataFrame(comparison_rows)
    comp.to_csv(COMPARISON_CSV, index=False)
    write_auto_table(decisions, included)
    print(f"\nwrote {DECISIONS_CSV}\nwrote {COMPARISON_CSV}\nwrote {AUTO_CSV}")
    print(comp.groupby(["Status", "Outcome"]).size().to_string())


def write_auto_table(decisions, included):
    """Version 1's annotated duplicates table, filled from version 2 where a group was
    processed by version 2 and from version 1 everywhere else."""
    dup_full = pd.read_csv(DUPLICATES_CSV)
    for col in ["AUTO_Decision", "AUTO_Confidence", "AUTO_OutputFile", "AUTO_Role", "AUTO_Tier",
                "AUTO_ResolutionSec", "AUTO_DatumOffset_m", "AUTO_OverlapCorr", "AUTO_SegmentRange", "AUTO_Version"]:
        dup_full[col] = pd.Series([""] * len(dup_full), index=dup_full.index, dtype=object)
    v2_groups = set(decisions.loc[decisions["Source"] == "v2", "Group"])
    reviewed = set(included["Tides"])
    for gid in dup_full["Group"].dropna().astype(int).unique():
        source = "v2" if gid in v2_groups else "v1"
        path = os.path.join(OUT_RESULTS if source == "v2" else V1_RESULTS, f"{gid}.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
        v1.apply_cached_result(dup_full, gid, cached)
        rows = dup_full["Group"] == gid
        dup_full.loc[rows, "AUTO_Version"] = source
        for cl in cached["clusters"]:  # individual fixes: stations the reviewer kept or dropped on their own
            if cl.get("singleton") and cl.get("action") in ("DROP", "SPECIAL"):
                row = rows & (dup_full["Tides"] == cl["station"])
                dup_full.loc[row, "AUTO_Role"] = f"REVIEWER_{cl['action']}"
                dup_full.loc[row, "AUTO_Decision"] = cl["action"]
        if source == "v2":  # screened-out stations take no part in version 2
            out = rows & ~dup_full["Tides"].isin(reviewed)
            dup_full.loc[out, "AUTO_Role"] = "SCREENED_OUT_QUALITY"
    dup_full.to_csv(AUTO_CSV, index=False)


def _decision_row(gid, name, action, result, source, status):
    out_file, folder = "", ""
    for cl in result["clusters"]:
        if cl.get("singleton"):
            continue
        role = cl.get("audit", {}).get(name, {}).get("role")
        if action in ("MERGE", "KEEP") and role in ("PRIMARY", "CONTRIBUTOR", "REVIEWER_MERGE_NOT_NEEDED"):
            out_file, folder = cl["out_name"], "deduplicated_auto_v2/stations"  # v1 files are copied there too
    if not out_file and action in ("KEEP", "SPECIAL"):
        out_file, folder = name, "GESLA4.1"
    return {"Group": gid, "Tides": name, "FinalAction": action, "OutputFile": out_file, "Folder": folder,
            "Source": source, "ReviewStatus": status}


if __name__ == "__main__":
    main()
