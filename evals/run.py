"""Score the greedy picker, an agent or the pipeline on the cases.

`python -m evals.run [case ...]` scores the picker and uses no LLM. Adding
`--model NAME` scores the agent with an OpenRouter model, which costs money. Adding
`--pipeline` too scores the fixed pipeline with that model instead.
"""

import argparse
import asyncio
import faulthandler
import json
import logging
import os
import time
import uuid
from datetime import datetime

import numpy as np
from dotenv import load_dotenv

from agents import pipeline, searcher
from agents.searcher import openrouter
from agents.session import SearchSession
from agents.spending import LOG, read_log, total
from agents.tracing import start_tracing
from evals.schema import SearchOutput, load_cases
from evals.surveys import cached_survey
from image_search.grid import cell_name
from image_search.picker import pick_dates

logger = logging.getLogger(__name__)
RUNS = LOG.parent


def to_output(pick, grid, failed=0, report=""):
    cells = {}
    for index, image in enumerate(pick.images):
        names = [cell_name(r, c) for r, c in np.argwhere(pick.choice == index)]
        cells.setdefault(image.date, []).extend(names)
    return SearchOutput(
        cells=cells,
        total_cells=int(grid.in_aoi().sum()),
        failed_images=failed,
        report=report,
    )


def greedy(inputs):
    result = cached_survey(inputs, workers=2)
    pick = pick_dates(
        result.stats, inputs.grid, inputs.settings, inputs.start, inputs.end
    )
    return to_output(pick, inputs.grid, len(result.failed))


def agent_task(model_name, cases, run, approach=searcher):
    """`approach` is the module whose `search` to score."""
    names = {case.inputs.model_dump_json(): case.name for case in cases}

    async def agent(inputs):
        case = names[inputs.model_dump_json()]
        # The same name is in the spending log, to link a trace with its cost.
        name = f"{case} #{uuid.uuid4().hex[:4]}"
        record = {"case": case, "name": name, "model": model_name}
        record["approach"] = approach.__name__.rpartition(".")[-1]
        try:
            output, seconds = await one_search(inputs, name, record | {"run": run})
        except Exception as e:
            save(run, record | {"error": repr(e)})
            raise
        answer = output.model_dump(mode="json")
        save(run, record | {"output": answer, "seconds": seconds})
        return output

    async def one_search(inputs, name, details):
        result = await asyncio.to_thread(cached_survey, inputs, 2)
        session = SearchSession(
            result,
            inputs.grid,
            inputs.settings,
            inputs.start,
            inputs.end,
            RUNS / "pictures" / run / name.replace(" #", "_"),
        )
        # The first measurement of an area is left out, as it is cached after that.
        # Reading images for the previews is included.
        started = time.monotonic()
        pick, report = await approach.search(
            session, openrouter(model_name, name), name, details
        )
        seconds = round(time.monotonic() - started, 1)
        for judgement in session.judgements:
            logger.info("%s: %s", name, judgement)
        output = to_output(pick, inputs.grid, len(result.failed), report)
        return output, seconds

    return agent


def save(run, record):
    """Add one search to the run's file as it finishes, so that a crash loses little."""
    path = RUNS / "evals" / f"{run}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(record) + "\n")


def main():
    # If Python itself crashes, print where.
    faulthandler.enable()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*")
    parser.add_argument("--model", help="OpenRouter model for the agent")
    parser.add_argument(
        "--pipeline", action="store_true", help="Score the pipeline, not the agent"
    )
    parser.add_argument("--repeat", type=int, default=1, help="Times to run each case")
    args = parser.parse_args()
    if args.pipeline and not args.model:
        parser.error("--pipeline needs --model")
    logging.basicConfig(level=logging.ERROR)
    logger.setLevel(logging.INFO)
    dataset = load_cases(args.cases)
    task = greedy
    if args.model:
        load_dotenv()
        print(
            "Tracing to Phoenix" if start_tracing("evals") else "Phoenix isn't running"
        )
        # The process ID keeps runs started together apart.
        run = f"{datetime.now():%Y%m%d-%H%M%S}-{os.getpid()}"
        print(f"Run {run}, saved in {RUNS / 'evals'}")
        approach = pipeline if args.pipeline else searcher
        task = agent_task(args.model, dataset.cases, run, approach)
    # Two cases of two images each stays within CEDA's request limit.
    report = dataset.evaluate_sync(
        task, max_concurrency=2, progress=False, repeat=args.repeat
    )
    report.print(include_durations=False)
    for case in report.cases:
        dates = ", ".join(f"{d} ({len(c)})" for d, c in case.output.cells.items())
        print(f"{case.name}: {dates or 'no dates'}; gaps {case.output.gap_pct:.1f}%")
        if case.output.failed_images:
            print(f"  {case.output.failed_images} images could not be read")
        if case.output.report:
            print(f"  {case.output.report}")
    for failure in report.failures:
        print(f"{failure.name} FAILED: {failure.error_message}")
    if args.model:
        calls = read_log()
        new = [c for c in calls if c.get("pid") == os.getpid()]
        tokens = sum(c["input_tokens"] + c["output_tokens"] for c in new)
        print(f"{len(new)} LLM calls, {tokens} tokens, ${total(new):.4f}.")
        print(f"Spent so far: ${total(calls):.4f}")


if __name__ == "__main__":
    main()
