# Review app, version 1

The first review app (one decision per group: Merge, Drop, Leave as is),
kept for reference. Its data-preparation scripts are still part of the
workflow:

- `prepare_data.py` reads every station of every candidate group and writes
  decimated time series and residuals per group to `cache/groups/` (min/max
  envelope on shared time bins, so identical series draw identically).
- `add_auto_trace.py` adds version 1's automated output to that cache.

The version 2 review app (`review_app/build_review_v2.py`) builds its own
cache from this one (setting `GESLA_V1_CACHE` points it to a different
location). Paths are relative to the data folder (`GESLA_ROOT`).

```text
python prepare_data.py        # all groups (long: reads every station file)
python add_auto_trace.py
python app.py                 # http://127.0.0.1:5050 (version 1 review, optional)
```
