"""Finite experiment planner. Only the reducer unlocks the following wave."""

import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from analysis_report import eligible, rankings, render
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
    batches = defaultdict(list)
    for item in jobs:
        # Keep split AB/BA, confirmations and holdout sets together.
        if item.get("stage") in ("confirm", "validate"):
            key = (item["priority"], item["platform"], item["variant"])
        else:
            key = item["id"].rsplit("-", 1)[0]
        batches[key].append(item)
    for batch in sorted(batches.values(), key=lambda group: group[0].get("priority", 0)):
        cost = sum(item["minutes"] for item in batch)
        if cost <= budget and all(item["minutes"] <= SPEC["hard_min"] for item in batch):
            ready.extend(batch)
            budget -= cost
        else:
            waiting.extend(batch)
    return ready, waiting


def candidates(rows, p, confirmed):
    relevant = [
        r
        for r in rows
        if r["platform"] == p
        and r["stage"] in (("survey", "refine", "confirm") if confirmed else ("survey", "refine"))
        and r["ref"] == "base"
    ]
    for metric in ("pipeline_s", "to_package_s"):
        ranked = [
            s
            for s in rankings(relevant)
            if s["metric"] == metric
            and s["clean"]
            and s["balanced"]
            and (not confirmed or eligible(s))
            and s["median"] >= SPEC["minimum_gain"]
            and "fast" not in s["variant"]
        ]
        if ranked:
            yield max(ranked, key=lambda s: s["median"])


def scope_cases():
    # Keep alternative scopes distinct from the original failed all-target flags.
    cases = list(experiments())
    if os.getenv("BENCH_RETEST") != "true":
        return cases
    cases.extend([job("linux", "E12", "lld-exe"), job("win", "E14", "strict-cxx")])
    allowed = {item["platform"] + ":" + item["variant"]: item for item in cases}
    selection = SPEC["retest"]
    if not selection or len(set(selection)) != len(selection) or set(selection) - allowed.keys():
        raise ValueError("Invalid retest selection")
    return [allowed[k] for k in selection]


def extra_validation():
    if os.getenv("BENCH_RETEST") != "true":
        return []
    return [case for case in SPEC.get("extra_validation", []) if case in SPEC["retest"]]


def validation_set(platform, variant, priority):
    for idx, name in enumerate(SPEC["holdouts"]):
        yield dict(job(platform, "V0" + str(idx + 1), variant), dataset=name, priority=priority)


def next_wave(stage, rows):
    cases = scope_cases()
    platforms = list(dict.fromkeys(item["platform"] for item in cases))
    if stage == "pilot":
        for p in platforms:
            yield job(p, "E00", "base")
    if stage == "survey":
        for p in platforms:
            if not any(r["platform"] == p and r["stage"] == "pilot" for r in rows):
                yield job(p, "E00", "base")
        yield from cases
    for p in platforms:
        items = [r for r in rows if r["platform"] == p and r["stage"] == "survey"]
        if stage == "refine":
            for spec in cases:
                if spec["platform"] == p and not any(r["variant"] == spec["variant"] for r in items):
                    yield spec
            if os.getenv("BENCH_RETEST") == "true":
                continue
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
            if stage == "validate":
                # A cross-host lead may be probed without becoming eligible for promotion.
                for item in extra_validation():
                    host, variant = item.split(":")
                    if host != p:
                        continue
                    observations = [
                        r for r in rows if r["platform"] == host and r["variant"] == variant and r["ref"] == "base"
                    ]
                    if observations and all(r["quality"] == "identical" for r in observations):
                        yield from validation_set(host, variant, -1)
                        seen.add(variant)
            for s in candidates(rows, p, stage == "validate"):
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
                        yield dict(job(p, f"F{i + 1:02}", v), priority=len(seen) - 1)
                elif len(runs) >= SPEC["confirmations"] and all(i["quality"] == "identical" for i in runs):
                    yield from validation_set(p, v, len(seen) - 1)


