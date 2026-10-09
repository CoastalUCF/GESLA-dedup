"""
Augments the review app's per-group cache (review_app/cache/groups/<gid>.json)
with the AUTO-merged series produced by build_auto_duplicates.py, so the
manual-review group page can plot the automated pipeline's output alongside
the original candidate-duplicate stations for direct visual comparison.

Cheap and idempotent: for each group that build_auto_duplicates.py has
already finished (duplicates_auto/results_cache/<gid>.json exists), reads
that group's AUTO output file(s) -- a 2km candidate group can split into
several name-similarity clusters, each with its own tagged output, plus
any stations left standalone because they're a different physical site --
decimates each one against the SAME shared time bins prepare_data.py used
for that group's other traces (stored as bin_start/bin_end in the group
cache), and injects an "auto" (list of merged-cluster entries) and
"auto_leave_as_is" (list of station names left standalone) key into the
existing group cache. Using the same bins is what makes an AUTO line
visually coincide with its source station wherever it's just copying that
station verbatim, instead of two independently-decimated traces drifting
apart. Groups already augmented are skipped unless --force is passed, so
this can be re-run periodically while the AUTO batch is still in progress
to pick up newly finished groups.

Usage:
  py add_auto_trace.py            # augment all groups with a finished AUTO result
  py add_auto_trace.py --force    # re-augment even already-done ones
"""

import json
import os
import sys

import numpy as np
import pandas as pd

from prepare_data import make_bin_edges, decimate_envelope, to_json_with_breaks

# Data folder (GESLA4.1, old/filtering/Files, duplicates_auto); paths are relative to it.
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))
AUTO_ROOT = os.path.join(GESLA_ROOT, "duplicates_auto")
AUTO_STATIONS_DIR = os.path.join(AUTO_ROOT, "stations")
AUTO_RESULTS_CACHE = os.path.join(AUTO_ROOT, "results_cache")

REVIEW_GROUPS_DIR = os.path.join(os.path.dirname(__file__), "cache", "groups")

HEADER_LINES = 41


def load_auto_series(out_name):
    path = os.path.join(AUTO_STATIONS_DIR, out_name)
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for _ in range(HEADER_LINES):
            next(f)
        df = pd.read_csv(
            f, sep=r"\s+", header=None, usecols=[0, 1, 2, 4],
            names=["date", "time", "sl", "use"],
            dtype={"date": str, "time": str, "sl": float, "use": np.int8},
            engine="c",
        )
    dt = pd.to_datetime(df["date"] + " " + df["time"], format="%Y/%m/%d %H:%M:%S")
    s = pd.Series(df["sl"].to_numpy(), index=dt)
    s = s[df["use"].to_numpy() == 1]
    return s[~s.index.duplicated(keep="first")].sort_index()


def series_to_json(s, edges):
    s = s.dropna()
    s = decimate_envelope(s, edges)
    times, values = to_json_with_breaks(s, edges)
    return {"times": times, "values": values}


def main():
    force = "--force" in sys.argv

    if not os.path.isdir(AUTO_RESULTS_CACHE):
        print("No AUTO results yet -- run build_auto_duplicates.py first.")
        return

    auto_gids = sorted(int(f[:-5]) for f in os.listdir(AUTO_RESULTS_CACHE) if f.endswith(".json"))
    print(f"{len(auto_gids)} groups have AUTO results", flush=True)

    n_done = n_skipped = n_missing_review_cache = 0

    for gid in auto_gids:
        review_path = os.path.join(REVIEW_GROUPS_DIR, f"{gid}.json")
        if not os.path.exists(review_path):
            n_missing_review_cache += 1
            continue

        with open(review_path, "r", encoding="utf-8") as f:
            group_data = json.load(f)

        if "auto" in group_data and not force:
            n_skipped += 1
            continue

        with open(os.path.join(AUTO_RESULTS_CACHE, f"{gid}.json"), "r", encoding="utf-8") as f:
            auto_result = json.load(f)

        if "bin_start" in group_data and "bin_end" in group_data:
            edges = make_bin_edges(group_data["bin_start"], group_data["bin_end"])
        else:
            edges = None  # computed per-cluster below if needed (older cache entries)

        auto_entries = []
        leave_as_is = []
        failed = False
        for cluster in auto_result["clusters"]:
            if cluster.get("singleton"):
                leave_as_is.append(cluster["station"])
                continue

            out_name = cluster["out_name"]
            try:
                series = load_auto_series(out_name)
            except Exception as e:
                print(f"  Group {gid}: FAILED to load {out_name}: {e}", flush=True)
                failed = True
                continue

            cluster_edges = edges if edges is not None else make_bin_edges(series.index.min(), series.index.max())
            entry = series_to_json(series, cluster_edges)
            entry.update({
                "name": out_name,
                "decision": cluster["decision"],
                "confidence": cluster["confidence"],
                "primary_name": cluster["primary_name"],
            })
            auto_entries.append(entry)

        if failed and not auto_entries and not leave_as_is:
            continue

        group_data["auto"] = auto_entries
        group_data["auto_leave_as_is"] = leave_as_is

        with open(review_path, "w", encoding="utf-8") as f:
            json.dump(group_data, f)
        n_done += 1

        if n_done % 50 == 0:
            print(f"  augmented {n_done} groups so far...", flush=True)

    print(f"\naugmented={n_done} already_done={n_skipped} "
          f"missing_review_cache={n_missing_review_cache}")


if __name__ == "__main__":
    main()
