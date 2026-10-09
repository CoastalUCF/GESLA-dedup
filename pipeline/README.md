# Automated pipeline, version 2

`build_auto_duplicates_v2.py` decides, for every candidate group, which
stations are the same gauge and writes one merged record per gauge. The rules,
the reviewed cases behind each rule, the handling of reviewed groups and the
individual fixes are described in `docs/04_pipeline_v2.md`; the output files
in `docs/07_outputs.md`.

```text
python build_auto_duplicates_v2.py 1029    # all reviewed groups (about 60 minutes)
python build_auto_duplicates_v2.py 300     # only the first 300 groups of the review list
```

Inputs: the station files (`GESLA4.1/` in the data folder), the screening and
review decisions in `review_app/data/`, and version 1's results
(`duplicates_auto/results_cache/`). It imports version 1's file handling from
`pipeline_v1/`. The data folder is the folder that contains the repository, or
`GESLA_ROOT` if set.

Output: `deduplicated_auto_v2/` in the data folder. The output folder is synced
by OneDrive in the original setup; clear `stations/` and `results_cache/` and
check they are empty before a full rerun, so no file from an older run is left.
Restart the review app afterwards so it reads the new results.
