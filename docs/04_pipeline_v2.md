# 4. Automated pipeline, version 2

Code: `pipeline/build_auto_duplicates_v2.py`. Output: `deduplicated_auto_v2/`.
Version 2 keeps the tagging method of version 1 (`docs/03_pipeline_v1.md`) and
changes the decision rules. Each rule below comes from corrections made during
expert review; the groups that motivated it are named so the rule can be
traced back.

## Rules

### 1. Quality screening first

Only stations with header quality "No obvious issues" take part
(`docs/02_screening.md`). Version 1 could make a screened-out station the base
record (Alvarado, group 26).

### 2. Same gauge or different gauge

Station identity is judged from the `SITE NAME` by words, not by character
similarity:

- Names are split into words (also at camelCase and at digits). Ignored words:
  tide-gauge and sensor labels (TG, Radar, Flotador, Nivel...), CMEMS gauge
  numbers (Almeria**2**TG), sampling labels (60minute), harbour and island
  words, spelled-out US states, link words (at, near, of...), and words of
  three letters or fewer (state and agency abbreviations such as CA, PR, NY,
  Gro, API).
- Both names must mention the same water-body words (river, creek, bayou,
  inlet, bay, slough...) or none. "Mystic_R_At ..." counts as river. This
  separates town gauges from river gauges: Albany / Hudson River at Albany,
  Antioch / San Joaquin River at Antioch, Washington / Anacostia River.
- Same remaining words (small spelling differences allowed, numbers exact):
  same gauge. One name adds words to the other (Ajaccio_Aspretto /
  AjaccioTG): same gauge, except when both come from the same provider with
  different station codes and record at the same time (Prosperpolder,
  Washington Navy Yard): then they are different gauges.
- Names that differ by a number are different gauges when both record at the
  same time (Breach 1 / Breach 2 at Cape Coral, groups 151-153). In sequence
  they may be a renamed gauge (Barnegat Chanl1 / Chanl2, merged by the
  reviewer).
- Agency pairs that are never the same gauge: **NOAA-USGS** (Bangor,
  Barnegat Inlet, Mantoloking, Waretown; even 70 m apart) and **NOAA-SFWMD**
  (Boynton Beach, Biscayne Bay / Cutler).
- Matching pairs are chained into clusters (Apra Harbor - Apra Harbor Guam -
  Guam).

### 3. Ranking

UHSLC research quality > UHSLC fast delivery > original providers >
aggregators (BODC, GLOSS, ESEAS) > CMEMS; then finer sampling; then longer
effective record. When two overlapping records differ in level by 0.20 m or
more, the **higher-ranked one stays**; a longer record replaces the base
record only if it has the same rank. Version 1 let any longer record replace
it, so NOAA or national copies replaced UHSLC records (Aguadilla, Arena Cove,
Andenes).

### 4. Records that never overlap

Their record means are compared, with a tolerance that shrinks as the gap
grows, because sea-level change and datum drift accumulate over the gap:

| Gap between the records | Joined if the means differ by less than | Reviewed cases |
| --- | --- | --- |
| up to 1 year | 0.20 m | Arrecife 205A-205B, Alafia |
| 1 to 8 years | 0.05 m | merged: Seaside Heights, Base Prat; not: Arrecife 205D, Arica |
| more than 8 years | never joined; the longer record is kept | Ascension, Angra, Alexandria, Antalya |

UHSLC exception (reviewer's rule from Arica): when research quality and fast
delivery cannot be joined, research quality is kept unless the fast-delivery
record is more than 5 years longer.

### 5. Copies from another provider

A record from another provider that is identical to the base record where
they overlap (median difference < 1 mm, correlation >= 0.999) is dropped if the
years it would fill are covered by other records of the base record's own
provider that were not used (Acapulco: the UNAM copy of UHSLC 316A).

### 6. Second sensors

Two sensors of the same provider and site code with different sensor names
(UNAM Radar / Flotador) recording at the same time are not mixed: the
lower-ranked one is dropped (Alvarado).

## Reviewed groups: the reviewer's outcome always wins

For every group the reviewer has seen, the outcome shown at review time
(stored per station as `AutoAction`) is the baseline, and the reviewer's
decisions (`Action`) override it. Stations the reviewer left undecided
therefore keep what the reviewer saw and accepted; newer rules can never
change them. The output is then:

| Review of the group | Output |
| --- | --- |
| Accepted while seeing version 1 | version 1's file, unchanged (exactly what was accepted) |
| Accepted while seeing version 1, but that file uses data from a station excluded by the quality screening (groups 67, 663, 675, 718, 749) | rebuilt without that station's data, same decisions (individual fix) |
| Accepted while seeing version 2 | the version 2 rules' output if the rules still produce that outcome, otherwise an individual fix reproducing it |
| Corrected by the reviewer | always an **individual fix** that builds exactly the reviewed outcome |
| Never reviewed (none left after round 5) | version 2 rules, marked "pending review", left out of the final dataset |

## Individual fixes

One-off cases are not forced into general rules (for example two different
names for the same gauge, Bob Hall Pier / Corpus Christi; or a gauge the
reviewer knows to be separate from its neighbour, Bath, Geulhaven). An
individual fix applies the reviewed outcome to one group:

- stations marked **Merge** are tagged together around the highest-ranked of
  them, without the automatic level checks (the level differences are still
  measured and written in the header note), into `<base>_AUTO`;
- **one station kept and the others dropped** (the "Drop" outcome): the kept
  station is written as `<kept>_AUTO`, like the rules' "keep single" outcome,
  so every reviewed duplicate has a file in the output folder;
- in both cases the stations marked **Drop** are listed, with their level
  difference, in the header note of that file, and are not used;
- stations marked **Keep** without a dropped partner (separate gauges) and
  **Special** keep their original station file.

These groups are marked `INDIVIDUAL FIX` in `comparison_v2.csv`, in the
header note of their merged file and in the review app.

## Thresholds

| Constant | Value |
| --- | --- |
| Datum mismatch (overlap, or gap up to 1 year) | 0.20 m |
| Datum mismatch (gap 1 to 8 years) | 0.05 m |
| Longest gap for joining non-overlapping records | 8 years |
| UHSLC fast delivery preferred over research quality if longer by more than | 5 years |
| Copy detection | median difference < 1 mm and correlation >= 0.999 |
| Word spelling tolerance | difflib ratio >= 0.8 |
| Simultaneous recording | more than 30 shared days |

## Running

```text
cd pipeline
python build_auto_duplicates_v2.py 1029     # all reviewed groups (about 70 minutes)
python build_auto_duplicates_v2.py 300      # only the first 300 groups of the review list
```

Restart the review app afterwards so it reads the new results.
