# Duplicate review app, version 2

A second version of the GESLA-4.1 duplicate review app. Version 1
(`review_app_v1/`, data in `Python/review_app/`) and its decisions in `Duplicates_GESLA4_2km.csv` are left
unchanged; version 2 writes its own files.

## What changed from version 1

- **Quality screening.** Only stations whose header says
  `OVERALL RECORD QUALITY: No obvious issues` are reviewed. A candidate group is
  reviewed only if at least two such stations remain. Screened-out stations are
  listed (not plotted) on each group page and greyed on the map.
- **Decisions per station:** Merge, Keep separate, Drop, Special. In groups of
  three or more you can, for example, drop one station and merge the other two.
  Group buttons set every station at once: Merge all, Drop (keep the station
  with the most observations, drop the others), Leave as is, Special.
- **Special** marks a group or station that needs individual treatment;
  describe it in the note.
- **Automated result explained.** The automated method's "keep single" outcome
  is shown as Drop, and every station has a sentence saying what was done with
  it and why: base record, gap filler (with the periods filled and the level
  check), not used, dropped (with the reason) or kept separately.
- **Zoom on both axes**: box zoom, horizontal only, vertical only, pan, and
  mouse wheel. Zooming in to less than half of the record loads
  full-resolution data for the visible window.
- **Legend**: every station, residual and automated output can be switched off
  on its own (click), or shown alone (double-click).
- **Automated output line** is black, as thin as the station lines, shown from
  the start and drawn on top.
- **Good, no action needed** (shortcut G) records the automated outcome for
  every station, sets `ActionNeeded = False` and opens the next group.
- **Automated choice shown in the station buttons** as a light tint with an
  underline; your own choice is the strong colour.
- **Action needed** is computed whenever every station has a decision: `False`
  when the decisions equal the automated outcome for every station, `True`
  when anything differs or a station is Special, blank while undecided. The
  automated outcome per station is: base record and gap fillers of a merge →
  Merge; the kept station of a "keep single" → Keep separate; stations treated
  as different gauges → Keep separate; everything else → Drop.
- **Objective summary** of what the automated method did, above the note, with
  a button to copy it into the note.
- **Header note preview**: the single `# NOTE` line meant for the header of the
  merged output file (GESLA format, before the data). It states the reviewer
  decision, whether it confirms or changes the automated result, what the
  automated method did per station (periods filled, level checks, reasons for
  dropping) and which stations were screened out. The version 2 pipeline should
  write exactly this text (`header_note()` in `app.py`).
- **Time resolution of the plot**: the overview shows the lowest and highest
  observation in each of 7,500 equal intervals over the group's time span
  (about 3.5 days for a 70-year group). Zooming in to less than half of the
  span reloads 4,000 intervals for the visible window. **Raw data** shows every
  observation at its original sampling interval for the visible window (up to
  400,000 observations; zoom in first on long records).

## Checking your corrections

- Group list: the filter "Corrected by me" (any round, or a given round)
  shows only the groups where your decisions differ from the automated result
  you saw. Groups corrected in the current round are highlighted and marked
  "your fix".
- Group page: a banner lists, per corrected station, the automated result you
  saw, your decision and the automated result now, with a tick when the
  pipeline now follows your decision.

## Accuracy per review round

The group list shows a table of review rounds, and every group page shows the
current round in its top bar, updated after each click:
"Round 4: X groups / Y stations assessed · automated result correct: Z%".

- A group counts as assessed in the round in which it was first reviewed.
- It counts as a mistake of the automated method when any decided station
  differs from the automated result shown at that moment, or is marked Special.
- The automated result shown at review time is stored in `AutoAction` and
  `AutoVersion` (columns of `review_v2.csv`), so a round's figure does not
  change when the pipeline later learns from the corrections.
- "Start new review round" (group list) begins the next round; rounds are
  stored in `data/review_rounds.json` (labels can be edited there).

## Files

| File | Content |
| --- | --- |
| `build_review_v2.py` | applies the screening and builds the plot cache |
| `app.py` | the review app (port 5051) |
| `common.py` | paths and shared helpers |
| `data/screening_v2.csv` | every candidate station: quality label, reviewed or not, and why |
| `data/review_v2.csv` | decisions: one row per reviewed station (`Action`, `ActionNeeded` True/False/blank for the group, group `Note`, `Updated`) |
| `cache/` | plot data per group (rebuildable) |

`Action` values: `MERGE`, `KEEP` (keep as a separate station), `DROP`,
`SPECIAL`. The group note is stored on the group's first row.

## Run

From this folder (`gesla-dedup/review_app`), with a Python that has Flask and pandas:

```
python build_review_v2.py     # once (about 4 minutes); --force rebuilds everything
python app.py                 # then open http://127.0.0.1:5051
```

The build reuses version 1's plot cache and only reads raw station files for
groups whose residual reference station was screened out. The app reads raw
station files when you zoom in, so `GESLA4.1/` and `duplicates_auto/stations/`
must be available. Paths can be changed with the environment variables listed
in `common.py`.

## Reviewing on another computer (Mac)

`python prepare_review_package.py` writes `export/gesla-dedup-review-data.zip`
in the data folder: the plot cache, the pipeline results and the review flags,
without the station files. Unzipped into the repository folder (it adds
`review_app/cache/` and `review_data/`), the app runs anywhere; on a Mac start it
with `run_review_app.command`. See [../docs/10_review_on_a_mac.md](../docs/10_review_on_a_mac.md).
