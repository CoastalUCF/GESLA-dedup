"""
Build the final deduplicated GESLA-4.1 dataset (GESLA_dedup).

Every one of the 6,682 GESLA-4.1 station files is accounted for exactly once:

  included unchanged   stations with no candidate duplicate within 2 km, the
                       only clean station of a candidate group, and reviewed
                       stations kept as separate gauges: copied byte for byte;
  <base>_DEDUP         one file per duplicate case: merged records, and records
                       where one station was kept and its duplicates dropped.
                       Data rows are copied byte for byte from the pipeline
                       output; the header is rewritten (name, code, method,
                       quality, and a NOTE stating exactly what was done);
  dropped              duplicates dropped by the review or the pipeline, and
                       candidate stations screened out for possible quality or
                       datum issues: not copied, listed with the reason;
  pending review       stations of groups not yet reviewed: not copied, listed.

Inputs (data folder = GESLA_ROOT, the folder that contains the repository):
  GESLA4.1/, deduplicated_auto_v2/ (run build_auto_duplicates_v2.py first),
  duplicates_auto/results_cache/, and review_app/data/ in the repository.

Output (default C:\\GESLA_dedup, or --out):
  stations/            the dataset (GESLA format)
  station_map.csv      every GESLA-4.1 station: what happened to it and why
  dataset_files.csv    every file in stations/: type, group, stations used, review
  GESLA_dedup_metadata.csv   every file in stations/: the GESLA header fields, one row per file
  dropped_stations.csv, pending_review.csv
  verification.txt     the checks run after building
  README.md            description of the dataset

Usage:  python build_gesla_dedup.py [--out C:\\GESLA_dedup]             first build (empty folder)
        python build_gesla_dedup.py --replace [--out C:\\GESLA_dedup]   rebuild after new review decisions;
            the old build is removed first (only if it is a GESLA_dedup build) and every station whose
            outcome changed is listed in changes_since_previous_build.csv
"""
import argparse
import json
import os
import re
import shutil
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
GESLA_ROOT = os.environ.get("GESLA_ROOT", os.path.abspath(os.path.join(REPO, "..")))
GESLA_DIR = os.path.join(GESLA_ROOT, "GESLA4.1")
AUTO_V2 = os.path.join(GESLA_ROOT, "deduplicated_auto_v2")
V1_RESULTS = os.path.join(GESLA_ROOT, "duplicates_auto", "results_cache")
REVIEW_DIR = os.path.join(REPO, "review_app", "data")
HEADER_LINES = 41
GOOD = "No obvious issues"

RANK = {1: "UHSLC research quality", 2: "UHSLC fast delivery", 3: "original provider",
        4: "aggregator copy (BODC, GLOSS, ESEAS)", 5: "CMEMS copy"}
DROP_REASON = {
    "UNUSED": "every day it covers is already covered by a higher-ranked station",
    "DATUM_MISMATCH_DROPPED": "level differs from the reference beyond the allowed limit (different datum)",
    "EXCLUDED_LOW_QUALITY_TIER": "aggregator copy while a station from the original provider is available",
    "NOT_ADJACENT_NO_OVERLAP": "no overlap with the kept record and more than 8 years apart; the longer record was kept",
    "REDISTRIBUTED_COPY": "identical copy of the base record from another provider",
    "SAME_SITE_OTHER_SENSOR": "second sensor of the same provider at the same site",
    "REVIEWER_DROPPED": "dropped by the reviewer",
    "NO_VALID_DATA": "no usable observations",
}
METHOD = ("GESLA-4.1 deduplication workflow (expert reviewed): stations within 2 km judged to be the same gauge are "
          "combined by tagging: the top-ranked station (UHSLC research quality, UHSLC fast delivery, original provider, "
          "aggregator, CMEMS; then finer sampling; then longer record) is kept verbatim and the others only fill the "
          "calendar days it does not cover, with their own raw rows unmodified (no resampling, interpolation or shifting). "
          "Each decision was reviewed by an expert. See NOTE for this file.")


def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def level_text(a):
    off, basis = a.get("offset"), a.get("basis") or ""
    if off is None:
        return ""
    how = "median over overlapping data" if basis == "overlap" else "comparison of record means"
    corr = f", r = {a['corr']:.3f}" if a.get("corr") is not None else ""
    n = f", {a['n_overlap']:,} matched observations" if basis == "overlap" and a.get("n_overlap") else ""
    if abs(off) < 0.0005:
        return f"same level as the base record ({how}{n}{corr})"
    return f"{abs(off):.3f} m {'lower' if off > 0 else 'higher'} than the reference ({how}{n}{corr})"


