# 6. Review rounds

The automated results were reviewed in rounds, in the order of the review
list (by group number). After each round, corrections that repeated became
rules of pipeline version 2; corrections that did not generalise became
individual fixes. A group counts as a **mistake** of the automated method when
any of the reviewer's decisions differs from the result shown at review time,
or is Special (`docs/05_review_app.md`).

## Accuracy per round

![Accuracy per round](figures/fig_round_accuracy.png)

| Round | Groups (ids) | Groups | Stations | Corrected | Automated result correct | Shown |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 1-59 | 50 | 122 | 15 | 70.0% | v1 |
| 2 | 60-137 | 62 | 144 | 10 | 83.9% | v1 up to 96, v2 from 97 |
| 3 | 138-188 | 42 | 105 | 7 | 83.3% | v2 |
| 4 | 189-798 | 500 | 1,216 | 78 | 84.4% | v2 up to 600, v1 from 601 |
| 5 | 799-1262, 154, 399 | 375 | 894 | 60 | 84.0% | v2 |
| All | 1-1262 | 1,029 | 2,481 | 170 | 83.5% | |

By the pipeline version that was shown:

| Shown | Groups | Corrected | Correct |
| --- | --- | --- | --- |
| Version 1 (all rounds) | 232 | 53 | 77.2% |
| Version 2 (all rounds) | 422 | 57 | 86.5% |
| Round 4, version 1 (groups 601-798) | 154 | 33 | 78.6% |
| Round 4, version 2 (groups 189-600) | 346 | 45 | 87.0% |

### Out-of-sample test on the same groups

Groups 601-798 were reviewed against version 1, and no version 2 rule was
derived from them. On these 154 groups, the version 2 rules alone (before
any individual fix) reproduce the reviewed outcome in **123 groups (79.9%)**,
against **121 (78.6%)** for version 1. Version 2 got 15 of the 33 corrected
groups right, but changed 13 of the 121 groups version 1 already had right.
The gain from the rules alone is therefore small on unseen groups; the large
gain comes from the review itself: every reviewed group's output follows the
reviewer, through the rules, the unchanged version 1 result or an individual
fix. This is why the remaining groups (beyond 798) should still be reviewed.

## What each round changed

### Round 1 (groups 1-59, against version 1)

Main corrections and the rules they produced:

- Stations whose name is contained in a longer river-gauge name were merged
  ("Albany" / "Hudson River at Albany", Antioch, Anacostia). **Rule:** word-based
  site names, water-body words must agree, no containment bonus, no chaining
  through a third station.
- A longer but lower-ranked record replaced a UHSLC base record (Aguadilla,
  Arena Cove, Andenes). **Rule:** rank wins when levels differ.
- Records decades apart joined because their means agreed (Angra 14 years,
  Antalya 72 years). **Rule:** no joining across long gaps.
- UHSLC research quality and fast delivery were treated as different
  providers. **Rule:** they are one provider; research quality first.
- A copy of UHSLC data from another provider filled years where UHSLC had
  other records (Acapulco). **Rule:** copies are dropped in that case.
- A screened-out station was used as base record (Alvarado). **Rule:**
  screening before grouping.

### Round 2 (groups 60-137)

- NOAA and USGS gauges at the same place are separate stations (Bangor,
  Barnegat Inlet, Mantoloking, Waretown). **Rule.**
- Records without overlap: the tolerance must depend on the gap (merged at
  2.6 and 6 years, not merged at 14 or more). **Rule:** 0.20 m up to 1 year,
  0.05 m from 1 to 8 years, never beyond 8 years (longer record kept).
- Reviewer's UHSLC rule (Arica): research quality is kept unless fast
  delivery is more than 5 years longer. **Rule.**
- One-off cases: Bath, Bayou Lafourche, Benoa, Bermuda, Corpus Christi.
  **Individual fixes.** The review app gained individual-fix support.

### Round 3 (groups 138-188)

- Numbered gauges recording at the same time are different (Breach 1/2, 3/4,
  6/7 at Cape Coral). **Rule.**
- NOAA and SFWMD gauges are separate (Boynton Beach). **Rule.**
- One-off cases: Boston (Charlestown Navy Yard), Geulhaven, Cache Slough.
  **Individual fixes.**
- The review app started recording the automated result shown, to measure
  accuracy per round.

### Round 4 (groups 189-798)

78 corrections in 500 groups, applied as individual fixes (no new rules, by
decision of the reviewer: the remaining errors are sparse and case-specific).
Groups 601-798 were reviewed against version 1, because version 2 had not yet
processed them; for those groups, stations the reviewer left undecided keep
the version 1 result that was shown. The review app gained the "Corrected by
me" filter and the correction banner to verify each fix.

Typical round-4 corrections:

- Stations kept separate where the pipeline merged or dropped them
  (numbered or named parts of one harbour or river: Esquimalt, Little Rapids,
  Malibu, Middle River, Green Bay, Lox River).
- Stations merged where the pipeline kept them apart (Philadelphia piers,
  Keppel Harbour / Victoria Dock, IJmuiden and IJgeul, Groote Eylandt, Miami /
  Haulover Pier).
- Choice of the record to keep among UHSLC versions or national records
  (Cascais, Esperanza, Fortaleza, Gibraltar, Fernando de Noronha).
- Dropping CMEMS or BODC copies in favour of the other provider (Felixstowe,
  Ilfracombe, Immingham, Liverpool, Moray Firth, Mumbles).

### Round 5 (groups 799-1262, against version 2)

The last 373 groups, plus groups 154 and 399 which had been skipped; 60
corrections, applied as individual fixes. With this round all 1,029 groups
are reviewed.

## Final assembly

After round 5 every reviewed group's output follows one principle: **approved
groups keep exactly the automated result the reviewer accepted, corrected
groups are individual fixes** (`docs/04_pipeline_v2.md`). Five approved
version 1 results used data from stations excluded by the quality screening
(groups 67, 663, 675, 718, 749); by the reviewer's decision they were rebuilt
without that data. The final dataset is described in
`docs/09_final_dataset.md`.
