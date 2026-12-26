# How much autonomy does Sentinel-2 image search need?

*Recommendation based on the 24 December 2026 evaluation review*

Keep the vision model and test a pipeline where Python decides which images
to review, when to stop and how to build the mosaic. Retain the current agent
as a benchmark and a way to explore agentic tooling. Defer the second agent
in [step 5 of the project plan](plan-for-review.md) until the first agent
shows a measurable advantage over a fixed review process.

The strongest evidence for AI is its ability to recover clear ground that
the archive mask rejects. The open question is whether letting the model
choose what to investigate produces cleaner mosaics than giving it a
consistent set of image comparisons.

## What the evaluations show

The comparison uses the 13 agreed [evaluation cases](../evals/cases.yaml).
The [rule-based picker](../image_search/picker.py) ran once per case on cached
surveys. The agent results come from two saved Luna runs per case, on 22 and
24 December 2026. Both approaches were scored with the same
[evaluation criteria](../evals/schema.py).

| Measure | Rule-based picker | Luna agent |
|---|---:|---:|
| Correct coverage verdict | 77% (10/13) | 100% (26/26) |
| Correct dates | 77% (10/13) | 96% (25/26) |
| Passed all criteria | 46% (6/13) | 62% (16/26) |
| Mean share of area covered by known bad cells | 0.5% | 0.5% |
| Mean gap area beyond the allowed range | 2.7% | 0.0% |

The agent took a median of 43 seconds per search after the initial survey,
including preview reads. Model calls cost roughly $0.003 per search. The
picker makes no model calls. Its runtime was not measured in this comparison.

The headline **98% checks passed** averages the agent's verdict and date
scores. A result passes all criteria only if it also has gaps within the
expected range and uses no cell marked as cloudy, hazy or shadowed. That
stricter measure is more useful for deciding whether to trust a mosaic.

The sample is small, and the labels cover only known problems. A zero for
excess gaps means the result stayed within the upper gap allowance. It
doesn't guarantee that every clear cell was recovered.

### Where visual review helped

| Case | Picker | Agent across two runs |
|---|---|---|
| Angus bright ground | 3 dates, 10.7% gaps | 1 date, no gaps |
| Fife bright ground | 2 dates, 4.1% gaps | 1 date, no gaps |
| Cairngorms snow | 24.2% gaps | 0.8% gaps |
| Cairngorms two-date mosaic | 5.25% known bad cells | 1.25–2.25% known bad cells |

Angus illustrates why the reviewer should see promising dates even when the
mask rejects much of the scene. Recognising bright farmland as clear ground
made it possible to cover the area with one acquisition. In Fife, both runs
found a clear date, but one chose 16 June over 3 June, which was closer to
the midpoint. Python can apply that preference consistently once the
classifications are available.

### Where overrides introduced risk

| Case | Picker, known bad cells | Agent, known bad cells across two runs |
|---|---:|---:|
| Mull shadow | 1.56% | 1.81–2.56% |
| Borders haze | 0% | 0.44–2.00% |
| Skye partial coverage | 0.22% | 0.22–3.44% |

On Skye, one run reduced gaps from 22.2% to 11.8% while increasing the
share of known bad cells from 0.22% to 3.44%. The
[search instructions](../agents/searcher.py) explicitly prefer a gap to a
bad cell. Measure contamination first so that filling gaps cannot hide
this trade-off.

### What choosing the dates contributed

An offline replay took the dates from each saved agent answer and rebuilt
the mosaic with the original cell classifications. It used the same
[session logic](../agents/session.py) for dropping redundant dates.

| Approach | Passed all criteria |
|---|---:|
| Rule-based picker | 46% (6/13) |
| Agent-selected dates with original cell classifications | 54% (14/26) |
| Full agent with cell overrides | 62% (16/26) |

The dates alone captured some of the gain. The agent chose those dates
after seeing images, so this replay cannot establish how much freedom the
model needs. The missing comparison is a fixed review workflow with access
to the same visual evidence.

## Proposed workflow

1. **Measure each date in Python.** Use the existing
   [cell statistics](../image_search/stats.py) for valid coverage, cloud,
   shadow, brightness and snow. Build an initial mosaic with the picker.
2. **Select blocks for review.** Include both likely false alarms and cells
   that passed the mask despite evidence of haze or nearby cloud shadow.
   Prioritise rejected blocks that could eliminate an extra acquisition date.
3. **Ask the vision model to classify cells.** Provide labelled, side-by-side
   views of the same ground on different dates. Include a shortwave infrared
   view where snow is plausible. Request cell IDs, a clear, bad or uncertain
   judgement, and a short reason. Leave doubtful cells as gaps.
4. **Rebuild the mosaic in Python.** Validate the judgements against the
   viewed blocks and valid pixels. Run the picker again to apply the rules
   for coverage, date count and proximity to the midpoint.
5. **Check the final mosaic.** Review a sample of cells that passed without
   intervention to catch blind spots in the selection rules. Record overrides,
   remaining gaps and failed reads alongside the result.

The main risk is missing a problem because the rules never requested a
review. Compare the spot checks with full visual review on held-out cases
before relying on selective review at larger scales.

## Why scale matters

At the default 500 m cell size, a close view of 20 × 20 cells covers
10 × 10 km. Reviewing a square area in full takes the following number of
non-overlapping blocks for each date.

| Search area | Cells | Close-view blocks per date |
|---|---:|---:|
| 10 × 10 km | 400 | 1 |
| 30 × 30 km | 3,600 | 9 |
| 50 × 50 km | 10,000 | 25 |
| 100 × 100 km | 40,000 | 100 |

The [current agent](../agents/searcher.py) is instructed to inspect all
chosen dates closely and has a limit of 60 tool calls per search. A view can
compare several dates for one block. Even so, a full close review of one
100 × 100 km scene exceeds the limit. A fixed pipeline could batch independent
reviews and reuse classifications for overlapping searches.

## Experiment before adding a second agent

Compare four approaches on new areas and dates that were held out during
development. Give each approach the same source imagery and measurements.
Use the same vision model and comparable review budgets for the two AI
approaches.

| Approach | Question it answers |
|---|---|
| Current picker | How well do the existing rules work? |
| Enhanced picker with temporal and spectral checks | How much can better rules recover? |
| Picker with targeted visual review | What does vision add under a fixed workflow? |
| Current autonomous agent | Does choosing its own investigations improve the result? |

Rank results first by known contamination, then by usable coverage, number
of dates and distance from the midpoint. Repeat the model runs and report
variation, failures, elapsed time and cost. Include larger searches and
cases with thin haze, cloud shadow, snow and bright ground.

Prefer the simpler workflow if quality is comparable. Keep autonomous
search for difficult cases if it consistently produces cleaner mosaics or
recovers more clear ground at the same contamination level. The existing
agent remains useful for the [project's learning goals](inital_description.md)
regardless of which workflow is used in the app.