def periods(cluster, name):
    return [f"{s[:10]} to {e[:10]}" for n, s, e in cluster["segments"] if n == name]


def dedup_note(gid, cluster, review, screened_in_group, outcome):
    """Single-line NOTE for a _DEDUP file."""
    audit = cluster["audit"]
    roles = {n: a["role"] for n, a in audit.items()}
    used = [n for n in cluster["priority"] if roles.get(n) in ("PRIMARY", "CONTRIBUTOR")]
    merged = len(used) > 1
    parts = [f"GESLA-4.1 deduplication, candidate group {gid}."]
    parts.append(f"Outcome: {'MERGED record from ' + str(len(used)) + ' stations' if merged else 'ONE STATION KEPT, its duplicates dropped'}.")
    if review["status"] == "approved":
        parts.append(f"Review: automated result accepted by the reviewer in round {review['round']} "
                     f"(pipeline {review['version']}).")
    elif review["status"] == "corrected":
        parts.append(f"Review: corrected by the reviewer in round {review['round']}; this record follows the "
                     f"reviewer's decisions (individual fix).")
    if outcome.startswith("INDIVIDUAL FIX: approved outcome rebuilt"):
        parts.append("Rebuilt without the data of stations excluded by the quality screening.")
    if review["note"]:
        parts.append(f"Reviewer note: \"{clean(review['note'])}\".")
    tiers, res = cluster.get("tiers", {}), cluster.get("resolutions", {})
    screened_names = {n for n, _ in screened_in_group}
    for name in cluster["priority"]:
        if name in screened_names:
            continue  # listed once below, under the screening
        a = audit.get(name, {})
        role = a.get("role")
        if role == "PRIMARY":
            r = res.get(name)
            sampling = ("" if not r else ", hourly sampling" if r == 3600 else ", daily sampling" if r == 86400
                        else f", {r / 3600:g}-hourly sampling" if r % 3600 == 0 else f", {r / 60:g}-minute sampling")
            parts.append(f"Base record: {name} ({RANK.get(tiers.get(name), 'unknown source')}{sampling}), kept "
                         f"unchanged, data used {', '.join(periods(cluster, name))}.")
        elif role == "CONTRIBUTOR":
            p = periods(cluster, name)
            lv = level_text(a)
            parts.append(f"Gap filler: {name}, its own observations used only where higher-ranked stations had no "
                         f"data, {len(p)} period{'s' if len(p) != 1 else ''}: {', '.join(p)}" + (f"; {lv}" if lv else "") + ".")
        elif role == "REVIEWER_MERGE_NOT_NEEDED":
            parts.append(f"Merged by the reviewer but not needed: {name} (every day already covered).")
        else:
            lv = level_text(a)
            reason = DROP_REASON.get(role, (role or "").lower().replace("_", " "))
            parts.append(f"Dropped: {name} ({reason}" + (f"; {lv}" if lv else "") + ").")
    if screened_in_group:
        parts.append("Not used, screened out for header quality: "
                     + ", ".join(f"{n} ({q})" for n, q in screened_in_group) + ".")
    return "# NOTE " + " ".join(parts) + "\n"


