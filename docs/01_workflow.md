# 1. Workflow overview

GESLA-4.1 contains 6,682 station files. Many coastal sites appear more than
once: the same gauge is distributed by its original operator, by UHSLC
(research-quality and fast-delivery versions), and by aggregators such as
CMEMS, BODC, GLOSS or ESEAS; some gauges were renamed, relocated or
re-levelled over time. This repository identifies those duplicates and
produces one record per physical gauge, combining automatic rules with expert
review.

```mermaid
flowchart TD
    A[GESLA-4.1 station files<br/>6,682] --> B[Candidate groups<br/>stations within 2 km<br/>3,119 stations, 1,262 groups]
    B --> C[Quality screening<br/>header says 'No obvious issues'<br/>2,481 stations, 1,029 groups]
    C --> D[Automated pipeline v1<br/>name similarity + tagging]
    D --> E[Expert review, rounds 1-4<br/>review app]
    E -->|corrections| F[Rule changes<br/>pipeline v2]
    E -->|one-off cases| G[Individual fixes]
    F --> H[Pipeline v2 output<br/>deduplicated_auto_v2]
    G --> H
    E -->|approved results| H
    H --> E
```

## Steps

1. **Candidate groups** (`docs/02_screening.md`). Stations closer than 2 km
   to each other form a candidate group. Distance alone does not prove a
   duplicate: two gauges on the same river or harbour can be 300 m apart.
2. **Quality screening** (`docs/02_screening.md`). Only stations whose file
   header says `OVERALL RECORD QUALITY: No obvious issues` are reviewed and
   merged. A group needs at least two such stations to be a duplicate case.
3. **Automated pipeline, version 1** (`docs/03_pipeline_v1.md`). Splits each
   group into same-site clusters by name similarity, ranks the stations, keeps
   the best one verbatim as the base record and fills its gaps with the others
   ("tagging", no resampling or blending), after a datum check.
4. **Expert review** (`docs/05_review_app.md`). A local web app shows each
   group: map, overlaid time series and residuals, the automated result in
   plain language, and buttons to accept it ("Good") or decide per station
   (Merge, Keep separate, Drop, Special). Every decision is saved with the
   automated result shown at that moment, so the accuracy of each review round
   is measured.
5. **Pipeline version 2** (`docs/04_pipeline_v2.md`). The review corrections
   that repeat became rules (station identity, agency pairs, ranking, gaps
   without overlap, copies, sensors). Corrections that do not generalise are
   applied as individual fixes. Reviewed groups always keep the reviewer's
   outcome.
6. **Outputs** (`docs/07_outputs.md`). Merged station files in GESLA format
   with a header note that states exactly which periods of which stations were
   used and why the others were dropped, plus decision tables per station.

The history of the review rounds, their accuracy and the rule changes they
triggered is in `docs/06_review_rounds.md`.
