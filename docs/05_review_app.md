# 5. Review app

Code: `review_app/`. A local Flask application for expert review of every
candidate group. Decisions are written immediately to
`review_app/data/review_v2.csv`.

```text
cd review_app
python build_review_v2.py     # once: screening and plot cache (about 4 minutes)
python app.py                 # then open http://127.0.0.1:5051
```

## Group list

- One row per reviewed group: stations, your decision, "Action needed", the
  automated result (and which pipeline version produced it), your note.
- Filters: search, decision, action needed, group size, and **corrections**:
  "Corrected by me" in any round or in a given round, to check that each fix
  came through after re-running the pipeline. Groups you corrected in the
  current round are highlighted and marked "your fix".
- The header shows the **review rounds** table (see below) and the button
  "Start new review round".

## Group page

From top to bottom:

1. **Your correction** (only for groups you corrected): the automated result
   you saw, your decision and the automated result now, per station, with a
   tick when the pipeline now follows your decision.
2. **Stations under review**: metadata (site, country, contributor, years,
   completeness, effective record) and four buttons per station:
   **Merge**, **Keep separate**, **Drop**, **Special**. The automated method's
   choice is shown as a light tint with an underline; your choice in strong
   colour.
3. **Decision**: "Good, no action needed" (key G) records the automated
   result for every station and opens the next group. The other buttons set
   every station at once (Merge all, Drop keeping the station with most
   observations, Leave as is, Special).
4. **What the automated method did**: an objective summary (copyable into the
   note) and one sentence per station explaining its role (base record, gap
   filler with the exact periods and level check, dropped and why, kept
   separately), plus a preview of the header note written into the merged
   file.
5. **Time series**: overlaid sea level of every station, residuals against
   the station with most observations, and the automated output (black, on
   top). Zoom on both axes (box, horizontal only, vertical only, pan, mouse
   wheel); zooming in loads more detail; "Raw data" shows every observation at
   its original sampling interval. Every trace can be switched off from the
   legend.
6. **Map** with the stations (screened-out stations in grey).

## Decisions

| Action | Meaning for the output |
| --- | --- |
| Merge | combined with the other stations marked Merge in the group |
| Keep separate | original station file kept as its own record |
| Drop | left out |
| Special | needs individual treatment, described in the note (original file kept) |

**Action needed** is TRUE as soon as a decision differs from the automated
result or is Special, FALSE when every station is decided and all equal the
automated result, blank otherwise.

## Review rounds and accuracy

Each saved group records the automated result shown at that moment
(`AutoAction`, `AutoVersion`) and the current round (`Round`). A group counts
as a **mistake** of the automated method when any decided station differs from
the result shown or is Special. Because the shown result is stored, a round's
accuracy does not change when the pipeline later learns from the corrections.

The top bar of every group page shows the current round live, for example
"Round 5: 37 groups / 92 stations assessed - automated result correct: 97.3%
(1 corrected)". Rounds are stored in `review_app/data/review_rounds.json`.

## Data files

| File | Content |
| --- | --- |
| `data/screening_v2.csv` | every candidate station, its header quality, whether it is reviewed and why |
| `data/review_v2.csv` | one row per reviewed station: `Group`, `Tides` (station), `Lat`, `Lon`, `Action`, `ActionNeeded`, `AutoAction`, `AutoVersion`, `Round`, `Note` (per group, first row), `Updated` |
| `data/review_rounds.json` | review rounds: number, label, start time |
| `cache/` | plot data per group (rebuildable, not versioned) |

The review file can be edited in Excel; close it there before clicking in the
app (the app reports when the file is locked).
