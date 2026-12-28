# Agentic image search

Finds cloud- and shadow-free Sentinel-2 coverage of an area and date range from
the CEDA archive, building a mosaic where no single image is clear, or reporting
that it isn't possible. It is also a project for learning agentic tooling, so
prefer standard frameworks over bespoke code.

- `docs/inital_description.md`: the original brief.
- `docs/plan-for-review.md`: the plan, with the user's answers (lines starting `A:`).
  The answers override the suggestions above them.
- `docs/findings.md`: what was found up to 26 December 2026, and the options from here.

## Git

Never commit or push, and don't offer to. The user does all commits and pushes.
Leave changes in the working tree and say what changed.

## Status

Steps 1 and 2 of the plan are done, with no LLM, in `image_search/`: imagery tools
(`archive` search and reads, `grid`, `stats`, `mosaic`, `preview`, `config`) and the
greedy baseline (`picker`). The HTML fallback for dates missing from STAC isn't
connected yet. Step 3, the eval set, is in `evals/`: 17 cases in `cases.yaml`,
13 of them agreed by the user (see `agreed`), with pictures from `python -m evals.review`. `python -m evals.run`
scores the picker: 76% of checks passed, 0.6% bad cells used, 4.9% clear ground lost.

Step 4, one agent, is written in `agents/`: `session` (state and judgements), `tools`
(FastMCP server for one search), `searcher` (Pydantic AI agent), `spending` (log and
limit), `tracing` (Phoenix). Score it with `python -m evals.run --model NAME [case ...]`.
Use `--repeat 3` and summarise runs with `python -m evals.compare RUN ...`.

The pipeline is written in `agents/pipeline.py` (26 December 2026). Score it with `python -m evals.run --model NAME --pipeline`. It
picks a mosaic as if every unchecked cell that may be clear were clear, asks the model
about each block (at most 20 x 20 cells) the mosaic uses, applies the answers and picks
again until nothing it uses is unchecked. So the picker's rules hold with no checks on
the model. Cells the mask failed count as "may be clear" if the haze check doesn't flag
them and the date averages at most 50% cloud and shadow by the mask: right dates in the
eval cases have up to 36%, and most useless ones 54-100%. The 1 km ring is on, and the
model isn't told of it. Checking only doubtful blocks was tried and dropped: it saved few
calls and let bad cells through on Islay. With a stand-in reviewer that knows the
labels, 12 of the 13 agreed cases are all right, in 53 blocks. That is a ceiling, not a
prediction. Harris misses as the stand-in accepts 17 July, which has no labels.

First real run, Luna, 13 agreed cases, two runs each (26 December 2026, run
`20261226-194758-37596`): 96% checks passed, 54% all right, 0.5% bad cells, 0.2% clear
lost, no failed searches, 30 s and $0.0032 per search. Every date was right in every run,
and repeat runs agree closely. It is steadier and faster than the agent, but not more
accurate. Of 128 bad cells used, 69 were cleared in blocks of at most 2 x 2: Luna lists
single cells, so the "by name" exemption lets them past the ring. 53 were passed by the
mask and not noticed, mostly in `mull_shadow`. `cairngorms_snow` got the wrong verdict
twice, as Luna marked bad the cells the prompt listed as possible haze, which were snow.
Replaying the saved answers: a ring of one cell (500 m) with no exemption gives 62% all
right, 0.36% bad cells and 0.09% clear lost; two cells give 0.29% and 0.36%. Holding back
cells the mask passed near cloud loses 4% of clear ground, so isn't worth it.
Luna follows the text more than the pictures: of the mask-passed cells the prompt listed
as possible haze, it called 73% bad (301 of 412), though only 26 are known to be bad. Of all the
other mask-passed cells it called only 48 bad, 3 of them known, and used 53 known bad ones.

