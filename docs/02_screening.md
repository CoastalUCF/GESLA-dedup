# 2. Candidate groups and quality screening

## Candidate groups (distance)

Candidate duplicates were found from station coordinates only (MATLAB script
`old/filtering/Duplicates.m`, outside this repository). Stations are visited in
catalogue order; each station not yet assigned collects every other unassigned
station within the distance limit (geodesic distance on the WGS84 ellipsoid),
and together they form one candidate group. The table used by the whole
workflow is `Duplicates_GESLA4_2km.csv` (limit 2 km, as its name states; the
archived copy of the script is currently set to 0.5 km).

| Quantity | Value |
| --- | --- |
| GESLA-4.1 station files | 6,682 |
| Stations in candidate groups | 3,119 |
| Candidate groups | 1,262 |

A candidate group is a distance test, not a same-station test: different
gauges on one river, harbour or channel are often within 2 km.

## Quality screening

Every GESLA file header has an `OVERALL RECORD QUALITY` field. Only stations
labelled **No obvious issues** take part in the review and in pipeline
version 2. Stations with possible quality-control or datum problems are left
out: they would otherwise become base records or gap fillers of merged series.

| Header quality | Stations |
| --- | --- |
| No obvious issues | 2,666 |
| Possible quality control issues | 313 |
| Possible datum issues | 74 |
| Possible datum and quality control issues | 66 |

A group is reviewed only if at least two stations with no obvious issues
remain; otherwise there is no duplicate left to decide on.

| Result | Groups | Stations |
| --- | --- | --- |
| Reviewed (two or more stations left) | 1,029 | 2,481 |
| One station left (no duplicate) | 185 | 185 |
| No station left | 48 | 0 |
| Stations screened out for quality | | 453 |

Reviewed group sizes: 730 groups with 2 stations, 214 with 3, 59 with 4, 17
with 5, 6 with 6, 2 with 7 and 1 with 8.

The screening is produced by `review_app/build_review_v2.py` and stored per
station, with the reason, in `review_app/data/screening_v2.csv`.

## Practical note

Version 1 of the automated pipeline ran before the screening, on all 3,119
stations. Its results for screened-out stations are shown greyed in the review
app for reference; version 2 never uses them.
