# Sentinel-2 image search review through step 4

22 December 2026 · [Original objectives](inital_description.md) · [Plan and decisions](plan-for-review.md)

**Keep the single agent for now.** It recovers clear ground that the mask rejects, especially over snow and bright fields. It can also return cells that were rejected, never inspected closely, or inspected on a different tile. Fix those paths and measure the resulting mosaic before adding a second agent.

| Step | Assessment |
| --- | --- |
| 1. Imagery tools | Substantially met. CEDA search, validity checks, cloud and shadow statistics, labelled RGB and SWIR previews, clipping and blockwise RGB GeoTIFF output work. The configurable 500 m default fits the cell-based decision. |
| 2. Greedy baseline | Useful and reproducible. It combines tiles by date and uses midpoint distance to break ties. Two selection rules differ between the picker and agent. |
| 3. Evaluation set | Meets the planned breadth. [17 cases](../evals/cases.yaml) cover all requested categories, with 13 marked agreed. The headline score understates contamination. |
| 4. One agent | Partly met. Pydantic AI, FastMCP, Phoenix and Pydantic Evals are integrated. The visual review is optional in practice, and only the picker has a general search command. |

## Does the agent beat the picker?

On the **13 agreed cases**, Luna improved date and verdict accuracy and reduced excess gaps. It also used more cells marked bad on average. Sonnet used fewer marked cells than either alternative but left more excess gaps than Luna. Each model ran twice per case. Neither sample establishes reliable cloud-free coverage.

| Method | Date and verdict checks passed | Mean share of cells used despite bad labels | Mean excess gaps | Searches meeting all four criteria |
| --- | ---: | ---: | ---: | ---: |
| Greedy picker | 76.9% | 0.54% | 2.70% | 6/13 |
| Luna | 96.2% | 0.90% | 0.23% | 14/26 |
| Sonnet | 94.2% | 0.08% | 1.22% | 17/26 |

The last column is a diagnostic for this review. It requires the expected verdict, an accepted date set, gaps within the case's range and zero known bad cells used. Both means are percentages of all requested cells, averaged across cases. Excess gaps measure only the amount above the allowed maximum. The labels cover known problems, so zero recorded errors cannot certify every pixel.

## Ten findings in priority order

P1 findings can invalidate a result or the evidence used to accept it. P2 findings affect spending, selection, reporting or usability.

### 1. P1 · Concurrent judgements can undo cloud rejections

