# agentic-image-search

Finds cloud- and shadow-free Sentinel-2 coverage of an area from the CEDA archive.
In development: see `docs/plan-for-review.md` for the plan.

Show how much of an area is clear in each image, and pick the fewest dates that cover
it (EPSG:27700 bounds, then dates). Add `--mosaic out.tif` to save the result:

```
python -m image_search 285000 775000 315000 805000 2023-05-01 2023-06-30 --cell-size 500
```

Score the picker on searches with known answers (`evals/cases.yaml`), and make pictures
for checking those answers in `evals/review/`:

```
python -m evals.run
python -m evals.review
```

Score the agent instead, with a model from OpenRouter. This needs `OPENROUTER_API_KEY` in
`.env` and costs money. Start Phoenix first to see the traces on port 6006, in the
`evals` project. Each search is one row, named after its case with a short ID that is
also in `runs/llm_calls.jsonl`:

```
PHOENIX_TELEMETRY_ENABLED=false PHOENIX_WORKING_DIR=runs/phoenix phoenix serve
python -m evals.run --model NAME angus_bright_ground --repeat 3
```

Each search is saved as it finishes in `runs/evals/`, and the pictures the agent saw are
in `runs/pictures/`. Models vary from run to run, so repeat them, then summarise one or
more runs together:

```
python -m evals.compare RUN [RUN ...]
```

Phoenix can't show pictures or the real cost. The cost and the picture folder are in the
output of each search instead.

Run the tests with `pytest`, and those that read from CEDA with `pytest -m integration`.
