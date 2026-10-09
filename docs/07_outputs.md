# 7. Outputs

All outputs of pipeline version 2 are in `deduplicated_auto_v2/` (outside the
repository: data, not code). Version 1's outputs stay in `duplicates_auto/`.

| File | Content |
| --- | --- |
| `stations/<base station>_AUTO` | one file per duplicate case: merged records, and records where one station was kept and the others dropped; GESLA format. Results carried over unchanged from version 1 are copied here too, so this folder holds every output |
| `results_cache/<group>.json` | per-group result: clusters, roles, level checks, periods used |
| `decisions_v2.csv` | final action and file to use for every reviewed station |
| `comparison_v2.csv` | per group: review status, rules versus version 1 and versus the reviewed outcome, outcome written |
| `Duplicates_GESLA4_2km_AUTO_v2.csv` | version 1's annotated candidate table, filled from version 2 where it processed the group |

## Which file to use for a station

`decisions_v2.csv`, one row per reviewed station:

| Column | Meaning |
| --- | --- |
| `Group`, `Tides` | candidate group and station file name |
| `FinalAction` | MERGE, KEEP, DROP or SPECIAL |
| `OutputFile`, `Folder` | for MERGE, and for the station kept when the others of its gauge were dropped: the `_AUTO` file in `deduplicated_auto_v2/stations`; for a station kept as a separate gauge, and for SPECIAL: the original file in `GESLA4.1`; empty for DROP |
| `Source` | `v2` (written by version 2) or `v1` (version 1 result carried over unchanged; its file is copied into `deduplicated_auto_v2/stations`) |
| `ReviewStatus` | `approved` (reviewed, automated result accepted), `corrected`, or `not reviewed` |

A station marked Merge whose partners were all dropped by the reviewer
keeps its own file (FinalAction KEEP; groups 521 and 580).

A deduplicated station list is: every KEEP or SPECIAL original file, plus every
distinct MERGE output file, plus all GESLA-4.1 stations that were never in a
candidate group or were screened out.

## Merged station files

Standard GESLA format: 41 header lines, then
`date time sea_level qc_flag use_flag`. The rows are the contributing stations'
own rows, unmodified, for the periods each one covers. Header fields:

- `SITE NAME` base station name + `_AUTO`; `SITE CODE` `AUTO-GROUP-<group>`.
- `CONTRIBUTOR` the pipeline and the base station's contributor.
- `ORIGINATOR` the method summary.
- `LATITUDE`, `LONGITUDE` from the base station.
- `OVERALL RECORD QUALITY` "Tagged by GESLA4-AUTO-DEDUP v2 from stations with
  no obvious issues".
- `NOTE` one line stating exactly what was done, for example:

```text
# NOTE Duplicate review v2, candidate group 37. Automated result (v2 rules): MERGE, confidence HIGH.

andenes-800a-nor-uhslc_rq: base record, kept unchanged; data used 1991-10-09 to 2018-12-31.
andenes-800-nor-uhslc_fd: gap filler, its own observations used only where higher-ranked stations had none;
data used 2019-01-01 to 2026-04-30; same level as the reference (median over overlapping data, r = 1.000).
andenes-anx-nor-nhs: dropped, level differs beyond the allowed limit ...; level 0.622 m lower than the reference ...
andenestg-and-nor-cmems: dropped, aggregator copy while an original provider is available.
```

(The note is a single line in the file; it is wrapped here for reading.) Every
period used from every station is listed with its dates. Individual fixes say
so at the start of the note.

## Per-group results

`results_cache/<group>.json` has the same layout as version 1: a list of
clusters. A merged cluster lists `priority` (rank order), `tiers`,
`resolutions`, `segments` (station, start, end of every period used), and per
station `audit` (role, level offset, correlation, number of matched samples,
basis of the comparison). A single station is
`{"singleton": true, "station": ..., "action": KEEP|DROP|SPECIAL}`.

Roles: PRIMARY, CONTRIBUTOR, UNUSED, DATUM_MISMATCH_DROPPED,
EXCLUDED_LOW_QUALITY_TIER, NOT_ADJACENT_NO_OVERLAP, REDISTRIBUTED_COPY,
SAME_SITE_OTHER_SENSOR, REVIEWER_MERGE_NOT_NEEDED.

Level offsets are "reference minus station": a positive value means the
station sits lower than the reference.