def write_dedup(src, dst, gid, cluster, review, screened_in_group, outcome):
    """Copy a pipeline output with a rewritten header; data rows byte for byte."""
    with open(src, "rb") as f:
        header = [f.readline().decode("utf-8") for _ in range(HEADER_LINES)]
    base_contrib = ""
    for i, line in enumerate(header):
        if line.startswith("# SITE NAME "):
            header[i] = re.sub(r"_AUTO\s*$", "_DEDUP", line.rstrip("\n")) + "\n"
        elif line.startswith("# SITE CODE "):
            header[i] = f"# SITE CODE DEDUP-GROUP-{gid}\n"
        elif line.startswith("# CONTRIBUTOR ") and not line.startswith(("# CONTRIBUTOR WEBSITE", "# CONTRIBUTOR CONTACT")):
            m = re.search(r"source: (.+)$", line.strip())
            base_contrib = m.group(1) if m else ""
            if cluster["primary_name"] not in base_contrib:  # always name the base station
                base_contrib = f"{base_contrib} ({cluster['primary_name']})".strip()
            header[i] = (f"# CONTRIBUTOR GESLA-4.1 deduplication workflow (expert reviewed); base record from: "
                         f"{base_contrib}\n")
        elif line.startswith("# ORGINATOR "):
            header[i] = f"# ORGINATOR {METHOD}\n"
        elif line.startswith("# OVERALL RECORD QUALITY"):
            header[i] = "# OVERALL RECORD QUALITY Deduplicated record built from stations with no obvious issues, expert reviewed\n"
        elif line.startswith("# NOTE "):
            header[i] = dedup_note(gid, cluster, review, screened_in_group, outcome)
    assert len(header) == HEADER_LINES and all(h.startswith("#") for h in header), src
    with open(dst, "wb") as out, open(src, "rb") as f:
        out.write("".join(h.rstrip("\r\n") + "\n" for h in header).encode("utf-8"))
        for _ in range(HEADER_LINES):
            f.readline()
        shutil.copyfileobj(f, out, 1 << 20)  # data rows byte for byte


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\GESLA_dedup")
    ap.add_argument("--replace", action="store_true",
                    help="replace an earlier GESLA_dedup build in --out (its station map is kept to report changes)")
    args = ap.parse_args()
    out_root, out_st = args.out, os.path.join(args.out, "stations")
    previous = None
    if os.path.exists(out_st) and os.listdir(out_st):
        if not args.replace:
            sys.exit(f"{out_st} is not empty. Run again with --replace to rebuild it from scratch "
                     f"(the changes are reported in changes_since_previous_build.csv).")
        readme = os.path.join(out_root, "README.md")
        is_build = (os.path.exists(os.path.join(out_root, "station_map.csv")) and os.path.exists(readme)
                    and open(readme, encoding="utf-8").readline().strip() == "# GESLA_dedup")
        if not is_build:
            sys.exit(f"{out_root} does not look like a GESLA_dedup build; not touching it.")
        previous = pd.read_csv(os.path.join(out_root, "station_map.csv"), dtype=str, keep_default_na=False)
        print(f"replacing the previous build in {out_root} ...", flush=True)
        shutil.rmtree(out_st)
        for name in ("station_map.csv", "dataset_files.csv", "GESLA_dedup_metadata.csv", "dropped_stations.csv", "pending_review.csv",
                     "verification.txt", "README.md", "changes_since_previous_build.csv"):
            if os.path.exists(os.path.join(out_root, name)):
                os.remove(os.path.join(out_root, name))
    os.makedirs(out_st, exist_ok=True)

    scr = pd.read_csv(os.path.join(REVIEW_DIR, "screening_v2.csv"))
    rev = pd.read_csv(os.path.join(REVIEW_DIR, "review_v2.csv"), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    rev["Group"] = rev["Group"].astype(int)
    dec = pd.read_csv(os.path.join(AUTO_V2, "decisions_v2.csv"), dtype=str, keep_default_na=False)
    dec["Group"] = dec["Group"].astype(int)
    comp = pd.read_csv(os.path.join(AUTO_V2, "comparison_v2.csv")).set_index("Group")
    gesla = sorted(os.listdir(GESLA_DIR))

    review = {}
    for gid, s in rev.groupby("Group"):
        decided = (s["Action"] != "").any()
        corrected = any(a and (a == "SPECIAL" or a != x) for a, x in zip(s["Action"], s["AutoAction"]))
        review[gid] = {"status": "not reviewed" if not decided else ("corrected" if corrected else "approved"),
                       "round": next((r for r in s["Round"] if r), ""), "version": next((v for v in s["AutoVersion"] if v), ""),
                       "note": next((n for n in s["Note"] if n.strip()), "")}
    screened_by_group = {g: [(r.Tides, r.Quality) for r in sub.itertuples() if r.Quality != GOOD]
                         for g, sub in scr.groupby("Group")}

    def cluster_for(gid, out_name, source):
        folder = os.path.join(AUTO_V2, "results_cache") if source == "v2" else V1_RESULTS
        with open(os.path.join(folder, f"{gid}.json"), encoding="utf-8") as f:
            return next(c for c in json.load(f)["clusters"] if not c.get("singleton") and c["out_name"] == out_name)

    rows, files = [], []
    candidate = scr.set_index("Tides")
    by_station = dec.set_index("Tides")
    written = {}
    for name in gesla:
        if name not in candidate.index:
            rows.append({"Station": name, "Group": "", "Status": "included unchanged", "FinalFile": name,
                         "Reason": "no other station within 2 km"})
            continue
        c = candidate.loc[name]
        gid = int(c["Group"])
        if not c["Included"]:
            if c["Quality"] != GOOD:
                rows.append({"Station": name, "Group": gid, "Status": "dropped", "FinalFile": "",
                             "Reason": f"screened out: header quality '{c['Quality']}'"})
            else:
                rows.append({"Station": name, "Group": gid, "Status": "included unchanged", "FinalFile": name,
                             "Reason": "only station of its candidate group with no obvious issues"})
            continue
        d = by_station.loc[name]
        rv = review[gid]
        outcome = comp.loc[gid, "Outcome"]
        base = {"Station": name, "Group": gid, "ReviewStatus": rv["status"], "Round": rv["round"],
                "ReviewerNote": clean(rv["note"]), "PipelineOutcome": outcome}
        if "pending review" in outcome:
            rows.append({**base, "Status": "pending review", "FinalFile": "", "Reason": "group not reviewed yet"})
            continue
        action, out_file, folder = d["FinalAction"], d["OutputFile"], d["Folder"]
        if action == "DROP":
            cl_reason = ""
            for src_name in set(dec.loc[(dec.Group == gid) & (dec.Folder == "deduplicated_auto_v2/stations"), "OutputFile"]):
                cl = cluster_for(gid, src_name, d["Source"])
                if name in cl["audit"]:
                    cl_reason = DROP_REASON.get(cl["audit"][name]["role"], cl["audit"][name]["role"])
            rows.append({**base, "Status": "dropped", "FinalFile": "",
                         "Reason": cl_reason or ("dropped by the reviewer" if rv["status"] == "corrected" else "dropped by the pipeline")})
            continue
        if folder == "deduplicated_auto_v2/stations":
            final = re.sub(r"_AUTO$", "_DEDUP", out_file)
            cl = cluster_for(gid, out_file, d["Source"])
            role = cl["audit"].get(name, {}).get("role")
            if final not in written:
                write_dedup(os.path.join(AUTO_V2, "stations", out_file), os.path.join(out_st, final), gid, cl, rv,
                            screened_by_group.get(gid, []), outcome)
                used = [n for n in cl["priority"] if cl["audit"].get(n, {}).get("role") in ("PRIMARY", "CONTRIBUTOR")]
                written[final] = {"File": final, "Type": "merged record" if len(used) > 1 else "one station kept, duplicates dropped",
                                  "Group": gid, "BaseStation": cl["primary_name"], "StationsUsed": "; ".join(used),
                                  "StationsDropped": "; ".join(n for n in cl["priority"] if n not in used),
                                  "ReviewStatus": rv["status"], "Round": rv["round"], "ReviewerNote": clean(rv["note"]),
                                  "PipelineOutcome": outcome}
            status = {"PRIMARY": "base record of", "CONTRIBUTOR": "gap filler in"}.get(role, "merged into (no data needed)")
            rows.append({**base, "Status": status,
                         "FinalFile": final, "Reason": "", "Role": role})
            continue
        shutil.copy2(os.path.join(GESLA_DIR, name), os.path.join(out_st, name))
        rows.append({**base, "Status": "included unchanged", "FinalFile": name,
                     "Reason": "kept as a separate gauge" + (" (special)" if action == "SPECIAL" else "")})

    # stations with no candidate duplicate and the clean singles of candidate groups
    for r in rows:
        if r["Status"] == "included unchanged" and not os.path.exists(os.path.join(out_st, r["FinalFile"])):
            shutil.copy2(os.path.join(GESLA_DIR, r["Station"]), os.path.join(out_st, r["FinalFile"]))
    for r in rows:
        if r["Status"] == "included unchanged" and r["FinalFile"] not in written:
            written.setdefault(r["FinalFile"], {"File": r["FinalFile"], "Type": "original station file, unchanged",
                                                "Group": r["Group"], "BaseStation": r["Station"],
                                                "StationsUsed": r["Station"], "StationsDropped": "",
                                                "ReviewStatus": r.get("ReviewStatus", ""), "Round": r.get("Round", ""),
                                                "ReviewerNote": r.get("ReviewerNote", ""),
                                                "PipelineOutcome": r.get("PipelineOutcome", r["Reason"])})

    smap = pd.DataFrame(rows)
    smap.to_csv(os.path.join(out_root, "station_map.csv"), index=False)
    pd.DataFrame(written.values()).sort_values("File").to_csv(os.path.join(out_root, "dataset_files.csv"), index=False)
    smap[smap["Status"] == "dropped"].to_csv(os.path.join(out_root, "dropped_stations.csv"), index=False)
    smap[smap["Status"] == "pending review"].to_csv(os.path.join(out_root, "pending_review.csv"), index=False)
    write_readme(out_root, smap, written)
    write_metadata(out_root)
    if previous is not None:
        old = previous.set_index("Station")[["Status", "FinalFile"]]
        new = smap.set_index("Station")[["Status", "FinalFile"]]
        both = old.join(new, lsuffix="_previous", rsuffix="_now", how="outer").fillna("")
        changed = both[(both["Status_previous"] != both["Status_now"]) | (both["FinalFile_previous"] != both["FinalFile_now"])]
        changed.reset_index().to_csv(os.path.join(out_root, "changes_since_previous_build.csv"), index=False)
        print(f"{len(changed)} stations changed since the previous build (changes_since_previous_build.csv)")
    verify(out_root, smap, written)


def write_readme(out_root, smap, written):
    counts = smap["Status"].value_counts()
    types = pd.Series([w["Type"] for w in written.values()]).value_counts()
    text = f"""# GESLA_dedup

Deduplicated version of GESLA-4.1 ({date.today():%Y-%m-%d}): one record per physical tide gauge.
Built by `pipeline/build_gesla_dedup.py` of the gesla-dedup repository from the expert-reviewed
duplicate decisions.

**`stations/` is the complete dataset: use it instead of the GESLA4.1 folder.** It contains every
GESLA-4.1 station that is not a duplicate (original files, unchanged), plus one `_DEDUP` file per
duplicated gauge; the dropped duplicates are already removed. `station_map.csv` says, for each of the
{len(smap):,} GESLA-4.1 stations, which file of `stations/` holds it, or why it was left out.

## Contents

| Item | Content |
| --- | --- |
| `stations/` | {len(written):,} station files, GESLA format (41-line header, then date, time, sea level, QC flag, use flag) |
| `station_map.csv` | every one of the {len(smap):,} GESLA-4.1 stations: what happened to it, the file it is in, and why |
| `dataset_files.csv` | every file in `stations/`: type, candidate group, stations used and dropped, review status, reviewer note |
| `GESLA_dedup_metadata.csv` | metadata of every file in `stations/`: file name and the GESLA header fields (site, code, country, contributor, coordinates, period, datum, quality...) |
| `dropped_stations.csv` | stations left out, with the reason |
| `pending_review.csv` | stations of groups not reviewed yet (left out until reviewed) |
| `verification.txt` | checks run after building |

## Files in `stations/`

| Type | Files |
| --- | --- |
""" + "".join(f"| {k} | {v:,} |\n" for k, v in types.items()) + """
- **Original files** are copied unchanged from GESLA-4.1 (same name and content).
- **`<station>_DEDUP` files** stand for one gauge whose duplicates were combined or dropped. The data
  rows are the contributing stations' own rows, unmodified, for the periods each one covers. The
  header `NOTE` states the outcome, the review (accepted or corrected, round, reviewer note), the base
  record and its period, every gap filler with all its periods and its level difference, and every
  dropped station with the reason. `SITE CODE` is `DEDUP-GROUP-<candidate group>`.

## GESLA-4.1 stations by outcome

| Outcome | Stations |
| --- | --- |
""" + "".join(f"| {k} | {v:,} |\n" for k, v in counts.items()) + """
Dropped stations are duplicates removed by the review or the pipeline, and stations of candidate
groups screened out because their header flags possible quality-control or datum issues.

Please cite GESLA as described at https://gesla.org.
"""
    open(os.path.join(out_root, "README.md"), "w", encoding="utf-8").write(text)


def verify(out_root, smap, written):
    lines, ok = [], True

    def check(cond, text):
        nonlocal ok
        ok &= bool(cond)
        lines.append(("PASS  " if cond else "FAIL  ") + text)

    out_st = os.path.join(out_root, "stations")
    present = set(os.listdir(out_st))
    gesla = set(os.listdir(GESLA_DIR))
    check(len(smap) == len(gesla) and smap["Station"].is_unique and set(smap["Station"]) == gesla,
          f"every GESLA-4.1 station accounted for exactly once ({len(smap)} of {len(gesla)})")
    check(present == set(written), f"files in stations/ equal the dataset table ({len(present)} files)")
    removed = set(smap.loc[smap["Status"].isin(["dropped", "pending review"]), "Station"])
    check(not (removed & present), f"no dropped or pending station file in the dataset ({len(removed)} stations left out)")
    merged_members = set(smap.loc[smap["Status"].isin(["base record of", "gap filler in", "merged into (no data needed)"]), "Station"])
    check(not (merged_members & present), "no station used in a _DEDUP file is also present as its original file")
    bad_hdr = bad_body = 0
    for f in present:
        p = os.path.join(out_st, f)
        with open(p, encoding="utf-8", errors="replace") as h:
            hdr = [h.readline() for _ in range(HEADER_LINES)]
        if not all(x.startswith("#") for x in hdr) or not hdr[-1].startswith("#"):
            bad_hdr += 1
        if f.endswith("_DEDUP"):
            src = os.path.join(AUTO_V2, "stations", f[:-len("_DEDUP")] + "_AUTO")
            if _body(src) != _body(p):
                bad_body += 1
        else:
            if os.path.getsize(p) != os.path.getsize(os.path.join(GESLA_DIR, f)):
                bad_body += 1
    check(bad_hdr == 0, f"every file has a {HEADER_LINES}-line header ({bad_hdr} bad)")
    check(bad_body == 0, f"data rows identical to their source for every file ({bad_body} differ)")
    counts = smap["Status"].value_counts().to_dict()
    lines += ["", "GESLA-4.1 stations by outcome:"] + [f"  {k}: {v}" for k, v in sorted(counts.items())]
    types = pd.Series([w["Type"] for w in written.values()]).value_counts().to_dict()
    lines += ["", "files in the dataset by type:"] + [f"  {k}: {v}" for k, v in sorted(types.items())]
    lines.insert(0, f"GESLA_dedup verification, {date.today():%Y-%m-%d}: {'ALL CHECKS PASSED' if ok else 'SOME CHECKS FAILED'}")
    open(os.path.join(out_root, "verification.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    if not ok:
        sys.exit(1)


HEADER_FIELDS = ["SITE NAME", "SITE CODE", "COUNTRY", "CONTRIBUTOR", "CONTRIBUTOR WEBSITE", "CONTRIBUTOR CONTACT",
                 "ORGINATOR", "ORIGINATOR WEBSITE", "ORIGINATOR CONTACT", "LATITUDE", "LONGITUDE", "COORDINATE SYSTEM",
                 "START DATE/TIME", "END DATE/TIME", "NUMBER OF YEARS", "TIME ZONE HOURS", "DATUM INFORMATION",
                 "INSTRUMENT", "PRECISION", "NULL VALUE", "GAUGE TYPE", "OVERALL RECORD QUALITY"]


def write_metadata(out_root):
    """GESLA_dedup_metadata.csv: one row per file in stations/, the header fields of the GESLA format."""
    out_st = os.path.join(out_root, "stations")
    by_length = sorted(HEADER_FIELDS, key=len, reverse=True)  # "CONTRIBUTOR WEBSITE" before "CONTRIBUTOR"
    rows = []
    for f in sorted(os.listdir(out_st)):
        row = {"FILE NAME": f}
        with open(os.path.join(out_st, f), encoding="utf-8", errors="replace") as h:
            for _ in range(HEADER_LINES):
                line = h.readline().rstrip("\r\n")[1:].strip()
                key = next((k for k in by_length if line == k or line.startswith(k + " ")), None)
                if key and key not in row:
                    row[key] = line[len(key):].strip()
        rows.append(row)
    pd.DataFrame(rows, columns=["FILE NAME"] + HEADER_FIELDS).to_csv(
        os.path.join(out_root, "GESLA_dedup_metadata.csv"), index=False)
    print(f"wrote GESLA_dedup_metadata.csv ({len(rows)} files)")


def _body(path):
    with open(path, "rb") as f:
        for _ in range(HEADER_LINES):
            f.readline()
        return f.read()


if __name__ == "__main__":
    main()
