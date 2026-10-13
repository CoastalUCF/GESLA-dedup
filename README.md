# GESLA-4.1 duplicate stations: detection, review and merging

Many tide-gauge sites appear more than once in GESLA-4.1: the same gauge is
published by its operator, by UHSLC (research-quality and fast-delivery
versions) and by aggregators, and gauges are renamed, moved or re-levelled
over time. This repository contains the workflow that finds those duplicates,
lets an expert review them, and produces one record per physical gauge.

![Stations at each step](docs/figures/fig_workflow_counts.png)

## Workflow

```mermaid
flowchart LR
    A[GESLA-4.1<br/>6,682 files] --> B[Candidate groups<br/>within 2 km]
    B --> C[Quality screening<br/>'No obvious issues']
    C --> D[Automated pipeline<br/>v1, then v2]
    D --> E[Expert review<br/>review app]
    E -->|repeated corrections| F[New rules in v2]
    E -->|one-off cases| G[Individual fixes]
    F --> H[Merged records]
    G --> H
```

1. **Candidate groups**: stations within 2 km of each other (3,119 stations,
   1,262 groups).
2. **Quality screening**: only stations whose header says "No obvious issues"
   are used (2,481 stations in 1,029 groups).
3. **Automated pipeline**: decides per group which stations are the same
   gauge, ranks them, keeps the best record verbatim and fills its gaps with
   the others ("tagging": each station's own rows, never resampled or
   blended).
4. **Expert review** in a local web app, in rounds; every decision is stored
   with the automated result that was shown, so each round's accuracy is
   measured.
5. **Pipeline version 2**: corrections that repeat became rules; one-off
   corrections are applied as individual fixes. A reviewed group always keeps
   the reviewer's outcome.

## Results

The review is complete (all 1,029 groups). Final dataset
(`docs/09_final_dataset.md`), built on 2026-10-09 in `GESLA_dedup`:

| | Value |
| --- | --- |
| GESLA-4.1 station files | 6,682 |
| Candidate groups reviewed | 1,029 of 1,029 (859 automated result accepted, 170 corrected) |
| Files in the deduplicated dataset | 5,158: 4,397 original files unchanged, 330 merged records, 431 records where one station was kept and its duplicates dropped |
| Stations left out | 1,100 dropped (duplicates, or screened out for possible QC/datum issues) |

![Accuracy per round](docs/figures/fig_round_accuracy.png)

The automated result needed no correction in 70.0% of groups in the first
review round and 83-84% in rounds 2 to 5 (83.5% over all 1,029 groups;
`docs/06_review_rounds.md`). Every reviewed group follows the reviewer:
accepted groups keep exactly the automated result that was accepted,
corrected groups are individual fixes.

## Repository layout

| Folder | Content |
| --- | --- |
| `pipeline/` | automated pipeline, version 2 (`build_auto_duplicates_v2.py`) |
| `pipeline_v1/` | automated pipeline, version 1 (reference; version 2 reuses its file handling) |
| `review_app/` | review app, version 2: screening, plot cache, Flask app, review decisions in `data/` |
| `review_app_v1/` | first review app and the scripts that build the plot cache version 2 starts from |
| `docs/` | documentation (below) and figures (`docs/figures/make_figures.py`) |

The station files and the outputs are data, not code, and stay outside the
repository, in the folder that contains it (`GESLA_ROOT`):

```text
GESLA/                         data folder (GESLA_ROOT)
├── GESLA4.1/                  station files
├── old/filtering/Files/       Duplicates_GESLA4_2km.csv, Record_lengths_GESLA4.csv
├── duplicates_auto/           pipeline version 1 output
├── deduplicated_auto_v2/      pipeline version 2 output
├── Python/review_app/cache/   version 1 plot cache (input of the version 2 review cache)
└── gesla-dedup/               this repository
```

## Quick start

Python 3.10 or newer (the work used the Anaconda distribution).

```text
pip install -r requirements.txt

cd review_app
python build_review_v2.py          # screening + plot cache (once, about 4 minutes)
python app.py                      # review at http://127.0.0.1:5051 (or double-click run_review_app.bat)

cd ../pipeline
python build_auto_duplicates_v2.py 1029   # all reviewed groups (about 50 minutes)
python build_gesla_dedup.py --out C:\GESLA_dedup   # final dataset (add --replace to rebuild an existing one)

cd ..
python docs/figures/make_figures.py       # figures for documentation and slides
```

Restart the review app after a pipeline run so it shows the new results.

To look at the review on another computer (Mac or Windows) without the
station files, see [docs/10_review_on_a_mac.md](docs/10_review_on_a_mac.md).

## Documentation

| Document | Content |
| --- | --- |
| [docs/01_workflow.md](docs/01_workflow.md) | the workflow end to end |
| [docs/02_screening.md](docs/02_screening.md) | candidate groups and quality screening, with counts |
| [docs/03_pipeline_v1.md](docs/03_pipeline_v1.md) | pipeline version 1: method and thresholds |
| [docs/04_pipeline_v2.md](docs/04_pipeline_v2.md) | pipeline version 2: every rule and the reviewed cases behind it; individual fixes |
| [docs/05_review_app.md](docs/05_review_app.md) | how to review: buttons, decisions, rounds and accuracy, filters |
| [docs/06_review_rounds.md](docs/06_review_rounds.md) | history of the review rounds, accuracy, corrections and rule changes |
| [docs/07_outputs.md](docs/07_outputs.md) | output files, columns and the header note of merged files |
| [docs/08_presentation_notes.md](docs/08_presentation_notes.md) | slide-by-slide outline with the key numbers and figures |
| [docs/09_final_dataset.md](docs/09_final_dataset.md) | the final deduplicated dataset (GESLA_dedup): contents, header notes, tables, checks |
| [docs/10_review_on_a_mac.md](docs/10_review_on_a_mac.md) | looking at the review on another computer (Mac or Windows): code from GitHub plus the review-data package |

## Data and citation

GESLA data: <https://gesla.org>. Please cite the GESLA dataset as described
there, for example: Haigh, I.D., Marcos, M., Talke, S.A., Woodworth, P.L.,
Hunter, J.R., Hague, B.S., Arns, A., Bradshaw, E. and Thompson, P. (2023).
GESLA Version 3: A major update to the global higher-frequency sea-level
dataset. *Geoscience Data Journal*, 10(3), 293-314.
<https://doi.org/10.1002/gdj3.174>

## License

To be decided before the repository is made public.
