"""Finite experiment planner. Only the reducer unlocks the following wave."""

import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

from analysis_report import rankings, render
from builds import EXPERIMENTS, TOOLS
from fixtures import SPEC
from measurements import read, write

RUNNERS = {"win": "windows-latest", "deb": "ubuntu-24.04", "linux": "ubuntu-24.04", "mac": "macos-latest"}
WAVES = ["pilot", "survey", "refine", "confirm", "validate", "finish"]


def job(p, group, variant, ref="base"):
    return dict(platform=p, group=group, variant=variant, ref=ref, runner=RUNNERS[p])


def experiments():
    for index in [1, 2, 3, 4, 5, 6, 7, 8, 10, 15, 9, 11, 12, 13, 14]:
        group = f"E{index:02}"
        for p in TOOLS:
            for variant in EXPERIMENTS[p].get(group, []):
                yield job(p, group, variant)


def rounds(minutes):
    if minutes * 4 <= SPEC["job_min"]:
        return ["ABBA"]
    return ["AB", "BA"]


def allocate(jobs, budget):
    ready = []
    waiting = []
    for item in jobs:
        if item["minutes"] <= min(budget, SPEC["hard_min"]):
            ready.append(item)
            budget -= item["minutes"]
        else:
            waiting.append(item)
    return ready, waiting


def candidates(rows, p):
    relevant = [r for r in rows if r["platform"] == p and r["stage"] in ("survey", "refine") and r["ref"] == "base"]
    for metric in ("pipeline_s", "to_package_s"):
        ranked = [
            s
            for s in rankings(relevant)
            if s["metric"] == metric
            and s["clean"]
            and s["median"] >= SPEC["minimum_gain"]
            and "fast" not in s["variant"]
        ]
        if ranked:
            yield max(ranked, key=lambda s: s["median"])


def next_wave(stage, rows):
    if stage == "pilot":
        for p in TOOLS:
            yield job(p, "E00", "base")
    if stage == "survey":
        yield from experiments()
    for p in TOOLS:
        items = [r for r in rows if r["platform"] == p and r["stage"] == "survey"]
        if stage == "refine":
            for spec in experiments():
                if spec["platform"] == p and not any(r["variant"] == spec["variant"] for r in items):
                    yield spec
            # Diagnostics compare against the failing build, never against a different CPU.
            for variant in sorted({r["variant"] for r in items if r["quality"] in ("changed", "regression")}):
                if variant in ("avx2", "avx", "fma"):
                    yield job(p, "D01", variant + "+scalar", variant)
                if variant in ("avx2", "fma") and p == "linux":
                    yield job(p, "D02", variant + "+contract", variant)
                if variant == "fma":
                    yield job(p, "D03", "avx2", variant)
                if variant in ("lto", "thin", "fast"):
                    yield job(p, "D04", "base", variant)
            # At most one new combination, leaving incompatible or special toolchains apart.
            exclude = {r["variant"] for r in items if r["quality"] != "identical"}
            opts = sorted(
                [
                    r
                    for r in items
                    if r["variant"] not in exclude
                    and r["quality"] == "identical"
                    and r["gain"].get("pipeline_s", 0) > 0
                    and r["variant"] in ("O3", "O2", "tune", "strict", "contract", "lto", "thin", "no-ltcg")
                ],
                key=lambda r: -r["gain"]["pipeline_s"],
            )
            best = list(dict.fromkeys(r["variant"] for r in opts))
            if len(best) > 1:
                yield job(p, "C01", "+".join(best[:2]))
            noisy = [r for r in items if r.get("noise", False) and r["quality"] == "identical"]
            if noisy:
                yield job(p, "R01", max(noisy, key=lambda r: r["gain"]["pipeline_s"])["variant"])
        if stage in ("confirm", "validate"):
            seen = set()
            for s in candidates(rows, p):
                v = s["variant"]
                if v in seen:
                    continue
                seen.add(v)
                runs = [
                    r
                    for r in rows
                    if r["platform"] == p and r["variant"] == v and r["ref"] == "base" and r["cpu"] == s["cpu"]
                ]
                if stage == "confirm":
                    for i in range(max(0, SPEC["confirmations"] - len(runs))):
                        yield job(p, f"F{i + 1:02}", v)
                elif len(runs) >= SPEC["confirmations"] and all(i["quality"] == "identical" for i in runs):
                    for idx, name in enumerate(SPEC["holdouts"]):
                        yield dict(job(p, "V0" + str(idx + 1), v), dataset=name)


