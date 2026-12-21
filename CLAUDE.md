# Agentic image search

Finds cloud- and shadow-free Sentinel-2 coverage of an area and date range from
the CEDA archive, building a mosaic where no single image is clear, or reporting
that it isn't possible. It is also a project for learning agentic tooling, so
prefer standard frameworks over bespoke code.

- `docs/inital_description.md`: the original brief.
- `docs/plan-for-review.md`: the plan, with the user's answers (lines starting `A:`).
  The answers override the suggestions above them.

## Git

Never commit or push, and don't offer to. The user does all commits and pushes.
Leave changes in the working tree and say what changed.

## Status

Only the dev container and docs exist. Next is step 1 of the plan: imagery tools,
with no LLM. Update this section as steps are finished.

## Decisions

- Pydantic AI for agents, FastMCP for tools, Phoenix for traces, Pydantic Evals
  for scoring, OpenRouter for models.
- Code does the measuring and mosaicking. LLMs judge images and make trade-offs.
- Each grid cell (1 km to start) passes or fails. The result is the passing cells,
  with failed cells shown as gaps. There is no overall cloud percentage threshold.
- Fewest dates wins, then closeness to the midpoint of the date range.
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
- The COGs have overviews, so read previews at reduced resolution.
- Reads fail intermittently. Retry them and report failures; never treat a failed
  read as "no coverage".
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
