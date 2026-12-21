# Agentic image search: plan

**Approach:** code does the measuring and mosaic building. The LLMs judge images and make trade-offs. Start with a command-line agent and evals; add the app once the agent works.

## What I tested (30 x 30 km, Cairngorms, May-June 2023)
- The CEDA search found 14 images in 0.5 s. Reading all of them at 100 m, plus their full-resolution cloud masks, took 11 s.
- 30 May was 0% cloud and is next to the midpoint, so it makes a good first eval case.
- Mask value 2 looks like cloud shadow (dark in blue and NIR). The existing code doesn't appear to use it. I'd confirm it with JNCC's guide.
- One image failed to open, though its file responded when I checked later. Failed reads must be retried and reported, never counted as "no coverage".

## Steps
1. **Imagery tools, no LLM:** search, cloud/shadow/brightness statistics on a 1 km grid, previews, clip and mosaic. Reuse `ceda_sentinel`.
2. **Baseline, no LLM:** a greedy picker that favours few dates, then closeness to the midpoint. The agent has to beat this.
3. **Eval set:** about 10 areas with answers you agree: easy, needs a mosaic, impossible, snow, haze, and crossing tiles.
4. **One agent:** give it the tools through an MCP server. It views labelled previews, rejects bad grid cells, asks for a new mosaic, then accepts it or reports the gaps.
5. **Two roles:** a stronger coordinator and a cheaper vision reviewer. Keep the split only if evals show it helps.
6. **Compare models** on OpenRouter: coverage, missed cloud, number of dates, days from midpoint, time and cost.
7. **App:** Dash Leaflet with draw/upload, progress, mosaic, report and GeoTIFF download.
8. **Search history:** DuckDB spatial stores the area, dates, image IDs and which image covers where, so a past mosaic can be rebuilt without storing pixels.

## Suggested tools
- **Pydantic AI** for agents, **FastMCP** for tools, **Phoenix** for traces, **Pydantic Evals** for scoring. LangGraph is the main alternative: more explicit orchestration, more code.
- Working mosaics are temporary Cloud Optimised GeoTIFFs. Previews are read at low resolution; 10 m pixels only for the final result.
- Hard limits on steps, images and cost per search.

## Questions for you
1. Pydantic AI, or LangGraph for wider industry exposure? I suggest Pydantic AI.
A: Pydantic AI
2. What is the largest search area? I suggest 50 x 50 km to start.
A: We do not restrict, up to whole of Scotland in the end, but we only need 50 by 50 km or smaller for development.
3. How much remaining cloud is acceptable? I suggest under 1% overall, with gaps shown.
A: If we are taking a grid approach I think each grid either passes or fails. Result is just the outcome of this.
4. Is one extra date worth it to get closer to the midpoint? I suggest no: fewest dates wins.
A: Yes fewest dates wins.
5. Should seasons be allowed to mix, and does snow count as a failure? I suggest warning about both.
A: Too ambiguous - user will know the risks in Scotland depending on months selected for search.
6. Should colours be balanced across joins? I suggest display only, with original values in the download. 
A: I would not balance on either.
7. What do you want to spend per search, and in total on evals?
A: I don't want to spend more than $50 on developing this - we need to get early site on tokens used / costs incurred based on cheapest capable LLM
8. The "Download tiff" section stops at "We can assume we are". What was the rest?
A: We can assume we are working just downloading RGB bands as a proof of concept -only introduce other bands initially if part of checking for cloud/shadow.
