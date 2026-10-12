# 9. The final dataset: GESLA_dedup

`pipeline/build_gesla_dedup.py` assembles the deduplicated GESLA-4.1 dataset
from the reviewed decisions (run `pipeline/build_auto_duplicates_v2.py 1029`
first). It was built in `C:\GESLA_dedup`, outside OneDrive; the location can be
changed with `--out`.

```text
cd pipeline
python build_gesla_dedup.py --out C:\GESLA_dedup
```

## Rebuilding after new review decisions

```text
cd pipeline
python build_auto_duplicates_v2.py 1029                    # apply the decisions (about 50 minutes)
python build_gesla_dedup.py --replace --out C:\GESLA_dedup  # rebuild the dataset (about 20 minutes)
```

The dataset is always rebuilt from scratch, never patched: with `--replace` the
builder removes the previous build (only if the folder is a GESLA_dedup build)
so no file from an earlier build can survive, and lists every station whose
outcome changed in `changes_since_previous_build.csv`. Without `--replace` it
refuses to write into a non-empty folder.

## What goes in

Every one of the 6,682 GESLA-4.1 station files is accounted for exactly once
in `station_map.csv`:

| Station | In the dataset as |
| --- | --- |
| no other station within 2 km | its original file, unchanged |
| only station of its candidate group with no obvious issues | its original file, unchanged |
| reviewed and kept as a separate gauge | its original file, unchanged |
| base record or gap filler of a duplicate case | part of `<base station>_DEDUP` |
| kept while its duplicates were dropped | `<kept station>_DEDUP` |
| dropped by the review or the pipeline | left out (`dropped_stations.csv`, with the reason) |
| candidate station screened out for possible QC or datum issues | left out (reviewer's decision; `dropped_stations.csv`) |
| group not reviewed yet | left out until reviewed (`pending_review.csv`; empty since all groups were reviewed) |

## `_DEDUP` files

The `_AUTO` files of the pipeline renamed `_DEDUP`, with the data rows copied
byte for byte and the header rewritten:

| Header field | Content |
| --- | --- |
| `SITE NAME` | base station's site name + `_DEDUP` |
| `SITE CODE` | `DEDUP-GROUP-<candidate group>` |
| `CONTRIBUTOR` | the workflow, and the base record's contributor and station |
| `ORGINATOR` | the method in one paragraph |
| `OVERALL RECORD QUALITY` | deduplicated record built from stations with no obvious issues, expert reviewed |
| `NOTE` | everything done for this record (below) |

The `NOTE` is one line (the GESLA header stays 41 lines) and states, in order:

1. the candidate group and the outcome (merged record of N stations, or one
   station kept and its duplicates dropped);
2. the review: accepted in round R (and which pipeline version was shown), or
   corrected by the reviewer in round R (individual fix); rebuilt without
   screened-out data where that applies;
3. the reviewer's note from the review app, verbatim;
4. the base record, its source and sampling interval, and the period used;
5. every gap filler with **all** the periods its data were used for, and its
   level difference to the reference (median over overlapping data or
   comparison of record means, correlation);
6. every dropped station and the reason;
7. stations of the group screened out for header quality.

Example (wrapped here for reading):

```text
# NOTE GESLA-4.1 deduplication, candidate group 37. Outcome: MERGED record from 2 stations.
Review: corrected by the reviewer in round 1; this record follows the reviewer's decisions
(individual fix). Reviewer note: "fix. andenes-800a-nor-uhslc_rq should be merged to
andenes-800-nor-uhslc_fd. the other shall be droped.". Base record: andenes-800a-nor-uhslc_rq
(UHSLC research quality, hourly sampling), kept unchanged, data used 1991-10-09 to 2018-12-31.
Gap filler: andenes-800-nor-uhslc_fd, its own observations used only where higher-ranked stations
had no data, 1 period: 2019-01-01 to 2026-04-30; same level as the base record (median over
overlapping data, 237,273 matched observations, r = 1.000). Dropped: andenes-anx-nor-nhs (dropped
by the reviewer; 0.622 m lower than the reference (median over overlapping data, 235,358 matched
observations, r = 1.000)). Dropped: andenestg-and-nor-cmems (dropped by the reviewer; 1.959 m lower
than the reference (...)).
```

## Tables

| File | Content |
| --- | --- |
| `station_map.csv` | `Station`, `Group`, `Status`, `FinalFile`, `Reason`, `ReviewStatus`, `Round`, `ReviewerNote`, `PipelineOutcome`, `Role` |
| `dataset_files.csv` | `File`, `Type`, `Group`, `BaseStation`, `StationsUsed`, `StationsDropped`, `ReviewStatus`, `Round`, `ReviewerNote`, `PipelineOutcome` |
| `GESLA_dedup_metadata.csv` | `FILE NAME` and the GESLA header fields of each file in `stations/` (`SITE NAME`, `SITE CODE`, `COUNTRY`, `CONTRIBUTOR`, ..., `LATITUDE`, `LONGITUDE`, `START DATE/TIME`, `END DATE/TIME`, `NUMBER OF YEARS`, `DATUM INFORMATION`, `GAUGE TYPE`, `OVERALL RECORD QUALITY`); website and contact fields are empty for `_DEDUP` files |
| `dropped_stations.csv` | the dropped rows of `station_map.csv` |
| `pending_review.csv` | stations of groups not reviewed yet (empty) |
| `verification.txt` | the checks below, with their result |
| `changes_since_previous_build.csv` | after a rebuild with `--replace`: every station whose outcome changed |

## Checks run after building

- every GESLA-4.1 station appears exactly once in `station_map.csv`;
- the files in `stations/` are exactly those listed in `dataset_files.csv`;
- no dropped or pending station's file is in the dataset;
- no station used in a `_DEDUP` file is also present as its original file;
- every file has a 41-line header;
- data rows are identical to their source (pipeline output for `_DEDUP`
  files, GESLA-4.1 for original files).

## Result

Built on 2026-10-09, all checks passed (`verification.txt`).

| GESLA-4.1 stations | Count |
| --- | --- |
| Included unchanged (original file) | 4,397 |
| Base record of a `_DEDUP` file | 761 |
| Gap filler in a `_DEDUP` file | 421 |
| Merged by the reviewer but no data needed | 3 |
| Dropped (review, pipeline, or quality screening) | 1,100 |
| Pending review | 0 |
| **Total** | **6,682** |

| Files in `stations/` | Count |
| --- | --- |
| Original station files, unchanged | 4,397 |
| `_DEDUP` merged records | 330 |
| `_DEDUP` one station kept, duplicates dropped | 431 |
| **Total** | **5,158** (35 GB) |

How the 1,029 candidate groups were assembled: 174 approved version 1 results
unchanged, 680 approved version 2 results, 5 approved results rebuilt without
screened-out stations, 170 reviewer corrections applied as individual fixes.


