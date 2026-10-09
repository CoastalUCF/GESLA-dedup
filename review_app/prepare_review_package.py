"""
Build the review-data package: everything the review app needs to show every
group on another computer (for example a Mac), without the GESLA-4.1 station
files (about 59 GB) or the pipeline's output files (about 13 GB).

The zip is unpacked into the repository folder and adds:

  review_app/cache/                      plot data per group; for groups processed by pipeline
                                         version 2 the plotted automated output is precomputed
  review_data/duplicates_auto/results_cache/        pipeline version 1 results
  review_data/deduplicated_auto_v2/results_cache/   pipeline version 2 results (+ decision tables)
  review_data/old/filtering/Files/Duplicates_GESLA4_2km.csv   version 1 review flags

The app finds review_data/ automatically. Without the station files, zooming
uses the overview data only (the "Raw data" view is not available).

Usage (on the computer that has all the data):
  python prepare_review_package.py [output.zip]
"""
import gzip
import json
import os
import shutil
import sys
import zipfile

import common as c
import app

REPO = os.path.abspath(os.path.join(c.APP_DIR, ".."))


def main():
    out_zip = sys.argv[1] if len(sys.argv) > 1 else os.path.join(c.GESLA_ROOT, "export", "gesla-dedup-review-data.zip")
    if os.path.isdir(os.path.join(REPO, "review_data")):
        sys.exit("Run this on the computer with the full data, not from an unpacked review-data package.")
    os.makedirs(os.path.dirname(out_zip), exist_ok=True)
    index = json.load(open(c.INDEX_FILE, encoding="utf-8"))
    n_v2 = 0
    with zipfile.ZipFile(out_zip + ".tmp", "w", compression=zipfile.ZIP_STORED) as z:
        z.write(c.INDEX_FILE, "review_app/cache/index.json")
        for i, entry in enumerate(index, 1):
            gid = entry["group"]
            data = c.read_group(gid)
            if app.auto_version(gid) == "v2":
                data["auto_v2"] = app.auto_traces(gid)  # plotted output of version 2, so no station files needed
                n_v2 += 1
            blob = gzip.compress(json.dumps(data).encode("utf-8"))
            z.writestr(f"review_app/cache/groups/{gid}.json.gz", blob)  # already compressed
            if i % 100 == 0:
                print(f"  {i}/{len(index)} groups", flush=True)
        for folder, arc in [(c.AUTO_RESULTS_CACHE, "review_data/duplicates_auto/results_cache"),
                            (c.AUTO_V2_RESULTS_CACHE, "review_data/deduplicated_auto_v2/results_cache")]:
            for name in sorted(os.listdir(folder)):
                if name.endswith(".json"):
                    z.write(os.path.join(folder, name), f"{arc}/{name}", compress_type=zipfile.ZIP_DEFLATED)
        for name in ("decisions_v2.csv", "comparison_v2.csv"):
            z.write(os.path.join(c.AUTO_V2_ROOT, name), f"review_data/deduplicated_auto_v2/{name}",
                    compress_type=zipfile.ZIP_DEFLATED)
        z.write(c.DUPLICATES_CSV, "review_data/old/filtering/Files/Duplicates_GESLA4_2km.csv",
                compress_type=zipfile.ZIP_DEFLATED)
    shutil.move(out_zip + ".tmp", out_zip)
    print(f"wrote {out_zip} ({os.path.getsize(out_zip) / 1e6:.0f} MB; {len(index)} groups, "
          f"{n_v2} with precomputed version 2 output)")


if __name__ == "__main__":
    main()