def schedule(stage, rows, remaining):
    jobs = []
    skipped = []
    for spec in next_wave(stage, rows):
        p = spec["platform"]
        code = f"{stage}-{p}-{spec['group']}-{spec['variant']}-vs-{spec['ref']}"
        pilot = next((r for r in rows if r["stage"] == "pilot" and r["platform"] == p and r.get("limits")), None)
        phase = "pilot" if spec["group"] == "E00" else stage
        if not pilot and phase != "pilot":
            skipped.append(code + " (E00 unavailable)")
            continue
        period = math.ceil(1.2 * max(pilot["durations"]) / 60) if pilot else 135
        if spec["variant"] == "pgo":
            period += 40
        if stage == "validate":
            period = max(period, 70)
        orders = ["AA"] if phase == "pilot" else ["AB"] if stage == "validate" else rounds(period)
        for i, order in enumerate(orders):
            planned = period * len(order)
            if planned > SPEC["job_min"]:
                skipped.append(code + " (pair exceeds 300 min)")
                continue
            jobs.append(
                dict(
                    spec,
                    id=code + "-" + str(i),
                    stage=phase,
                    order=order,
                    minutes=min(SPEC["hard_min"], planned + 30),
                    limits=pilot["limits"] if pilot else {},
                    fixture=pilot["fixture"] if pilot else "",
                    baseline_ok=bool(pilot and pilot.get("repeatable") and pilot["quality"] == "identical"),
                )
            )
    # Leave room to validate candidates even when the survey runs long.
    reserve = {"survey": 0.80, "refine": 0.46, "confirm": 0.70}.get(stage, 1)
    if os.getenv("BENCH_RETEST") == "true" and stage in ("survey", "refine"):
        reserve = 1
    available = remaining * reserve
    if stage in ("survey", "refine", "confirm"):
        validation_minutes = len(extra_validation()) * len(SPEC["holdouts"]) * (2 * 70 + 30)
        available = min(available, max(0, remaining - validation_minutes))
    ready, later = allocate(jobs, available)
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
    attempt = os.getenv("GITHUB_RUN_ATTEMPT", "1")
    rows = []
    waiting = []
    spent = 0
    for path in sorted(source.glob("**/result.json")):
        r = read(path)
        if r["sha"] != os.environ["BENCH_SHA"] or r.get("attempt") != attempt:
            raise ValueError("Different source revision or attempt")
        rows.append(r)
        spent += r["charged"]
    missing = set()
    for plan in source.glob("**/plan.json"):
        state = read(plan)
        if state.get("attempt") != attempt:
            raise ValueError("Different planning attempt")
        waiting += state["deferred"]
        for j in state["jobs"]:
            if not any(r["id"] == j["id"] for r in rows):
                waiting.append(j["id"] + " (missing result)")
                spent += j["minutes"]
                missing.add((j["platform"], j["variant"], j["ref"]))
    for row in rows:
        if (
            row["stage"] != "pilot"
            and (row["platform"], row["variant"], row["ref"]) in missing
            and row["quality"] == "identical"
        ):
            row["quality"] = "incomplete"
    actual, uploads = billed(read("billing.json")) if Path("billing.json").exists() else (0, {})
    for row in rows:
        if row["id"] in uploads and uploads[row["id"]]:
            row["upload_s"] = uploads[row["id"]]
    # Reserve all six reducers and empty matrix placeholders up front.
    prior = SPEC.get("previous_runs", {})
    spent = max(actual, spent) + sum(prior.values())
    remaining = max(0, SPEC["budget_min"] - spent - 70)
    jobs, deferred = schedule(stage, rows, remaining)
    write(
        dest / "plan.json",
        dict(
            stage=stage,
            attempt=attempt,
            jobs=jobs,
            deferred=deferred,
            spent=spent,
            elapsed_minutes=actual,
            previous_runs=prior,
            remaining=remaining,
        ),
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
