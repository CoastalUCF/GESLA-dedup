# 8. Presentation notes

A slide-by-slide outline of the work, with the numbers and figures to use.
Figures are in `docs/figures/` (regenerate with
`python docs/figures/make_figures.py`); screenshots of the review app can be
taken from a running app (`review_app/`, http://127.0.0.1:5051).

## 1. The problem

- GESLA-4.1: 6,682 high-frequency sea-level station files.
- The same gauge often appears several times: original operator, UHSLC
  research quality and fast delivery, aggregators (CMEMS, BODC, GLOSS,
  ESEAS); gauges renamed, moved or re-levelled.
- Duplicates inflate station counts and bias global analyses; naive merging
  mixes datums.

## 2. Candidate duplicates and screening

- Stations within 2 km of each other: 3,119 stations in 1,262 groups.
- Screening on the header quality flag: 453 stations with possible QC or
  datum issues left out.
- 2,481 stations in 1,029 groups to review (730 groups of 2 stations, 299 of
  3 to 8).
- Figure: `fig_workflow_counts.png`.

## 3. Method: tagging, not blending

- One base record per gauge, kept verbatim; other stations only fill days the
  base record does not cover.
- Each station's own rows, QC flags and sampling interval are kept; nothing is
  resampled, interpolated or shifted.
- Before a station is used: level check against the base record (0.20 m), or
  against record means when they never overlap.
- Every merged file states in its header which periods of which station were
  used and why the others were dropped.

## 4. Automated pipeline, version 1

- Same-site test by name similarity; ranking UHSLC RQ > UHSLC FD > original
  providers > aggregators; datum check 0.20 m.
- First review round: 70% of groups correct.

## 5. Expert review

- Local web app: map, overlaid series and residuals, raw-data zoom, the
  automated result explained per station, one-click "Good", or per-station
  Merge / Keep / Drop / Special.
- Every decision is stored with the automated result shown, so each round's
  accuracy is measured.
- Screenshots: group list with the rounds table; a group page with the
  correction banner.

## 6. From corrections to rules (pipeline version 2)

- Word-based site names; river or creek gauges are not town gauges;
  numbered gauges recording at the same time are different.
- NOAA-USGS and NOAA-SFWMD gauges are never merged.
- Rank wins when levels differ; UHSLC research quality kept unless fast
  delivery is more than 5 years longer.
- Records without overlap: 0.20 m tolerance up to 1 year apart, 0.05 m up to 8
  years, never beyond (longer record kept).
- Copies and second sensors are not mixed in.
- One-off cases are fixed individually rather than forced into a rule.

## 7. Accuracy over the review rounds

- Figure: `fig_round_accuracy.png`.
- Round 1: 70.0%; round 2: 83.9%; round 3: 83.3%; round 4: 84.4% (500 groups); round 5: 84.0% (375 groups).
- Overall: 1,029 groups reviewed, 170 corrected, 83.5% correct.
- Same reviewer, round 4: version 1 shown 78.6% correct, version 2 shown 87.0%.
- Honest test on unseen groups (601-798, reviewed against version 1): version 2
  rules alone 79.9% correct versus 78.6% for version 1. The rules help a
  little; the review is what makes the result reliable.

## 8. The reviewer always has the last word

- For every reviewed group, the outcome the reviewer saw is the baseline and
  the reviewer's decisions override it; newer rules can never change a
  reviewed group.
- Output: version 2 rules when they reproduce the reviewed outcome; version 1
  unchanged when that is the reviewed outcome; an individual fix otherwise.
- Figure: `fig_output_source.png`.

## 9. Result: GESLA_dedup

- 6,682 GESLA-4.1 station files become 5,158 files: 4,397 original files
  unchanged, 330 merged records, 431 records where one station was kept and its
  duplicates dropped (named `<station>_DEDUP`).
- 1,100 stations left out (duplicates, or screened out for QC/datum issues),
  each listed with the reason.
- Every station accounted for exactly once; data rows byte-identical to their
  sources; every `_DEDUP` header states what was done, with all dates.
- Figure: `fig_final_actions.png`.

## 10. Next steps

- Use GESLA_dedup in analyses and in the GESLA Explorer web app.
- Use the deduplicated list in the GESLA Explorer web app (deduplicated
  layer).
- Publish the code and the review decisions (this repository).