[`SearchSession.judge`](../agents/session.py#L219-L223) reads and replaces shared NumPy masks without locking. On a fully passing 100 × 100 grid marked viewed, I sent four simultaneous FastMCP `judge_cells` calls for the same date, each rejecting a different 25-column strip. All four returned successfully. In one run only 7,500 cells became gaps, leaving 2,500 rejected cells eligible for the mosaic.

**Fix and test.** Serialize judgement updates per session and let mosaic readers take a consistent snapshot. Repeat the four-call test through MCP and require 10,000 gaps every time. Also check that a concurrent clear cannot override a rejection without an explicit reset.

### 2. P1 · An agent can accept or dismiss the whole area without looking

[`judge`](../agents/session.py#L211-L218) checks close views only for explicit clear overrides. The [answer validator](../agents/searcher.py#L93-L99) accepts any dates that assemble, including an empty list. With a scripted model and 400 passing cells, I got both full coverage and no coverage in separate runs with zero pictures. In saved Qwen run `cairngorms_clear #fd76`, 2,203 of 3,600 selected cells had no saved view within the prescribed 20 × 20 limit.

**Fix and test.** Validate the final selection against close views and recorded haze checks for each source. Return missing blocks for review. Require an explanation for unused passing candidates and report an incomplete review if the tool budget runs out. Test immediate full and empty answers with the scripted model.

### 3. P1 · The preview and mosaic can use different tiles for the same cell

The [preview](../image_search/preview.py#L49-L66) takes the first nonzero pixels. [Assembly](../image_search/picker.py#L98-L109) prefers the tile with more passing cells. [Overrides](../agents/session.py#L54-L60) apply to every valid tile on the date. With two overlapping synthetic tiles that both failed A1, I viewed tile A and cleared A1. The mosaic used tile B there. [The mosaic tools](../agents/tools.py#L99-L116) return text, so the agent cannot inspect the actual join.

**Fix and test.** Record which image supplied each reviewed cell, bind overrides to that image and render the proposed mosaic from its exact `Pick.choice`. Use distinct colours in the overlap test and require the reviewed source to match the exported RGB.

### 4. P1 · Failed reads can earn a correct “impossible” verdict

The [survey](../image_search/stats.py#L132-L153) records failures but combines search images and optional haze references. [Missing assets](../image_search/archive.py#L82-L86) are skipped before the survey. The [verdict and scorer](../evals/schema.py#L51-L103) ignore failures. I simulated an empty `orkney_impossible` output with eight failed images. It passed both checks and received zero penalties. The CLI warning does not prevent this.

**Fix and test.** Propagate skipped and unreadable candidate IDs separately from reference failures. Test three outcomes. All candidates failing should yield an indeterminate result, a missing reference should weaken haze evidence only, and a fully read cloudy search can support an “impossible” verdict.

### 5. P1 · The headline score rewards contaminated mosaics

[`checks passed`](../evals/compare.py#L17-L18) counts only verdict and date set. Of 24 Luna answers passing both, **10 used marked bad cells**. In `cairngorms_two_dates #af71`, the report claimed 398 clear cells, but 45 of 400 were marked bad on their selected dates. Both checks passed. The [scorer](../evals/schema.py#L86-L103) also treats dates without bad-cell annotations as contributing zero known errors.

**Fix and test.** Report the four-criterion result above alongside the individual metrics, separate agreed and provisional cases, and show which selected dates lack review labels. Swap a clear cell for a known cloudy one while keeping dates and gap count fixed. The overall result should fail.

### 6. P2 · Concurrent searches can exceed the spending limit

[`LoggedModel.request`](../agents/spending.py#L71-L102) checks the shared log before calling the provider and locks only the append. The [runner](../evals/run.py#L125-L128) starts two cases concurrently. With a $0.05 limit, two simultaneous mock calls costing $0.05 each both succeeded and logged $0.10. The [agent limits](../agents/searcher.py#L54-L57) bound requests, tools and tokens, but lack per-search dollar and image caps.

**Fix and test.** Reserve a conservative cost before each request in a transaction shared across processes, then reconcile actual usage. Count image panels separately. Keep the $5 default and $50 development ceiling. Test two workers competing for the last allowance and a comparison containing three images.

### 7. P2 · The agent can keep a redundant date

[`SearchSession.mosaic`](../agents/session.py#L246-L260) measures cells assigned to a date, which can include cells another date could cover. In a 400-cell test, A covered the first 200, B the last 200 and C the first 150 of each half. The agent path kept C, A and B because each received cells. The [picker](../image_search/picker.py#L75-L81) correctly removed C. Both covered all 400 cells.

**Fix and test.** Share the picker's redundancy check with final assembly. Remove dates whose loss leaves coverage unchanged, considering the furthest from the midpoint first. Require two dates for this fixture across all input orders.

### 8. P2 · The picker discards the only usable date on sparse searches

The [minimum gain](../image_search/picker.py#L59-L66) applies even to the first date. I supplied one image with three passing cells out of 400. The picker required four, returned none and triggered the [CLI message](../image_search/__main__.py#L50-L56) “No date has a clear cell”. The agent's final assembly retained all three. The documented 1% rule applies to a *further* date.

**Fix and test.** Require one passing cell for the first date and apply the configured minimum to additions. Test three cells as the only coverage and as an incremental gain. Report policy exclusions separately from cells that failed inspection.

### 9. P2 · Reported area can be far from actual clipped coverage

[`Grid.in_aoi`](../image_search/grid.py#L115-L137) includes every touched cell with positive overlap. [Session percentages](../agents/session.py#L66-L92) give each equal weight. A 510 × 500 m rectangle spanning 10 m of A1 and all 500 m of B1 reported 50% passing when only A1 passed. The [clipped output](../image_search/mosaic.py#L42-L46) covered just 1.96% of the requested area.

**Fix and test.** Keep the binary cell decisions. Label cell fractions explicitly and compute area percentages from the same clipped pixel footprint used in export. Test this rectangle and a polygon with a hole against the written raster.

### 10. P2 · The command line cannot export an agent-reviewed search

[`python -m image_search`](../image_search/__main__.py#L32-L59) only offers the greedy pick for export. [Agent execution](../evals/run.py#L104-L124) accepts named eval cases and [saves cells by date](../evals/run.py#L33-L43), losing tile identity. A user cannot supply arbitrary bounds and dates and obtain the agent's inspected GeoTIFF from the documented commands.

**Fix and test.** Add an opt-in agent mode to the existing CLI, keep the free picker as default, and pass the final `Pick` directly to the writer. Derive dates, counts and gaps from that same pick. Use a scripted rejection of one passing cell and verify the report and exported gap agree.

## Verification

The default suite passed all 87 tests. The separate live CEDA integration test, Ruff and Black checks also passed. I ran `python -m evals.run` on all 17 cases and restricted the comparison above to `agreed: true`. I rescored local runs `20261221-162441-*` (Luna) and `20261221-163238-*` (Sonnet) against the current labels. The saved runs and pictures are local, gitignored evidence. I used synthetic fixtures and stand-in models for the failure cases. No paid model calls were made. The proposed regression tests are recommendations.
