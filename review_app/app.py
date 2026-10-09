"""
Duplicate review app, version 2.

Differences from version 1 (Python/review_app, left unchanged):
  * Only stations whose header says "No obvious issues" are reviewed, and
    only groups where at least two such stations remain (see
    build_review_v2.py and data/screening_v2.csv).
  * Decisions are recorded per station (Merge, Keep separate, Drop, Special),
    so a group of three or more can be split, e.g. drop one station and merge
    the other two. Group buttons set every station at once.
  * A new Special decision for cases that need individual treatment.
  * The automated result formerly labelled KEEP_SINGLE is shown as Drop
    (one station kept, the others dropped), and every station gets a plain
    sentence explaining what the automated method did with it and why.
  * Time series zoom on both axes (box, mouse wheel, or one axis at a time);
    zooming in loads full-resolution data for the visible window.
  * Every trace can be switched off individually from the legend.

Decisions are written to data/review_v2.csv immediately. Version 1's
decisions (in Duplicates_GESLA4_2km.csv) are shown for reference only.

Run (from this folder):  python app.py   then open http://127.0.0.1:5051
"""

import csv
import json
import os
import threading
from datetime import datetime
from functools import lru_cache

import pandas as pd
from flask import Flask, abort, jsonify, render_template, request

import common as c

ACTIONS = {
    "MERGE": "Merge",
    "KEEP": "Keep separate",
    "DROP": "Drop",
    "SPECIAL": "Special",
}
REVIEW_COLUMNS = ["Group", "Tides", "Lat", "Lon", "Action", "ActionNeeded", "AutoAction", "AutoVersion", "Round",
                  "Note", "Updated"]
TEXT_COLUMNS = ("Action", "ActionNeeded", "AutoAction", "AutoVersion", "Round", "Note", "Updated")
ROUNDS_FILE = os.path.join(c.DATA_DIR, "review_rounds.json")
RAW_POINT_LIMIT = 400_000  # raw-data view: most observations sent for one window (all traces)

app = Flask(__name__)
_write_lock = threading.Lock()