Then the ring became one cell with no exemption, and the haze list left the prompt. One
run each (26 December 2026): Luna on the 13 agreed cases (`20261226-200342-41779`) got 88%
checks passed, 46% all right, 1.0% bad cells, 0% clear lost. That is no better: without
the haze list it missed the haze on 14 June in `cairngorms_two_dates` (9.5% bad), and it
took pale fields in Fife for cloud. Sonnet 5.5 on the six cases Luna missed
(`20261226-200743-42634`) got 2 of 6 all right, 0.3% bad cells, 0.7% clear lost, at $0.07
per search. It still used 21 bad cells in Mull that the mask passed. So the limit is
mostly how well these models see shadow and haze in each cell, not the workflow. Total
spent: $3.51. The user is deciding whether to continue. The project is for learning
agentic work and AI engineering, not earth observation, so don't tune image accuracy
further. See `docs/findings.md`.

The first 13 cases, two runs each, 21 December 2026, with the 1% rule and faster reading:

| Model | Checks passed | All right | Bad cells | Clear lost | Median time | Median cost |
|---|---|---|---|---|---|---|
| `openai/gpt-6-luna` | 96% | 54% | 0.9% | 0.2% | 80 s | $0.003 |
| `anthropic/claude-sonnet-5.5` | 94% | 65% | 0.1% | 1.2% | 85 s | $0.047 |
| `qwen/qwen4-35b-a3b` | 81% | 50% | 0.5% | 0.3% | 73 s | $0.005 |
| picker, no LLM | 77% | 46% | 0.5% | 2.7% | - | - |
| `deepseek/deepseek-v4.1-flash-1214` | 54% | 54% | - | - | 152 s | $0.013 |

"Checks passed" is the right verdict and dates. "All right" also needs gaps in the
case's range and no known bad cell, and is the better measure. These runs came before
the fixes below, so they don't reflect them.

After the fixes below, Luna on the same 13 cases, two runs each (22 and 24 December
2026): 98% checks passed, 62% all right, 0.5% bad cells, 0% clear lost, 43 s and
$0.0034 per search. One Fife run chose 16 June, which is clear but further from the
midpoint than 3 June. Every other miss is a few bad cells: haze in `borders_haze`,
shadow in `mull_shadow`, and cells in `cairngorms_two_dates`, `skye_partial` and
`harris_partial`. Of the 141 bad cells used, 98 were failed by the mask and cleared by
Luna, mostly with a clear of a large block or "all", and 39 more were next to such cells.
They are cloud shadow (north of the cloud, 1-2 cells away), wisps at cloud edges, and
haze that `check_haze` had flagged. Every one had been viewed closely. Replaying the
logged judgements with a rule that keeps mask-failed cells failed if they are within 2
cells of the agent's own bad cells or flagged by `check_haze`, unless named in a block
of at most 2 x 2, cut bad cells from 0.55% to 0.26% for 0.03% more clear ground lost.
Extending that to cells the mask passed lost 0.9-3.5% of clear ground. That rule is now
in `SearchSession` (26 December 2026, setting `cloud_ring_m`, 1 km), along with a check
that sends back an answer leaving out an unjudged date nearer the midpoint, or one the
picker shows to be better. A two-run Luna eval with both (26 December 2026, run
`20261226-150435-10306`) did worse than the replay predicted: 90% checks passed, 58% all
right, 0.4% bad cells, 0.7% clear lost, one search over the 60 tool-call limit, $0.0042
and 48 s per search. Fife was right both times. Luna adapted: in Skye it named 66-73
small blocks, including bad cells; in Mull it stopped clearing the mask's false alarms
(6.1% clear lost); in `cairngorms_clear` the haze flags on a clear date made it name about
40 cells, and the other run ran out of tool calls. So, on 26 December 2026, the haze part
of the rule was dropped, the ring was turned off by default (`cloud_ring_m: 0`; 1000 is
the value tried) and the agent's instructions no longer mention it. The midpoint check
stays. The ring is kept as a setting for the pipeline to use.

`docs/agentic-vs-rule-based.md` recommends a fixed pipeline: Python picks the blocks to
review, a vision model classifies them, and the picker builds the mosaic. The current
agent stays as a benchmark, and the second agent of step 5 waits. Claude agreed, with
changes: the pipeline needs the same rules round cloud and haze, it is compared with the
agent on the existing 17 cases before any held-out cases are made, and the improved
rules go inside the pipeline rather than being a fourth thing to evaluate. The user
has approved the rules below.

