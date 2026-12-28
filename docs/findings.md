# What we learned from building an agentic image search

*26 December 2026. Covers steps 1-4 of the [plan](plan-for-review.md) and a fixed pipeline
tried afterwards.*

## Summary

This project was a way to learn agentic work and mainstream AI engineering. Finding
cloud-free satellite images was the test problem, not the goal.

- **As a learning project, it largely worked.** It covered agents, tools, evals, tracing,
  cost control and comparing models and designs, for $3.51 in model calls. The evals
  showed clearly what worked and what didn't.
- **As a product, it fell short.** The best agent chose the right dates in 96% of searches,
  against 77% for simple rules. But it couldn't reliably spot shadow and haze, so a person
  would still have to check its mosaics.
- **The test problem was part of the difficulty.** The accuracy limit was mostly how well
  models see small details in satellite images. Better agent design couldn't fix that, and
  solving it is a machine vision problem, outside the aim of this project.

## What we learned about building with agents

- **Build the evals first.** They showed that several sensible ideas, including the
  pipeline, didn't improve accuracy.
- **Choose the measure carefully.** "98% checks passed" sounded finished. Counting bad cells
  as well brought it down to 62%.
- **Always have a baseline without AI.** It showed what the model added, and where it did harm.
- **Change one thing at a time.** Twice we changed a rule and the prompt together, and
  couldn't tell which one mattered.
- **Let code enforce the rules.** Choosing dates, checking what was viewed and limiting
  spending were all more dependable in code than in a prompt.
- **Expect ordinary software faults too.** Tools running at the same time caused crashes and
  lost judgements until shared state was locked.
- **The frameworks worked.** Pydantic AI, FastMCP, Phoenix, Pydantic Evals and OpenRouter
  were all used for real work, for $3.51 in model calls (2,931 calls).

## What it covered of mainstream AI engineering

| Topic | Covered? | Through |
|---|---|---|
| Agent loop with tools, over MCP | Yes | Pydantic AI, FastMCP |
| Structured output, validation and retries | Yes | Pydantic AI output validators |
| Evals, baselines and repeat runs | Yes, in depth | Pydantic Evals, 17 cases |
| Tracing | Yes | Phoenix |
| Cost logging and limits | Yes | `agents/spending.py` |
| Comparing models | Yes | Six models through OpenRouter |
| Agent against fixed workflow | Yes | `agents/searcher.py`, `agents/pipeline.py` |
| Several agents working together | No | Planned as step 5 |
| Conversation, memory and approval by a person | No | - |
| Retrieval from documents or data (RAG) | No | - |
| Deployment, monitoring in use, evals in CI | No | - |
| Security, such as prompt injection | No | - |

## What was built

| Part | Where | State |
|---|---|---|
| Search, reading, cell statistics, previews, mosaics | `image_search/` | Working |
| Rule-based picker, no AI | `image_search/picker.py` | Working |
| 17 eval cases, 13 agreed, with scoring and comparison | `evals/` | Working |
| Agent with tools | `agents/searcher.py` | Working; best overall result |
| Fixed pipeline with a vision reviewer | `agents/pipeline.py` | Working; no more accurate |
| Second agent, app, download, search history | Plan steps 5, 7 and 8 | Not started |

The area is divided into 500 m cells, and each passes or fails. The rules are: use the fewest
dates, then those nearest the midpoint of the date range. Code does all the measuring and
builds the mosaic. The model only judges pictures and, in the agent, chooses dates.

## Results

All on the 13 agreed cases. "All right" needs the right verdict and dates, gaps in the
expected range and no known bad cell. "Clear lost" is clear ground left as gaps, beyond
the range allowed.

| Approach | Runs per case | Right dates | All right | Bad cells | Clear lost | Time | Cost per search |
|---|---|---|---|---|---|---|---|
| Picker, no AI | 1 | 77% | 46% | 0.5% | 2.7% | - | none |
| Agent, Luna | 2 | 96% | **62%** | 0.5% | 0% | 43 s | $0.0034 |
| Agent, Luna, stricter rules near cloud | 2 | 96% | 58% | 0.4% | 0.7% | 48 s | $0.0042 |
| Pipeline, Luna, first version | 2 | 100% | 54% | 0.5% | 0.2% | 30 s | $0.0032 |
| Pipeline, Luna, second version | 1 | 85% | 46% | 1.0% | 0% | 31 s | $0.0040 |

Two Sonnet 5.5 results aren't directly comparable with these:

- As the agent, before later fixes: 65% all right, 0.1% bad cells, 1.2% clear lost,
  $0.047 per search.
- As the pipeline's reviewer, one run on only the six cases Luna had missed: 2 of 6 all
  right, 0.3% bad cells, 0.7% clear lost, $0.07 per search.

Luna is `openai/gpt-6-luna`. Of the other models tried as the agent, Qwen passed fewer checks
and DeepSeek often kept looking until it hit a limit.

