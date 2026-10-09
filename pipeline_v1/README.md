# Automated pipeline, version 1

`build_auto_duplicates.py` is the first automated deduplication pipeline,
described in `docs/03_pipeline_v1.md`. It is kept for reference and because
version 2 (`pipeline/`) imports its file reading, overlap statistics, tagging
and GESLA writer.

Only the hard-coded paths of the original script were replaced by paths
relative to the data folder (`GESLA_ROOT`, by default the folder that contains
this repository); the logic is unchanged.

```text
python build_auto_duplicates.py            # all groups, resume from cache
python build_auto_duplicates.py 30         # first 30 groups
python build_auto_duplicates.py --force    # recompute everything
```

Output: `duplicates_auto/` in the data folder (`stations/`, `results_cache/`,
`Duplicates_GESLA4_2km_AUTO.csv`).
