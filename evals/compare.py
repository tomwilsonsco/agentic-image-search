"""Summarise saved agent runs: `python -m evals.compare RUN [RUN ...]`.

A run is a file in `runs/evals/`, or its name. Answers are scored again each time, so
this follows changes to the cases. Several are pooled, so a set of runs
started together can be read as one.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from evals.run import RUNS
from evals.schema import SearchOutput, load_cases, score_output

CHECKS = ("right_verdict", "right_dates", "all_right")
SCORES = ("extra_dates", "clear_lost", "gaps_missed", "bad_cells_used")


def score(record, cases):
    """Score a saved answer against the cases as they are now."""
    case = cases[record["case"]]
    output = SearchOutput.model_validate(record["output"])
    return score_output(output, case.inputs, case.metadata)


def load(names):
    """Results and failures by case, and the names of the agreed cases."""
    cases = {c.name: c for c in load_cases().cases}
    results, failed = defaultdict(list), defaultdict(list)
    for name in names:
        path = Path(name)
        if not path.exists():
            path = next((RUNS / "evals").glob(f"{name}.json*"))
        text = path.read_text()
        if path.suffix == ".jsonl":
            records = [json.loads(line) for line in text.splitlines()]
        else:
            # Runs before 21 December 2026, 16:00 were saved as one document.
            data = json.loads(text)
            records = data["cases"] + data["failed"]
        for record in records:
            if "error" in record:
                failed[record["case"]].append(record["error"])
            else:
                scores = score(record, cases)
                results[record["case"]].append(record | {"scores": scores})
    agreed = {name for name, case in cases.items() if case.metadata.agreed}
    return results, failed, agreed


def _means(rows, label):
    checks = [mean(r[0][k] for r in rows) for k in range(len(CHECKS))]
    text = f"{label:22}      " + " ".join(f"{c:6.0%}" for c in checks) + " "
    if scored := [r[1] for r in rows if r[1]]:
        means = [mean(m[k] for m in scored) for k in range(len(SCORES))]
        text += " ".join(f"{m:6.1f}" for m in means)
    return text


def summary(results, failed, agreed=None):
    """Failed attempts count as wrong on every check, but have no other scores.

    `all` needs the right verdict and dates, gaps in range and no known bad cell.
    Means are given for the agreed cases and the rest apart, if `agreed` is given.
    """
    lines = [
        f"{'case':22} runs verdict dates    all  extra   lost missed    bad "
        "(lowest-highest)"
    ]
    rows = {}
    for case in sorted(set(results) | set(failed)):
        done = [c["scores"] for c in results[case]]
        n = len(done) + len(failed[case])
        row = [mean([*(s[k] for s in done), *[0] * len(failed[case])]) for k in CHECKS]
        mark = "" if agreed is None or case in agreed else "*"
        text = f"{case + mark:22} {n:4} " + " ".join(f"{c:6.0%}" for c in row) + " "
        if done:
            means = [mean(s[k] for s in done) for k in SCORES]
            bad = [s["bad_cells_used"] for s in done]
            rows[case] = (row, means)
            text += " ".join(f"{m:6.1f}" for m in means)
            text += f" ({min(bad):.1f}-{max(bad):.1f})"
            if unchecked := sum(s.get("unchecked_dates", 0) for s in done):
                text += f"  {unchecked} unchecked dates"
        else:
            rows[case] = (row, None)
        if failed[case]:
            text += f"  {len(failed[case])} failed: {failed[case][0][:60]}"
        lines.append(text)
    groups = [("mean of cases", list(rows.values()))]
    if agreed is not None:
        groups = [
            (label, [r for c, r in rows.items() if (c in agreed) == want])
            for label, want in (("mean of agreed", True), ("mean of others *", False))
        ]
    groups = [(label, group) for label, group in groups if group]
    lines += [_means(group, label) for label, group in groups]
    seconds = [c["seconds"] for cs in results.values() for c in cs if "seconds" in c]
    if seconds:
        lines.append(f"seconds per search: {median(seconds):.0f} (median)")
    for label, group in groups:
        checks = mean(r[0][k] for r in group for k in (0, 1))
        all_right = mean(r[0][2] for r in group)
        lines.append(
            f"{label.removeprefix('mean of ')}: checks passed {checks:.0%}, "
            f"all right {all_right:.0%}"
        )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+")
    print(summary(*load(parser.parse_args().runs)))


if __name__ == "__main__":
    main()
