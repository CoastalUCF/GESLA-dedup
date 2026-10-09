"""
Local review app for GESLA4 candidate duplicate groups.

Shows, one group per page: an overlay of each station's time series with
per-station residuals (vs. the group's "primary" station) on the same
axis, a location map with an OpenStreetMap background, and station
metadata. Buttons let you record the reviewed action (MERGE / DROP /
LEAVE_AS_IS) plus a free-text annotation, written back into "Flag" and
"Note" columns in Duplicates_GESLA4_2km.csv immediately.

Scales to the full ~1262 candidate-duplicate groups: group time-series
data is lazy-loaded per group from review_app/cache/groups/<gid>.json
(built by prepare_data.py) rather than held entirely in memory, and the
index page reads review_app/cache/index.json, which prepare_data.py
updates incrementally, so already-cached groups are reviewable while a
long build is still running for the rest.

Run:  py app.py
Then open http://127.0.0.1:5050 in a browser.
"""

import json
import os
from functools import lru_cache

import pandas as pd
from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

# Data folder (GESLA4.1, old/filtering/Files, duplicates_auto); paths are relative to it.
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
FILES_DIR = os.path.join(GESLA_ROOT, "old", "filtering", "Files")
DUPLICATES_CSV = os.path.join(FILES_DIR, "Duplicates_GESLA4_2km.csv")
CACHE_DIR = os.path.join(os.path.dirname(__file__), "cache")
GROUPS_DIR = os.path.join(CACHE_DIR, "groups")
INDEX_FILE = os.path.join(CACHE_DIR, "index.json")
AUTO_RESULTS_CACHE = os.path.join(GESLA_ROOT, "duplicates_auto", "results_cache")

FLAG_VALUES = {"MERGE", "DROP", "LEAVE_AS_IS"}

app = Flask(__name__)


def load_index():
    """Fresh read each time -- prepare_data.py updates this file
    incrementally while a full build is still running."""
    if not os.path.exists(INDEX_FILE):
        return []
    with open(INDEX_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=300)
def load_group_data(gid):
    path = os.path.join(GROUPS_DIR, f"{gid}.json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_duplicates():
    df = pd.read_csv(DUPLICATES_CSV)
    if "Flag" not in df.columns:
        df["Flag"] = ""
    if "Note" not in df.columns:
        df["Note"] = ""
    df["Flag"] = df["Flag"].fillna("")
    df["Note"] = df["Note"].fillna("")
    return df


def auto_summaries():
    """Fresh read each time -- build_auto_duplicates.py may still be
    running. A group can now contain several name-similarity clusters
    (independent merges) plus stations left standalone as different
    physical sites, so this collapses that into one summary badge."""
    out = {}
    if not os.path.isdir(AUTO_RESULTS_CACHE):
        return out
    for fname in os.listdir(AUTO_RESULTS_CACHE):
        if not fname.endswith(".json"):
            continue
        gid = int(fname[:-5])
        try:
            with open(os.path.join(AUTO_RESULTS_CACHE, fname), "r", encoding="utf-8") as f:
                r = json.load(f)
            clusters = r.get("clusters", [])
            merges = [c for c in clusters if not c.get("singleton")]
            if not merges:
                out[gid] = {"decision": "LEAVE_AS_IS", "confidence": "N/A"}
            elif len(merges) == 1 and len(merges) == len(clusters):
                out[gid] = {"decision": merges[0]["decision"], "confidence": merges[0]["confidence"]}
            else:
                confs = [c["confidence"] for c in merges]
                conf = "HIGH" if all(c == "HIGH" for c in confs) else "LOW"
                out[gid] = {"decision": "MIXED", "confidence": conf}
        except Exception:
            continue
    return out


def flags_and_notes():
    """One pass over the duplicates table -> {gid: flag}, {gid: note}."""
    df = load_duplicates()
    df = df.dropna(subset=["Group"]).copy()
    df["Group"] = df["Group"].astype(int)
    flags, notes = {}, {}
    for gid, sub in df.groupby("Group"):
        fvals = set(v for v in sub["Flag"] if v)
        flags[gid] = sorted(fvals)[0] if len(fvals) == 1 else ("" if not fvals else "MIXED")
        nvals = [v for v in sub["Note"] if v]
        notes[gid] = nvals[0] if nvals else ""
    return flags, notes


@app.route("/")
def index():
    entries = load_index()
    if not entries:
        return "No groups cached yet -- run prepare_data.py first.", 404
    flags, notes = flags_and_notes()
    auto = auto_summaries()

    reviewed = sum(1 for e in entries if flags.get(e["group"]))
    auto_done = sum(1 for e in entries if e["group"] in auto)
    rows = []
    for e in entries:
        gid = e["group"]
        a = auto.get(gid)
        rows.append({
            "group": gid,
            "stations": e["stations"],
            "primary": e["primary"],
            "n_stations": e["n_stations"],
            "flag": flags.get(gid, ""),
            "note": notes.get(gid, ""),
            "auto_decision": a["decision"] if a else "",
            "auto_confidence": a["confidence"] if a else "",
        })

    return render_template(
        "index.html",
        rows=rows,
        total=len(entries),
        reviewed=reviewed,
        auto_done=auto_done,
    )


@app.route("/group/<int:gid>")
def group_page(gid):
    entries = load_index()
    group_ids = [e["group"] for e in entries]
    if gid not in group_ids:
        abort(404, f"Group {gid} not cached yet (or does not exist)")

    data = load_group_data(gid)
    if data is None:
        abort(404, f"Group {gid} has no cached data file")

    flags, notes = flags_and_notes()
    idx = group_ids.index(gid)
    prev_gid = group_ids[idx - 1] if idx > 0 else None
    next_gid = group_ids[idx + 1] if idx < len(group_ids) - 1 else None

    return render_template(
        "group.html",
        gid=gid,
        idx=idx + 1,
        total=len(group_ids),
        flag=flags.get(gid, ""),
        note=notes.get(gid, ""),
        prev_gid=prev_gid,
        next_gid=next_gid,
        data=data,
    )


@app.route("/api/flag", methods=["POST"])
def set_flag():
    payload = request.get_json(force=True)
    gid = int(payload["group"])
    flag = payload["flag"]
    if flag not in FLAG_VALUES:
        return jsonify({"error": "invalid flag"}), 400

    df = load_duplicates()
    mask = df["Group"] == gid
    if not mask.any():
        return jsonify({"error": "group not found"}), 404
    df.loc[mask, "Flag"] = flag
    df.to_csv(DUPLICATES_CSV, index=False)
    return jsonify({"status": "ok", "group": gid, "flag": flag})


@app.route("/api/note", methods=["POST"])
def set_note():
    payload = request.get_json(force=True)
    gid = int(payload["group"])
    note = str(payload.get("note", ""))

    df = load_duplicates()
    mask = df["Group"] == gid
    if not mask.any():
        return jsonify({"error": "group not found"}), 404
    # store the note once, on the group's first row, so it doesn't get
    # duplicated across every station row in the block
    df.loc[mask, "Note"] = ""
    first_idx = df[mask].index[0]
    df.loc[first_idx, "Note"] = note
    df.to_csv(DUPLICATES_CSV, index=False)
    return jsonify({"status": "ok", "group": gid, "note": note})


if __name__ == "__main__":
    app.run(debug=True, port=5050)