Plan from 26 December 2026, agreed with the user: build the pipeline first, as the
reliable core, then put an agent on top of it, so the project still teaches agentic
work. The agent's job is narrow and about the request, not pixels: either it handles
only the cases the pipeline can't settle (the two disagree, snow or cloud), or the
pipeline is one tool (`run_search(area, dates, settings)`) that a conversational agent
calls, reads and retries, for example by widening the dates. The second is preferred
and feeds the app in step 7. The current agent stays as the benchmark, and the agent
and pipeline are compared on the same evals for accuracy, reliability and cost.

Use Luna by default. DeepSeek is right on the cases it finishes, but on 6 of 13 it keeps
looking until it reaches a limit on calls or tokens, which counts as wrong. Before these
changes, `anthropic/claude-haiku-5.5` passed 73% in one run, and Qwen 92% over three.
Times leave out failed searches.

These scores use the cases as revised on 22 December 2026, after an independent review by
another model, checked by Claude and the user. Marks changed in eight cases, Skye and
Harris gained bad cells, and the `borders_haze` range is now 20-65%. `borders_haze` was
"impossible" until 21 December 2026, which every model failed. The user has confirmed
every cell Claude added: `skye_partial` L22:L23 and `harris_partial` Q20 and Z17 are
cloud, and in `cairngorms_two_dates` K17 (1 June) is cloud shadow and P6 (14 June) is
cloud. Pictures are in `evals/review/disputes/`. In `fife_bright_ground`, 16 June is clear
(bright ground, not cloud), but 3 June is the right answer as it is nearer the midpoint.

Four harder cases were added on 21 December 2026 and aren't agreed yet: `dumfries_town`,
`nevis_snow_cloud`, `islay_three_dates` and `caithness_shadow`. In one run each, Luna
passed 7 of 8 checks (it missed 31 July on Islay) and the picker 6 of 8. The picker's
weakness there is clear ground lost: 3-29% of the area, against 0-5% for Luna.

`docs/review-steps-1-4.md` is a review of steps 1-4, with ten findings. On 22 December
2026 these were fixed: 1 (judgements are locked, as tools run in threads), 2 (an answer
is sent back until every cell used, and every left-out date that could fill gaps, has
been viewed; the report says how many cells used weren't viewed closely), 4 (failed
reads of images in the dates give an "unknown" verdict; failed haze references are kept
apart; images missing assets count as failed), 5 (`all_right`, `unchecked_dates`, agreed
cases apart in `evals.compare`), 7 (the agent's dates go through the picker's redundancy
check) and 8 (the first date needs only one clear cell). Left for later: 3 (preview and
mosaic can take a cell from different tiles of one date, which are the same overpass),
6 (concurrent searches can overrun the spending limit by about one call each), 9 (area
percentages count part cells as whole) and 10 (CLI export of an agent search, for the
app in step 7). The survey cache format changed, so the next eval run reads every image
again.

The segmentation faults were two tools using one `shapely` shape in different threads
(see `Grid.in_aoi`). Tools can run at the same time, so anything they share must be safe
for that. Update this section as steps are finished.

## Decisions

- Pydantic AI for agents, FastMCP for tools, Phoenix for traces, Pydantic Evals
  for scoring, OpenRouter for models.
- Code does the measuring and mosaicking. LLMs judge images and make trade-offs.
- Each grid cell passes or fails. Cell size is a search setting, 500 m by default:
  on the first eval case 1 km cells threw away much more clear ground. The result is
  the passing cells, with failed cells shown as gaps. There is no overall cloud
  percentage threshold.
- Fewest dates wins, then closeness to the midpoint of the date range. Dates within
  1% of the uncovered area count as tied. A further date must add at least 1% of the
  area (it was any gap until 21 December 2026). Both are settings. The code applies
  this to the agent's answer too, and makes the agent judge a nearer date before
  leaving it out.
- Cells the mask fails within `cloud_ring_m` of cloud the agent marks only pass if the
  agent clears them by name, in blocks of at most 2 x 2. It is off (0) by default for
  the agent, which worked round it; 1 km is the value tried. `check_haze` flags don't
  hold cells back: they flag too many clear cells.