### Where AI helped and where it didn't

| Case | Picker | Agent, Luna (two runs) |
|---|---|---|
| Angus, bright fields | Wrong dates, 8.7% clear lost | All right |
| Fife, bright fields | Wrong dates, 2.1% clear lost | Right once; the other run chose a later clear date |
| Cairngorms, snow | 22.2% clear lost | All right |
| Cairngorms, two dates | 5.3% bad cells | 1.8% bad cells |
| Mull, cloud shadow | 1.6% bad cells, 2.1% clear lost | 2.2% bad cells, none lost |
| Skye, partly clear | 0.2% bad cells | 1.8% bad cells |
| Borders, haze | All right | 1.2% bad cells |

AI corrects the mask where the mask is too strict. Where the problem is haze or shadow, it
often makes the result worse, by clearing cells the mask was right to fail.

## What we learned about the models

1. **They don't inspect every cell.** In the pipeline's first run, 53 of the 128 bad cells
   used had been passed by the mask, and Luna said nothing about them. Most were shadow in
   Mull. Sonnet also missed 21 there.
2. **They follow text more than pictures.** When the prompt listed cells with possible haze,
   Luna called 73% of them bad, including clear snow. Without the list, it missed real haze.
3. **Rules they can see change what they do.** Told that cells near cloud had to be cleared by
   name, the agent named 66-73 small blocks in Skye, bad cells included. In Mull it stopped
   correcting the mask, and one search ran out of tool calls.
4. **A replay isn't a test.** Replaying old answers predicted that rule would halve the bad
   cells (0.55% to 0.26%). The real run gave 0.4%, and lost more clear ground. The replay for
   the pipeline's second version also predicted an improvement that didn't appear, though
   the prompt changed at the same time.
5. **A fixed workflow is quicker and never ran out of calls,** but it isn't more accurate.
   In its first version, repeat runs also agreed closely.
6. **A better model helps, at a price.** Sonnet used fewer bad cells but lost more clear
   ground, at 14-18 times the cost of Luna.

## What we learned about the imagery

- **The archive mask is wrong in both directions.** It fails pale fields, buildings, sand and
  snow, and passes thin haze and some shadow.
- **Mean cloud by the mask is a good first filter.** Dates in right answers averaged at most
  36% cloud and shadow; most useless ones averaged 54-100%.
- **Shadow is the hardest problem.** It is usually one or two cells north of cloud. Rejecting
  everything near cloud would remove most of it, but loses about 4% of clear ground.
- **Dark blue, compared with a clearer date, is useful evidence of haze,** but not proof.
- **Snow needs an infrared view,** as it looks like cloud in true colour.
- **CEDA limits request rates.** Reads need retries, and a failed read must never be
  reported as no coverage.

The details are in [CLAUDE.md](../CLAUDE.md).

## How far to trust this

- **The sample is small.** With 13 cases run twice, 62% against 54% is a difference of two
  searches out of 26. The ranking of the AI approaches isn't settled.
- **The cases were also used for development.** Nothing was tested on new areas, so results
  elsewhere could be worse.
- **Labels cover known problems only.** Bad cells that nobody marked aren't counted.
- **"All right" is strict.** One known bad cell fails a search. Allowing up to 1% bad cells
  and 1% clear lost, the agent gets 73% and the picker 54%.
- **Not every idea was tried,** such as smaller blocks, larger pictures, asking only about
  shadow, or several models voting.

## Options from here

1. **Stop here and start a project that suits the goal better (recommended).** Pick a problem
   where language models are already strong, such as text, documents, code or data, and
   where right answers are cheap to check. Then the work goes into the agent, not into the
   model's eyesight. Choose one that covers the "No" rows above. The habits and much of
   the setup carry over: the evals, spending log, tracing and baseline comparison.
2. **Add a conversational agent on top, as a short final step.** The search becomes one tool,
   and the agent handles requests such as "find Skye in June, and widen the dates if you
   have to". This would teach planning, conversation and asking the user, and doesn't
   depend on better image checking. Its reports must say that mosaics need checking.
3. **Keep improving the image checking.** Not recommended, as it leads into earth observation
   and machine vision. If someone does take it up, a specialist cloud and shadow model
   (such as OmniCloudMask, not tested here) is a better place to start than more prompts.

## Reproducing the results

Saved runs are in `runs/evals/`, which is not in git, so keep a copy if they matter.
`python -m evals.compare RUN ...` scores them again at no cost.

| Result | Runs |
|---|---|
| Agent, Luna | `20261222-103047-42621`, `20261224-123521-1456` |
| Agent, stricter rules | `20261226-150435-10306` |
| Pipeline, first version | `20261226-194758-37596` |
| Pipeline, second version | `20261226-200342-41779` |
| Pipeline, Sonnet, six cases | `20261226-200743-42634` |

The picker's scores come from `python -m evals.run`, which uses no model.
