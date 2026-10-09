"""
Build the version 2 review cache: quality screening + per-group plot data.

Screening rule
--------------
A station is reviewed only if its header says OVERALL RECORD QUALITY = "No
obvious issues". Stations with possible quality-control or datum issues are
screened out. A candidate group is reviewed only if at least two stations
survive; otherwise there is no duplicate left to decide on.

Every candidate station, with its quality label and the reason it is or is
not reviewed, is written to data/screening_v2.csv.

Plot data
---------
Version 1's cache (Python/review_app/cache/groups) already holds decimated
time series for every station and residuals against each group's reference
station (the one with the most usable observations). Version 2 reuses those,
keeping only the stations that pass the screening. Where the reference
station itself was screened out, a new reference is chosen among the
remaining stations and the residuals are recomputed from the raw files.

Usage (from this folder, with the Anaconda Python):
  python build_review_v2.py            # build missing groups
  python build_review_v2.py --force    # rebuild everything
"""

import json
import os
import sys
import time

import pandas as pd

import common as c


def load_v1_group(gid):
    path = os.path.join(c.V1_CACHE_GROUPS, f"{gid}.json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def recompute_residuals(group, included):
    """New reference among `included` and fresh residuals against it."""
    series = {}
    for name in included:
        try:
            series[name] = c.load_series(os.path.join(c.GESLA_DIR, name))
        except Exception as exc:  # noqa: BLE001 - report and continue
            print(f"    could not read {name}: {exc}", flush=True)
    if len(series) < 2:
        return None, []
    primary = max(series, key=lambda n: series[n].count())
    edges = c.bin_edges(group["bin_start"], group["bin_end"])
    residuals = []
    for name, s in series.items():
        if name == primary:
            continue
        entry = c.to_plot(c.residual(series[primary], s), edges)
        entry["name"] = name
        residuals.append(entry)
    return primary, residuals


def main():
    force = "--force" in sys.argv
    t0 = time.time()

    dup = pd.read_csv(c.DUPLICATES_CSV).dropna(subset=["Group"])
    dup["Group"] = dup["Group"].astype(int)
    print(f"{len(dup)} candidate stations in {dup['Group'].nunique()} groups; reading quality labels...", flush=True)
    dup["Quality"] = [c.station_quality(n) for n in dup["Tides"]]
    good = dup["Quality"] == c.GOOD_QUALITY
    n_good = good.groupby(dup["Group"]).transform("sum")
    dup["Included"] = good & (n_good >= 2)
    dup["Reason"] = ""
    dup.loc[~good, "Reason"] = "screened out: " + dup.loc[~good, "Quality"].str.lower()
    dup.loc[good & (n_good < 2), "Reason"] = "only station of its group without data issues (no duplicate left)"
    dup.loc[dup["Included"], "Reason"] = "reviewed"

    os.makedirs(c.DATA_DIR, exist_ok=True)
    dup[["Group", "Tides", "Quality", "Included", "Reason", "Record", "Year_init", "Year_end", "lon", "lat"]] \
        .to_csv(c.SCREENING_CSV, index=False)
    groups = [g for g, sub in dup.groupby("Group", sort=False) if sub["Included"].sum() >= 2]
    print(f"screening written to {c.SCREENING_CSV}: {int(dup['Included'].sum())} stations in {len(groups)} groups "
          f"are reviewed", flush=True)

    index, n_built, n_recomputed, n_skipped, n_failed = [], 0, 0, 0, 0
    for i, gid in enumerate(groups, 1):
        sub = dup[dup["Group"] == gid]
        included = sub.loc[sub["Included"], "Tides"].tolist()
        quality = dict(zip(sub["Tides"], sub["Quality"]))

        existing = None if force else c.read_group(gid)
        if existing is not None:
            data = existing
            n_skipped += 1
        else:
            v1 = load_v1_group(gid)
            if v1 is None:
                print(f"  group {gid}: no version 1 cache entry, skipped", flush=True)
                n_failed += 1
                continue
            stations = [s for s in v1["stations"] if s["name"] in included]
            screened = [
                {k: s.get(k) for k in ("name", "site_name", "country", "contributor", "year_init", "year_end",
                                       "completeness", "record", "lon", "lat")}
                for s in v1["stations"] if s["name"] not in included
            ]
            for s in stations + screened:
                s["quality"] = quality.get(s["name"], "")
            primary = v1["primary"]
            recomputed = False
            if primary in included:
                residuals = [r for r in v1["residuals"] if r["name"] in included]
            else:
                primary, residuals = recompute_residuals(v1, [s["name"] for s in stations])
                recomputed = True
                n_recomputed += 1
                if primary is None:
                    print(f"  group {gid}: fewer than two readable stations, skipped", flush=True)
                    n_failed += 1
                    continue
            data = {
                "group": gid,
                "stations": stations,
                "screened_out": screened,
                "residuals": residuals,
                "primary": primary,
                "primary_recomputed": recomputed,
                "bin_start": v1["bin_start"],
                "bin_end": v1["bin_end"],
                "auto": v1.get("auto"),
                "auto_leave_as_is": v1.get("auto_leave_as_is", []),
            }
            c.write_group(gid, data)
            n_built += 1

        index.append({
            "group": gid,
            "stations": [s["name"] for s in data["stations"]],
            "primary": data["primary"],
            "n_stations": len(data["stations"]),
            "n_screened": len(data["screened_out"]),
        })
        if i % 100 == 0 or i == len(groups):
            print(f"  {i}/{len(groups)} groups  built={n_built} (new reference={n_recomputed}) "
                  f"existing={n_skipped} failed={n_failed}  {time.time() - t0:.0f}s", flush=True)

    os.makedirs(c.CACHE_DIR, exist_ok=True)
    with open(c.INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(index, f)
    print(f"done: {len(index)} groups in {c.INDEX_FILE}")


if __name__ == "__main__":
    main()