# ------------------------------------------------------------------ review file
def load_index():
    if not os.path.exists(c.INDEX_FILE):
        return []
    with open(c.INDEX_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def station_positions():
    """{station: (lat, lon)} from the screening table."""
    scr = pd.read_csv(c.SCREENING_CSV)
    return {r.Tides: (round(float(r.lat), 6), round(float(r.lon), 6)) for r in scr.itertuples()}


def _read_csv_any(path):
    """The review file may have been saved by Excel (often in the Windows code page)."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return pd.read_csv(path, dtype={col: str for col in TEXT_COLUMNS}, encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise


def load_review():
    """Reviewer decisions; created from the screening on first use.

    ActionNeeded is always recomputed from the actions, so edits made in Excel
    (or values written as TRUE/FALSE by Excel) are picked up consistently.
    """
    if os.path.exists(c.REVIEW_CSV):
        df = _read_csv_any(c.REVIEW_CSV)
    else:
        df = pd.DataFrame(columns=REVIEW_COLUMNS)
    for col in TEXT_COLUMNS:
        df[col] = df[col].fillna("").astype(str) if col in df else ""
    df["Action"] = df["Action"].str.strip().str.upper()  # notes are kept exactly as typed
    # make sure every reviewed station has a row
    rows = [(e["group"], name) for e in load_index() for name in e["stations"]]
    have = set(zip(df["Group"].astype(int), df["Tides"])) if len(df) else set()
    missing = [r for r in rows if r not in have]
    if missing:
        df = pd.concat([df, pd.DataFrame({"Group": [g for g, _ in missing], "Tides": [n for _, n in missing],
                                          **{col: "" for col in TEXT_COLUMNS}})], ignore_index=True)
    df["Group"] = df["Group"].astype(int)
    pos = station_positions()
    df["Lat"] = [pos.get(n, (None, None))[0] for n in df["Tides"]]
    df["Lon"] = [pos.get(n, (None, None))[1] for n in df["Tides"]]
    for gid, sub in df.groupby("Group"):
        df.loc[sub.index, "ActionNeeded"] = action_needed(dict(zip(sub["Tides"], sub["Action"])), auto_suggestions(gid),
                                                         dict(zip(sub["Tides"], sub["AutoAction"])))
    return df[REVIEW_COLUMNS]


class ReviewFileLocked(RuntimeError):
    pass


def save_review(df):
    os.makedirs(c.DATA_DIR, exist_ok=True)
    tmp = c.REVIEW_CSV + ".tmp"
    df.to_csv(tmp, index=False, quoting=csv.QUOTE_MINIMAL, encoding="utf-8-sig")
    try:
        os.replace(tmp, c.REVIEW_CSV)
    except PermissionError:
        os.remove(tmp)
        raise ReviewFileLocked("review_v2.csv is open in another program (probably Excel). "
                               "Close it there and click again.") from None


# ------------------------------------------------------------- review rounds
def load_rounds():
    """[{"round": n, "label": ..., "started": ...}]; the last one is the current round."""
    if os.path.exists(ROUNDS_FILE):
        with open(ROUNDS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return [{"round": 1, "label": "Round 1", "started": datetime.now().strftime("%Y-%m-%d %H:%M")}]


def save_rounds(rounds):
    os.makedirs(c.DATA_DIR, exist_ok=True)
    with open(ROUNDS_FILE, "w", encoding="utf-8") as f:
        json.dump(rounds, f, indent=2)


def current_round():
    return load_rounds()[-1]


def group_was_wrong(sub):
    """A reviewed group counts as a mistake of the automated method when any decided station differs
    from the automated result shown at review time (AutoAction), or is marked Special."""
    return any(a and (a == "SPECIAL" or a != auto) for a, auto in zip(sub["Action"], sub["AutoAction"]))


def correction_info(sub):
    """What the reviewer changed in a group: round, whether it was a correction of the automated
    result shown at review time, and the per-station changes (station, shown, decided)."""
    if sub is None or not (sub["Action"] != "").any():
        return {"round": "", "corrected": False, "changes": []}
    changes = [(t, s or "-", a) for t, a, s in zip(sub["Tides"], sub["Action"], sub["AutoAction"])
               if a and (a == "SPECIAL" or a != s)]
    return {"round": next((r for r in sub["Round"] if r), ""), "corrected": bool(changes), "changes": changes}


def round_stats(df=None):
    """Per round: groups and stations assessed, groups corrected, share the automated method got right."""
    df = load_review() if df is None else df
    rounds = load_rounds()
    out = []
    for r in rounds:
        sub = df[(df["Round"] == str(r["round"])) & df["Group"].isin(df.loc[df["Action"] != "", "Group"])]
        groups = list(sub.groupby("Group"))
        wrong = sum(group_was_wrong(g) for _, g in groups)
        n = len(groups)
        out.append({**r, "groups": n, "stations": len(sub), "wrong": wrong,
                    "accuracy": None if n == 0 else round(100.0 * (n - wrong) / n, 1)})
    return out


def group_decision(actions):
    """One label for a group from its stations' actions."""
    values = [a for a in actions if a]
    if not values:
        return ""
    if len(values) < len(actions):
        return "PARTIAL"
    kinds = set(values)
    if "SPECIAL" in kinds:
        return "SPECIAL"
    if kinds == {"MERGE"}:
        return "MERGE"
    if kinds == {"KEEP"}:
        return "LEAVE_AS_IS"
    if kinds <= {"KEEP", "DROP"}:
        return "DROP"
    return "+".join(k for k in ("MERGE", "KEEP", "DROP") if k in kinds)


def decision_sentence(actions):
    """Plain-language summary of a group's decisions."""
    by_action = {}
    for name, action in actions.items():
        by_action.setdefault(action or "", []).append(name)
    parts = []
    if by_action.get("MERGE"):
        names = by_action["MERGE"]
        parts.append(("Merge " + " and ".join(names)) if len(names) > 1 else f"Merge {names[0]} (no partner selected)")
    if by_action.get("KEEP"):
        parts.append("keep " + ", ".join(by_action["KEEP"]) + " as separate station" +
                     ("s" if len(by_action["KEEP"]) > 1 else ""))
    if by_action.get("DROP"):
        parts.append("drop " + ", ".join(by_action["DROP"]))
    if by_action.get("SPECIAL"):
        parts.append("special treatment for " + ", ".join(by_action["SPECIAL"]) + " (see note)")
    if by_action.get(""):
        parts.append("no decision yet for " + ", ".join(by_action[""]))
    text = "; ".join(parts)
    return text[:1].upper() + text[1:] + "." if text else ""


@lru_cache(maxsize=1)
def v1_reviews():
    """Version 1 decisions {gid: (flag, note)} for reference (empty if the table is not available)."""
    if not os.path.exists(c.DUPLICATES_CSV):
        return {}
    df = pd.read_csv(c.DUPLICATES_CSV).dropna(subset=["Group"])
    df["Group"] = df["Group"].astype(int)
    out = {}
    for gid, sub in df.groupby("Group"):
        flags = sorted({f for f in sub.get("Flag", pd.Series(dtype=str)).fillna("") if f})
        notes = [n for n in sub.get("Note", pd.Series(dtype=str)).fillna("") if n]
        out[gid] = (flags[0] if len(flags) == 1 else "/".join(flags), notes[0] if notes else "")
    return out


# -------------------------------------------------------- automated result text
TIER_TEXT = {
    1: "UHSLC research-quality data",
    2: "UHSLC fast-delivery data",
    3: "data from the original national or regional provider",
    4: "data redistributed by an aggregator (CMEMS, BODC, GLOSS or ESEAS)",
    5: "data redistributed by CMEMS (ranked lowest in version 2)",
}
CONFIDENCE_TEXT = {
    "HIGH": "every gap filler overlaps the base record with a median level difference under 5 cm "
            "and a correlation of at least 0.9",
    "LOW": "at least one gap filler differs from the base record by 5 cm or more, correlates below 0.9, "
           "or could only be compared through record means",
    "N/A": "nothing was added to the base record",
    "REVIEWER": "decided by the reviewer for this group (individual fix); automatic level checks not applied",
}


def _resolution(seconds):
    if not seconds:
        return "unknown"
    minutes = seconds / 60
    if minutes >= 60 and minutes % 60 == 0:
        hours = int(minutes // 60)
        return "hourly" if hours == 1 else f"{hours}-hourly"
    return f"{minutes:g}-minute"


def _periods(segments, name, limit=3):
    spans = [(s, e) for n, s, e in segments if n == name]
    if not spans:
        return 0, 0, ""
    days = sum((pd.Timestamp(e) - pd.Timestamp(s)).total_seconds() for s, e in spans) / 86400
    shown = ", ".join(f"{s[:10]} to {e[:10]}" for s, e in spans[:limit])
    if len(spans) > limit:
        shown += f", and {len(spans) - limit} more"
    return len(spans), days, shown


def _relative(offset, reference):
    """The pipeline's offset is reference minus station: positive means the station sits lower."""
    return f"{abs(offset):.3f} m {'lower' if offset > 0 else 'higher'} than {reference}"


def explain_station(name, role, cluster):
    audit = cluster["audit"].get(name, {})
    segments = cluster.get("segments", [])
    tier = cluster.get("tiers", {}).get(name)
    res = _resolution(cluster.get("resolutions", {}).get(name))
    offset, corr, n, basis = audit.get("offset"), audit.get("corr"), audit.get("n_overlap"), audit.get("basis")

    if role == "PRIMARY":
        rank = f"ranked first in its cluster: {TIER_TEXT.get(tier, 'unknown source')}, {res} sampling"
        return ("Base record",
                f"Kept unchanged and used wherever it has data ({rank}; ranking is source type, then "
                f"sampling interval, then effective record length).")
    if role == "CONTRIBUTOR":
        count, days, shown = _periods(segments, name)
        if basis == "overlap":
            level = "the same level as the base record" if abs(offset) < 0.0005 else _relative(offset, "the base record")
            check = (f"Level check over {n:,} matched observations: {level} (median)"
                     + (f", correlation {corr:.3f}" if corr is not None else "") + ".")
        elif basis == "mean":
            check = (f"No overlapping data to compare, so record means were compared instead: its mean is "
                     f"{_relative(offset, 'the nearest kept station')}.")
        else:
            check = "No level check was possible."
        return ("Gap filler",
                f"Its own observations were inserted, unchanged, only where higher-ranked stations had no data: "
                f"{count} period{'s' if count != 1 else ''} totalling {days:,.0f} days ({shown}). {check}")
    if role == "UNUSED":
        return ("Not used", "Every day it covers was already covered by a higher-ranked station, so nothing was taken from it.")
    if role == "DATUM_MISMATCH_DROPPED":
        how = "median over overlapping data" if basis == "overlap" else (
            f"comparing record means; {basis[6:]}" if basis and basis.startswith("mean,") else "comparing record means")
        limit = "0.05 m" if basis and "limit 0.05" in basis else "0.20 m"
        return ("Dropped",
                f"Its level is {_relative(offset, 'the reference')} ({how}). That exceeds the {limit} limit and "
                f"points to a different datum, so it was left out rather than shifted.")
    if role == "EXCLUDED_LOW_QUALITY_TIER":
        return ("Dropped",
                "It is " + TIER_TEXT[4] + ", and a station from the original provider is available in this cluster, "
                "so it was not used even to fill gaps.")
    if role == "NO_VALID_DATA":
        return ("Dropped", "The file has no usable observations.")
    # roles introduced by pipeline version 2
    if role == "NOT_ADJACENT_NO_OVERLAP":
        return ("Dropped",
                f"It never overlaps the kept data and lies more than a year away from it ({basis}); the longer record "
                f"was kept instead of joining records whose levels cannot be compared.")
    if role == "REDISTRIBUTED_COPY":
        return ("Dropped",
                "It is an identical copy of the base record from another provider, and the years it would fill are "
                "covered by other records of the base record's own provider that were not used.")
    if role == "REVIEWER_DROPPED":
        return ("Dropped (reviewer)", "Dropped by the reviewer's decision for this group (individual fix).")
    if role == "REVIEWER_MERGE_NOT_NEEDED":
        return ("Merged (reviewer)", "The reviewer decided to merge it, but every day it covers was already covered "
                                     "by a higher-ranked station, so none of its observations were needed.")
    if role == "SAME_SITE_OTHER_SENSOR":
        return ("Dropped", "It is a second sensor of the same provider at the same site, recording at the same time; "
                           "the higher-ranked sensor was kept and the two were not mixed.")
    return (role.title().replace("_", " "), "")


def _load_results(folder):
    out = {}
    if os.path.isdir(folder):
        for fname in os.listdir(folder):
            if fname.endswith(".json"):
                with open(os.path.join(folder, fname), "r", encoding="utf-8") as f:
                    out[int(fname[:-5])] = json.load(f)
    return out


@lru_cache(maxsize=1)
def _results_and_versions():
    results = {gid: (r, "v1") for gid, r in _load_results(c.AUTO_RESULTS_CACHE).items()}
    results.update({gid: (r, "v2") for gid, r in _load_results(c.AUTO_V2_RESULTS_CACHE).items()})
    return results


def auto_results():
    """{gid: results_cache JSON}: pipeline version 2 where it has processed the group, else version 1."""
    return {gid: r for gid, (r, _) in _results_and_versions().items()}


def auto_version(gid):
    entry = _results_and_versions().get(gid)
    return entry[1] if entry else None


def auto_output_path(gid, out_name):
    folder = c.AUTO_V2_STATIONS_DIR if auto_version(gid) == "v2" else c.AUTO_STATIONS_DIR
    return os.path.join(folder, out_name)


@lru_cache(maxsize=64)
def auto_traces(gid):
    """Overview traces of the automated output files of a version 2 group, decimated on the
    group's own time bins (version 1 traces are already in the group cache)."""
    data = c.read_group(gid)
    result = auto_results().get(gid)
    if data is None or result is None:
        return []
    edges = c.bin_edges(data["bin_start"], data["bin_end"])
    traces = []
    for cl in result["clusters"]:
        if cl.get("singleton"):
            continue
        path = auto_output_path(gid, cl["out_name"])
        if not os.path.exists(path):
            continue
        traces.append({"name": cl["out_name"], "decision": cl["decision"], "confidence": cl["confidence"],
                       "primary_name": cl["primary_name"], **c.to_plot(full_series(path), edges)})
    return traces


def auto_summary(gid):
    """Badge for the group list: MERGE, DROP (formerly KEEP_SINGLE), LEAVE_AS_IS or MIXED."""
    result = auto_results().get(gid)
    if result is None:
        return None
    merges = [cl for cl in result["clusters"] if not cl.get("singleton")]
    if not merges:
        return {"decision": "LEAVE_AS_IS", "confidence": "N/A"}
    labels = {"DROP" if cl["decision"] == "KEEP_SINGLE" else cl["decision"] for cl in merges}
    if len(labels) == 1 and len(merges) == len(result["clusters"]):
        return {"decision": labels.pop(), "confidence": merges[0]["confidence"]}
    confs = [cl["confidence"] for cl in merges]
    return {"decision": "MIXED", "confidence": "HIGH" if all(x == "HIGH" for x in confs) else "LOW"}


def auto_explanation(gid, reviewed, quality):
    """Clusters with a headline and one plain sentence per station."""
    result = auto_results().get(gid)
    if result is None:
        return None
    note_screened = lambda n: (f" Screened out in version 2 ({quality.get(n, 'quality unknown').lower()})."
                               if n not in reviewed else "")
    clusters = []
    singles = [cl["station"] for cl in result["clusters"] if cl.get("singleton")]
    for cl in result["clusters"]:
        if cl.get("singleton"):
            continue
        is_merge = cl["decision"] == "MERGE"
        used = [n for n in cl["priority"] if cl["audit"].get(n, {}).get("role") in ("PRIMARY", "CONTRIBUTOR")]
        if is_merge:
            headline = (f"Merge: {len(used)} stations combined into {cl['out_name']}, built on "
                        f"{cl['primary_name']}.")
        else:
            headline = (f"Drop: only {cl['primary_name']} was kept; the other "
                        f"{len(cl['priority']) - 1} station{'s were' if len(cl['priority']) > 2 else ' was'} dropped "
                        f"(shown in the automated method's output as {cl['out_name']}).")
        stations = []
        for name in cl["priority"]:
            role = cl["audit"].get(name, {}).get("role", "")
            label, text = explain_station(name, role, cl)
            stations.append({"name": name, "label": label, "text": text + note_screened(name),
                             "screened": name not in reviewed})
        clusters.append({
            "decision": "MERGE" if is_merge else "DROP",
            "confidence": cl.get("confidence", "N/A"),
            "confidence_text": CONFIDENCE_TEXT.get(cl.get("confidence"), ""),
            "headline": headline,
            "stations": stations,
        })
    separate = []
    for cl in result["clusters"]:
        if not cl.get("singleton"):
            continue
        n, action = cl["station"], cl.get("action", "KEEP")
        if cl.get("reason"):  # individual fix
            label = {"KEEP": "Kept (reviewer)", "DROP": "Dropped (reviewer)", "SPECIAL": "Special (reviewer)"}.get(action, action)
            text = "Decided individually by the reviewer for this group; the automatic rules did not reproduce it."
        else:
            label = "Kept separately"
            text = ("Its site name does not match the other stations closely enough, or it comes from a different "
                    "agency (NOAA and USGS gauges are never merged), so it was treated as a different gauge and "
                    "left unchanged.")
        separate.append({"name": n, "label": label, "text": text + note_screened(n), "screened": n not in reviewed})
    return {"clusters": clusters, "separate": separate}


def auto_suggestions(gid):
    """The automated method's outcome expressed as a review action per station.

    Merge cluster: base record and gap fillers -> MERGE, everything else -> DROP.
    Keep-single cluster: the kept station -> KEEP, the others -> DROP.
    Station treated as a different gauge -> KEEP.
    """
    result = auto_results().get(gid)
    if result is None:
        return {}
    out = {}
    for cl in result["clusters"]:
        if cl.get("singleton"):
            out[cl["station"]] = cl.get("action", "KEEP")  # individual fixes can keep or drop a single station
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


def equivalent(actions):
    """A Merge without any partner in its group means the station is kept as is: compare it as Keep."""
    merges = [n for n, a in actions.items() if a == "MERGE"]
    return {n: ("KEEP" if a == "MERGE" and len(merges) == 1 else a) for n, a in actions.items()}


def action_needed(actions, suggestions, shown=None):
    """`shown` (the automated result seen at review time) fills undecided stations when judging
    whether a Merge has a partner: a blank means 'as shown'."""
    effective = {n: a or (shown or {}).get(n, "") for n, a in actions.items()}
    lone = {n for n, a in equivalent(effective).items() if effective[n] == "MERGE" and a == "KEEP"}
    if any(actions.values()):  # once a group is reviewed, an undecided station means "as shown"
        actions = effective
    actions = {n: ("KEEP" if n in lone else a) for n, a in actions.items()}
    return _action_needed(actions, equivalent(suggestions))


def _action_needed(actions, suggestions):
    """True as soon as any decided station differs from the automated outcome
    or is Special (even if other stations are still undecided); False when every
    station is decided and all equal the automated outcome; '' otherwise."""
    decided = {n: a for n, a in actions.items() if a}
    if any(a == "SPECIAL" or suggestions.get(n) != a for n, a in decided.items()):
        return "True"
    if decided and len(decided) == len(actions):
        return "False"
    return ""


SHORT_TIER = {1: "UHSLC research quality", 2: "UHSLC fast delivery", 3: "original provider", 4: "aggregator copy",
              5: "CMEMS copy"}


def _level_text(audit, base="base record"):
    offset, basis = audit.get("offset"), audit.get("basis")
    if offset is None:
        return "no level check"
    if basis == "overlap":
        corr = audit.get("corr")
        r = f", r = {corr:.3f}" if corr is not None else ""
        if abs(offset) < 0.0005:
            return f"same level as {base} over {audit.get('n_overlap') or 0:,} matched observations{r}"
        return f"{_relative(offset, base)} (median of {audit.get('n_overlap') or 0:,} matched observations{r})"
    return f"no overlap; mean {_relative(offset, 'the nearest kept station')}"


def _all_periods(segments, name):
    """Every period a station contributes, as 'YYYY-MM-DD to YYYY-MM-DD', comma separated."""
    return ", ".join(f"{s[:10]} to {e[:10]}" for n, s, e in segments if n == name)


def auto_summary_text(gid, reviewed, full_periods=False):
    """Objective one-paragraph summary of what the automated method did.

    full_periods=True lists every merged period of every station (used for the
    header note of the output file); otherwise only the overall range is given.
    """
    result = auto_results().get(gid)
    if result is None:
        return ""
    mark = lambda n: n if n in reviewed else n + "*"
    sentences = []
    for cl in result["clusters"]:
        if cl.get("singleton"):
            continue
        roles = {}
        for name in cl["priority"]:
            roles.setdefault(cl["audit"].get(name, {}).get("role", ""), []).append(name)
        if cl["decision"] == "MERGE":
            sentences.append(f"Automated result: MERGE into {cl['out_name']}, confidence {cl['confidence']}.")
        else:
            sentences.append(f"Automated result: DROP, only {mark(cl['primary_name'])} kept.")
        segments = cl.get("segments", [])
        for name in roles.get("PRIMARY", []):
            used = _all_periods(segments, name)
            sentences.append(f"Base record: {mark(name)} ({SHORT_TIER.get(cl['tiers'].get(name), 'unknown source')}, "
                             f"{_resolution(cl.get('resolutions', {}).get(name))}), kept unchanged"
                             + (f", used {used}" if used else "") + ".")
        fillers = []
        for name in roles.get("CONTRIBUTOR", []):
            spans = [(s, e) for n, s, e in segments if n == name]
            count, days, _ = _periods(segments, name)
            when = (_all_periods(segments, name) if full_periods
                    else f"{min(s for s, _ in spans)[:10]} to {max(e for _, e in spans)[:10]}")
            fillers.append(f"{mark(name)} ({count} period{'s' if count != 1 else ''}, {days:,.0f} days: {when}; "
                           f"{_level_text(cl['audit'][name])})")
        if fillers:
            sentences.append("Gap fillers: " + "; ".join(fillers) + ".")
        datum = [f"{mark(n)} ({_relative(cl['audit'][n]['offset'], 'the reference')})"
                 for n in roles.get("DATUM_MISMATCH_DROPPED", [])]
        if datum:
            sentences.append("Dropped for a level difference of 0.20 m or more: " + "; ".join(datum) + ".")
        if roles.get("EXCLUDED_LOW_QUALITY_TIER"):
            sentences.append("Dropped as aggregator copies: " + ", ".join(map(mark, roles["EXCLUDED_LOW_QUALITY_TIER"])) + ".")
        if roles.get("UNUSED"):
            sentences.append("Not used (fully covered by higher-ranked stations): "
                             + ", ".join(map(mark, roles["UNUSED"])) + ".")
        if roles.get("NO_VALID_DATA"):
            sentences.append("Dropped, no usable data: " + ", ".join(map(mark, roles["NO_VALID_DATA"])) + ".")
        if roles.get("NOT_ADJACENT_NO_OVERLAP"):
            sentences.append("Dropped, no overlap and more than a year from the kept (longer) record: "
                             + ", ".join(f"{mark(n)} ({cl['audit'][n].get('basis')})"
                                         for n in roles["NOT_ADJACENT_NO_OVERLAP"]) + ".")
        if roles.get("REDISTRIBUTED_COPY"):
            sentences.append("Dropped as a copy of the base record from another provider: "
                             + ", ".join(map(mark, roles["REDISTRIBUTED_COPY"])) + ".")
        if roles.get("REVIEWER_DROPPED"):
            sentences.append("Dropped by the reviewer: " + ", ".join(map(mark, roles["REVIEWER_DROPPED"])) + ".")
        if roles.get("SAME_SITE_OTHER_SENSOR"):
            sentences.append("Dropped as a second sensor at the same site: "
                             + ", ".join(map(mark, roles["SAME_SITE_OTHER_SENSOR"])) + ".")
    singles = [cl["station"] for cl in result["clusters"] if cl.get("singleton") and cl.get("action", "KEEP") == "KEEP"]
    dropped = [cl["station"] for cl in result["clusters"] if cl.get("singleton") and cl.get("action") == "DROP"]
    special = [cl["station"] for cl in result["clusters"] if cl.get("singleton") and cl.get("action") == "SPECIAL"]
    if result.get("individual_fix"):
        sentences.insert(0, "Individual fix: this group follows the reviewer's decisions.")
    if singles:
        sentences.append("Kept as separate stations: " + ", ".join(map(mark, singles)) + ".")
    if dropped:
        sentences.append("Dropped by the reviewer: " + ", ".join(map(mark, dropped)) + ".")
    if special:
        sentences.append("Special treatment (reviewer): " + ", ".join(map(mark, special)) + ".")
    if any(n not in reviewed for n in auto_suggestions(gid)):
        sentences.append("* screened out in version 2.")
    return " ".join(sentences)


def header_note(gid, data, actions, needed):
    """Single-line NOTE for the header of the merged output file (GESLA format).

    Describes the final decision, what the automated method did and which
    stations were screened out. The version 2 pipeline is meant to write this
    text; the review page shows a preview built from the current decisions.
    """
    reviewed = {s["name"] for s in data["stations"]}
    parts = [f"Duplicate review v2, candidate group {gid}."]
    sentence = decision_sentence(actions)
    parts.append(("Reviewer decision: " + sentence) if sentence else "Reviewer decision: not yet recorded.")
    if needed == "False":
        parts.append("The reviewer confirmed the automated result.")
    elif needed == "True":
        parts.append("The reviewer changed the automated result.")
    summary = auto_summary_text(gid, reviewed, full_periods=True)
    if summary:
        parts.append(summary)
    if data["screened_out"]:
        parts.append("Screened out before review (header quality other than 'No obvious issues'): "
                     + ", ".join(f"{s['name']} ({s['quality']})" for s in data["screened_out"]) + ".")
    return "# NOTE " + " ".join(p.replace("\n", " ") for p in parts)


# ------------------------------------------------------------------- full detail
@lru_cache(maxsize=12)
def full_series(path):
    return c.load_series(path)


def _window(series, start, end):
    return series[(series.index >= start) & (series.index <= end)]


# ------------------------------------------------------------------------ pages
@app.route("/")
def index():
    entries = load_index()
    if not entries:
        return "No groups yet. Run build_review_v2.py first.", 404
    review = load_review()
    by_group = {gid: sub for gid, sub in review.groupby("Group")}
    rows, n_done, n_needed = [], 0, 0
    for e in entries:
        sub = by_group.get(e["group"])
        actions = list(sub["Action"]) if sub is not None else []
        decision = group_decision(actions)
        needed = next((v for v in sub["ActionNeeded"] if v), "") if sub is not None else ""
        n_done += decision != ""  # any decision: undecided stations count as "as shown"
        n_needed += needed == "True"
        note = next((n for n in (sub["Note"] if sub is not None else []) if n), "")
        info = correction_info(sub)
        rows.append({**e, "decision": decision, "needed": needed, "note": note,
                     "auto": auto_summary(e["group"]) or {}, "auto_version": auto_version(e["group"]),
                     "review_round": info["round"], "corrected": info["corrected"]})
    screening = pd.read_csv(c.SCREENING_CSV) if os.path.exists(c.SCREENING_CSV) else None
    stats = None
    if screening is not None:
        stats = {
            "candidates": len(screening),
            "groups": int(screening["Group"].nunique()),
            "screened": int((screening["Quality"] != c.GOOD_QUALITY).sum()),
            "reviewed_stations": int(screening["Included"].sum()),
        }
    return render_template("index.html", rows=rows, total=len(entries), reviewed=n_done, needed=n_needed,
                           stats=stats, rounds=round_stats(review))


def _fix_status(sub, gid):
    """For a group the reviewer corrected: the changes and whether the current automated
    result (after re-running the pipeline) now follows them."""
    info = correction_info(sub)
    if not info["corrected"]:
        return None
    now = equivalent(auto_suggestions(gid))
    decided_all = equivalent({t: a or s for t, a, s in zip(sub["Tides"], sub["Action"], sub["AutoAction"])})
    rows = [{"station": t, "shown": shown, "decided": decided, "now": now.get(t, "-"),
             "applied": decided != "SPECIAL" and now.get(t) == decided_all.get(t, decided)}
            for t, shown, decided in info["changes"]]
    return {"round": info["round"], "rows": rows, "all_applied": all(r["applied"] for r in rows),
            "version": auto_version(gid)}


@app.route("/group/<int:gid>")
def group_page(gid):
    entries = load_index()
    ids = [e["group"] for e in entries]
    if gid not in ids:
        abort(404, f"Group {gid} is not part of the version 2 review.")
    data = c.read_group(gid)
    if data is None:
        abort(404, f"Group {gid} has no cached data; run build_review_v2.py.")
    review = load_review()
    sub = review[review["Group"] == gid]
    actions = dict(zip(sub["Tides"], sub["Action"]))
    note = next((n for n in sub["Note"] if n), "")
    pos = ids.index(gid)
    reviewed = {s["name"] for s in data["stations"]}
    quality = {s["name"]: s.get("quality", "") for s in data["stations"] + data["screened_out"]}
    v1_flag, v1_note = v1_reviews().get(gid, ("", ""))
    needed = next((v for v in sub["ActionNeeded"] if v), "")
    ordered = {s["name"]: actions.get(s["name"], "") for s in data["stations"]}
    span = pd.Timestamp(data["bin_end"]) - pd.Timestamp(data["bin_start"])
    version = auto_version(gid)
    if version == "v2":  # plot the version 2 output instead of the cached version 1 output
        # precomputed in the review-data package (no station files needed); else read the output files
        data = {**data, "auto": data["auto_v2"] if "auto_v2" in data else auto_traces(gid)}
    return render_template(
        "group.html",
        gid=gid, idx=pos + 1, total=len(ids),
        prev_gid=ids[pos - 1] if pos > 0 else None,
        next_gid=ids[pos + 1] if pos < len(ids) - 1 else None,
        data=data, actions=actions, note=note, needed=needed,
        decision=group_decision(list(ordered.values())),
        sentence=decision_sentence(ordered),
        auto=auto_explanation(gid, reviewed, quality),
        suggestions={n: a for n, a in auto_suggestions(gid).items() if n in reviewed},
        summary=auto_summary_text(gid, reviewed),
        header_note=header_note(gid, data, ordered, needed),
        overview_bin_hours=span.total_seconds() / 3600 / (c.MAX_POINTS // 2),
        v1_flag=v1_flag, v1_note=v1_note, auto_version=version,
        round=[s for s in round_stats(review) if s["round"] == current_round()["round"]][0],
        fix=_fix_status(sub, gid),
        action_labels=ACTIONS,
    )


# -------------------------------------------------------------------------- API
@app.errorhandler(ReviewFileLocked)
def review_file_locked(exc):
    return jsonify({"error": str(exc)}), 409


def _group_rows(df, gid):
    mask = df["Group"] == gid
    if not mask.any():
        abort(404, "group not found")
    return mask


def _response(df, gid):
    sub = df[df["Group"] == gid]
    actions = dict(zip(sub["Tides"], sub["Action"]))
    needed = next((v for v in sub["ActionNeeded"] if v), "")
    data = c.read_group(gid)
    stats = [s for s in round_stats(df) if s["round"] == current_round()["round"]][0]
    return jsonify({
        "status": "ok",
        "actions": actions,
        "needed": needed,
        "round": stats,
        "decision": group_decision(list(actions.values())),
        "sentence": decision_sentence(actions),
        "header_note": header_note(gid, data, actions, needed) if data else "",
    })


def _apply(gid, actions, needed=None):
    """Store station actions, then the group's ActionNeeded (computed unless given).

    The first time a group is reviewed, the automated result shown at that moment
    (AutoAction, AutoVersion) and the current review round are recorded, so the
    accuracy of each round stays fixed even after the pipeline learns from it."""
    with _write_lock:
        df = load_review()
        mask = _group_rows(df, gid)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        if not (df.loc[mask, "AutoAction"] != "").any():
            shown = auto_suggestions(gid)
            df.loc[mask, "AutoAction"] = [shown.get(t, "") for t in df.loc[mask, "Tides"]]
            df.loc[mask, "AutoVersion"] = auto_version(gid) or ""
        if not (df.loc[mask, "Round"] != "").any():
            df.loc[mask, "Round"] = str(current_round()["round"])
        for name, action in actions.items():
            row = mask & (df["Tides"] == name)
            if not row.any():
                return None, f"station {name} is not reviewed in group {gid}"
            df.loc[row, ["Action", "Updated"]] = [action, stamp]
        current = dict(zip(df.loc[mask, "Tides"], df.loc[mask, "Action"]))
        df.loc[mask, "ActionNeeded"] = needed if needed is not None else action_needed(current, auto_suggestions(gid),
                                                                                        dict(zip(df.loc[mask, "Tides"], df.loc[mask, "AutoAction"])))
        save_review(df)
    return df, None


@app.post("/api/actions")
def set_actions():
    """Body: {"group": gid, "actions": {station: MERGE|KEEP|DROP|SPECIAL|""}}."""
    payload = request.get_json(force=True)
    gid = int(payload["group"])
    actions = payload.get("actions") or {}
    if any(a not in ACTIONS and a != "" for a in actions.values()):
        return jsonify({"error": "invalid action"}), 400
    df, error = _apply(gid, actions)
    if error:
        return jsonify({"error": error}), 400
    return _response(df, gid)


@app.post("/api/good")
def mark_good():
    """Accept the automated outcome for every station: ActionNeeded = False.
    Returns the next group so the page can move on."""
    gid = int(request.get_json(force=True)["group"])
    data = c.read_group(gid)
    if data is None:
        abort(404)
    suggestions = auto_suggestions(gid)
    names = [s["name"] for s in data["stations"]]
    if not all(n in suggestions for n in names):
        return jsonify({"error": "the automated method has no outcome for every station in this group"}), 400
    df, error = _apply(gid, {n: suggestions[n] for n in names}, needed="False")
    if error:
        return jsonify({"error": error}), 400
    ids = [e["group"] for e in load_index()]
    pos = ids.index(gid) if gid in ids else -1
    return jsonify({"status": "ok", "next": ids[pos + 1] if 0 <= pos < len(ids) - 1 else None})


@app.post("/api/rounds")
def start_round():
    """Start the next review round; groups reviewed from now on count towards it."""
    with _write_lock:
        rounds = load_rounds()
        n = rounds[-1]["round"] + 1
        rounds.append({"round": n, "label": f"Round {n}", "started": datetime.now().strftime("%Y-%m-%d %H:%M")})
        save_rounds(rounds)
    return jsonify({"status": "ok", "round": n})


@app.get("/api/rounds")
def rounds_api():
    return jsonify(round_stats())


@app.post("/api/note")
def set_note():
    payload = request.get_json(force=True)
    gid = int(payload["group"])
    note = str(payload.get("note", ""))
    with _write_lock:
        df = load_review()
        mask = _group_rows(df, gid)
        df.loc[mask, "Note"] = ""
        df.loc[df[mask].index[0], "Note"] = note  # stored once per group
        save_review(df)
    return jsonify({"status": "ok"})


@app.get("/api/group/<int:gid>/window")
def window(gid):
    """Data for a time window.

    Default: real minimum and maximum in each of DETAIL_POINTS / 2 bins.
    raw=1: every observation at its original resolution, refused when the
    window holds more than RAW_POINT_LIMIT observations in total.
    """
    data = c.read_group(gid)
    if data is None:
        abort(404)
    try:
        start, end = pd.Timestamp(request.args["start"]), pd.Timestamp(request.args["end"])
    except (KeyError, ValueError):
        return jsonify({"error": "start and end are required"}), 400
    raw = request.args.get("raw") == "1"
    missing = [s["name"] for s in data["stations"] if not os.path.exists(os.path.join(c.GESLA_DIR, s["name"]))]
    if missing:  # e.g. reviewing with the review-data package only
        return jsonify({"error": "The GESLA-4.1 station files are not available on this computer, so only the "
                                 "overview resolution can be shown (zoom still works on it)."}), 404
    series = {s["name"]: _window(full_series(os.path.join(c.GESLA_DIR, s["name"])), start, end)
              for s in data["stations"]}
    autos = {}
    result = auto_results().get(gid) or {"clusters": []}
    for cl in result["clusters"]:
        if cl.get("singleton"):
            continue
        path = auto_output_path(gid, cl["out_name"])
        if os.path.exists(path):
            autos[cl["out_name"]] = _window(full_series(path), start, end)
    if raw:
        total = sum(len(s) for s in series.values()) * 2 + sum(len(s) for s in autos.values())
        if total > RAW_POINT_LIMIT:
            return jsonify({"error": f"This window holds about {total:,} observations; zoom in to fewer than "
                                     f"{RAW_POINT_LIMIT:,} to see the raw data."}), 400
        convert = c.raw_plot
    else:
        edges = c.bin_edges(start, end, c.DETAIL_POINTS)
        convert = lambda s: c.to_plot(s, edges)  # noqa: E731
    out = {"stations": [], "residuals": [], "auto": [], "raw": raw}
    for name, s in series.items():
        out["stations"].append({"name": name, **convert(s)})
    primary = series.get(data["primary"])
    if primary is not None:
        for name, s in series.items():
            if name != data["primary"]:
                out["residuals"].append({"name": name, **convert(c.residual(primary, s))})
    for name, s in autos.items():
        out["auto"].append({"name": name, **convert(s)})
    return jsonify(out)


if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", "5051")), threaded=True)