def schedule(stage, rows, remaining):
    jobs = []
    skipped = []
    for spec in next_wave(stage, rows):
        p = spec["platform"]
        code = f"{stage}-{p}-{spec['group']}-{spec['variant']}-vs-{spec['ref']}"
        pilot = next((r for r in rows if r["stage"] == "pilot" and r["platform"] == p and r.get("limits")), None)
        if not pilot and stage != "pilot":
            skipped.append(code + " (E00 unavailable)")
            continue
        period = math.ceil(1.2 * max(pilot["durations"]) / 60) if pilot else 135
        if spec["variant"] == "pgo":
            period += 40
        if stage == "validate":
            period = max(period, 70)
        orders = ["AA"] if stage == "pilot" else ["AB"] if stage == "validate" else rounds(period)
        for i, order in enumerate(orders):
            planned = period * len(order)
            if planned > SPEC["job_min"]:
                skipped.append(code + " (pair exceeds 300 min)")
                continue
            jobs.append(
                dict(
                    spec,
                    id=code + "-" + str(i),
                    stage=stage,
                    order=order,
                    minutes=min(SPEC["hard_min"], planned + 30),
                    limits=pilot["limits"] if pilot else {},
                    fixture=pilot["fixture"] if pilot else "",
                    baseline_ok=bool(pilot and pilot.get("repeatable") and pilot["quality"] == "identical"),
                )
            )
    # Leave room to validate candidates even when the survey runs long.
    reserve = {"survey": 0.80, "refine": 0.46, "confirm": 0.70}.get(stage, 1)
    ready, later = allocate(jobs, remaining * reserve)
    return ready, skipped + [j["id"] + " (budget)" for j in later]


def billed(jobs):
    """Count even cancelled and failed attempts. Upload timing is separate from build timing."""

    def seconds(item):
        if not item.get("started_at") or not item.get("completed_at"):
            return 0
        start, end = [datetime.fromisoformat(item[k]) for k in ("started_at", "completed_at")]
        return max(0, (end - start).total_seconds())

    minutes = 0
    uploads = {}
    for job in jobs:
        minutes += math.ceil(seconds(job) / 60)
        uploads[job["name"]] = sum(seconds(s) for s in job.get("steps", []) if "upload-artifact" in s["name"])
    return minutes, uploads


def reduce(stage, source, dest):
    rows = []
    waiting = []
    spent = 0
    for path in sorted(source.glob("**/result.json")):
        r = read(path)
        if r["sha"] != os.environ["BENCH_SHA"]:
            raise ValueError("Different source revision")
        rows.append(r)
        spent += r["charged"]
    missing = set()
    for plan in source.glob("**/plan.json"):
        state = read(plan)
        waiting += state["deferred"]
        for j in state["jobs"]:
            if not any(r["id"] == j["id"] for r in rows):
                waiting.append(j["id"] + " (missing result)")
                spent += j["minutes"]
                missing.add((j["platform"], j["variant"], j["ref"]))
    for row in rows:
        if (row["platform"], row["variant"], row["ref"]) in missing and row["quality"] == "identical":
            row["quality"] = "incomplete"
    actual, uploads = billed(read("billing.json")) if Path("billing.json").exists() else (0, {})
    for row in rows:
        if row["id"] in uploads and uploads[row["id"]]:
            row["upload_s"] = uploads[row["id"]]
    # Reserve all six reducers and empty matrix placeholders up front.
    spent = max(actual, spent)
    remaining = max(0, SPEC["budget_min"] - spent - 70)
    jobs, deferred = schedule(stage, rows, remaining)
    write(
        dest / "plan.json",
        dict(stage=stage, jobs=jobs, deferred=deferred, spent=spent, elapsed_minutes=actual, remaining=remaining),
    )
    outstanding = [
        s for s in waiting if not any(r["id"].split("-", 1)[1] == s.split(" ")[0].split("-", 1)[-1] for r in rows)
    ]
    render(rows, outstanding + deferred, dest)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            data = json.dumps(jobs or [dict(id="idle", runner="ubuntu-24.04", minutes=2)], separators=(",", ":"))
            print("jobs=" + data, file=f)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as f:
            print((dest / "summary.md").read_text(encoding="utf8"), file=f)
            print(f"\n{spent} runner minutes accounted for. {len(jobs)} jobs in {stage}.", file=f)


if __name__ == "__main__":
    reduce(sys.argv[1], Path("history"), Path("report"))
