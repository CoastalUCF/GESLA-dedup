# 3. Automated pipeline, version 1

Code: `pipeline_v1/build_auto_duplicates.py` (a copy of the original, which is
kept unchanged; its output folder is `duplicates_auto/`). Version 2 reuses its
file reading, overlap statistics, day-based tagging and GESLA file writer.

## Method: tagging, not blending

The merged record is built by **tagging**: each station's own raw rows (values,
QC flags and gaps exactly as recorded) are copied for the periods it is chosen
to cover, and the pieces are concatenated in time. Nothing is resampled,
interpolated, shifted or averaged, and each piece keeps its native sampling
interval.

## Steps per candidate group

1. **Name clusters.** Stations are considered the same physical site only if
   their `SITE NAME` strings are similar (difflib ratio of at least 0.5 after
   lower-casing; a name contained in a longer one gets a bonus). Clusters are
   formed by chaining similar pairs (union-find). A one-station cluster is left
   as is.
2. **Ranking** inside a cluster: provider tier (1 UHSLC research quality,
   2 UHSLC fast delivery, 3 original national or regional providers,
   4 aggregators CMEMS, BODC, GLOSS, ESEAS), then finer native sampling
   interval, then longer effective record
   ((last year - first year + 1) x completeness).
3. **Base record.** The top-ranked station is kept verbatim.
4. **Gap filling.** Every other station, in rank order, may add only the
   calendar days that no higher-ranked station covers. Coverage is tracked
   day by day, so a station can fill internal gaps of the base record.
5. **Datum check** before a station is used: with at least 20 matched samples
   (nearest time within 30 minutes) the median difference over the overlap is
   used; without overlap, the difference of the record means. A difference of
   0.20 m or more marks a different datum: the station is dropped, or it
   replaces the base record if its record is longer (the cluster is then
   rebuilt around it). A difference of 10 m or more means two different
   gauges were clustered by mistake; the station is set apart.
6. **Aggregators** (tier 4) are not used at all when a tier 1-3 station exists.
7. **Confidence** HIGH when every gap filler overlaps the base record with a
   median difference under 5 cm and correlation of at least 0.9; LOW otherwise.

## Outcomes

| Decision | Meaning |
| --- | --- |
| MERGE | two or more stations combined into `<base>_AUTO` |
| KEEP_SINGLE | only the base record kept, the others dropped (shown as **Drop** in the review app) |
| LEAVE_AS_IS | stations treated as different gauges |

Per-station roles: PRIMARY (base record), CONTRIBUTOR (gap filler), UNUSED
(fully covered), DATUM_MISMATCH_DROPPED, EXCLUDED_LOW_QUALITY_TIER.

## Thresholds

| Constant | Value |
| --- | --- |
| Name similarity | 0.5 |
| Minimum matched samples for an overlap estimate | 20 |
| Time matching tolerance | 30 minutes |
| Datum mismatch | 0.20 m |
| Different-gauge offset | 10 m |
| HIGH confidence | median difference < 0.05 m and correlation >= 0.9 |

## What the review found (summary)

Round 1 measured 70% of groups correct. The main error sources were: names
contained in longer river-gauge names ("Albany" in "Hudson River at Albany"),
a longer but lower-ranked record replacing a UHSLC base record, and records
decades apart joined because their means happened to agree. See
`docs/06_review_rounds.md`.