- No fixed limit on area: develop at 50 x 50 km or smaller, but design for all of
  Scotland (process in blocks, don't load everything into memory).
- No season or snow warnings, and no colour balancing.
- Downloads are RGB only. Use other bands only to help detect cloud or shadow.
- Store search results (area, dates, image IDs, which image covers where) in DuckDB
  spatial. Don't store imagery.

## LLM budget

Total development spend must stay under $50. Log tokens and cost for every LLM
call from the first one, start with the cheapest capable vision model, and estimate
the cost before running a full eval. Unit tests must not call an LLM.

Every call goes through `agents.spending.LoggedModel`, which writes to
`runs/llm_calls.jsonl` (gitignored; don't delete it) and stops at $5 in total unless
`LLM_LIMIT_USD` is set. Ask the user before raising it.

## CEDA imagery facts

Checked against the live archive unless marked otherwise.

- STAC collection `sentinel2_ard` at https://api.stac.ceda.ac.uk/. Useful assets:
  `cog`, `cloud`, `cloud_probability`, `topographic_shadow`. Older dates may be
  missing from STAC; `ceda_s2.find.FindS2` is the slower HTML fallback.
- Images are 10 m, EPSG:27700, uint16, nodata 0, reflectance x 1000.
- File band order: 1 Blue, 2 Green, 3 Red, 4-6 red edge, 7 NIR (B8), 8 B8A,
  9 SWIR1, 10 SWIR2. True colour is file bands 3, 2, 1, **not** 4, 3, 2.
  A 0-150 stretch works for display.
- `cloud` mask: 1 is cloud. 2 looks like cloud shadow (dark in blue and NIR), but
  this is not yet confirmed in JNCC's documentation. 0 is everything else.
- The COGs have overviews, so read previews at reduced resolution. All bands of a block
  are stored together, so reading more bands costs nothing extra. One connection is slow
  (about 5 s for 10 x 10 km at 10 m), so `image_search/reader.py` reads blocks in
  parallel, four per process, and keeps them in memory for each search.
- CEDA limits the request rate (HTTP 429), which is at least one cause of reads
  failing intermittently. Keep parallel reads low (4 images) and use few, large reads.
  Retry and report failures; never treat a failed read as "no coverage".
- `cloud` is also 0 outside the image, so always combine it with the `valid_pixels`
  asset (1 is valid).
- The mask gives false alarms on clear images: white fields, buildings, bare fields,
  pale high ground. It also misses thin haze and some cloud shadow.
- The brightness check (bright blue, from `eo-change-viewer`) is only a safety net for
  fog. It adds nothing to the mask on the eval cases, and it failed clear snow until
  pixels that SWIR shows to be snow were left out. It doesn't cause the false alarms in
  the Angus and Fife cases; the mask does.
- Snow and cloud look the same in true colour. Use the `snow` preview style (SWIR), where
  snow is cyan and most cloud is white or pink. Icy high cloud can look like snow. The
  agent must have this view as a tool.
- Haze raises the darkest blue in a cell. `check_haze` compares it with clearer dates,
  including up to three per tile from 60 days either side, which are never used in a
  result. It is evidence only: it misses some haze and flags some clear cells.
- CEDA sometimes drops catalogue connections too, so those searches are also retried.
- To tell haze from pale ground, compare dates: ground looks the same on each.
- Some images in the south-west also have a copy in the Irish grid (TM65). Skip those.
- First eval case: EPSG:27700 bounds 285000, 775000, 315000, 805000,
  2023-05-01 to 2023-06-30. 2023-05-30 is 0% cloud by the mask and is next to the
  midpoint; 2023-06-16 is also 0%.

## Related code

- `ceda_sentinel` (installed as `ceda_s2`, `ceda_stac`): search and download.
- `eo-change-viewer/`: gitignored clone of a private repo, for reference. Reuse its
  ideas for the map, rendering and brightness check. Don't edit, import or commit it.

## Development

- Work in the dev container (Python 3.14, project at `/app`). When adding a
  dependency, put it in `.devcontainer/requirements.txt` or `requirements-dev.txt`.
- Format with `black .`, check with `ruff check .`, test with `pytest`. Exclude
  `eo-change-viewer/` from all three when creating `pyproject.toml`.
- Mark tests that use the network as `integration` and leave them out by default.
- `.env` holds `OPENROUTER_API_KEY`. Never print, log or commit it.
- Ports: 8050 for the Dash app, 6006 for Phoenix.
