"""Blind quality packet, within-runner statistics, then named recommendations."""

import json
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np
from fixtures import SPEC
from measurements import compare, poses, read, score_poses, write


def gains(values):
    # The independent sampling unit is the runner job, never a pose or an iteration.
    if not values:
        return {}
    med = np.median(values)
    rng = np.random.default_rng(3500)
    boot = np.median(rng.choice(values, (4000, len(values))), axis=1)
    return dict(
        n=len(values),
        median=float(med),
        mad=float(np.median(abs(np.asarray(values) - med))),
        ci95=np.percentile(boot, [2.5, 97.5]).tolist(),
        minimum=min(values),
    )


def eligible(stat):
    return bool(
        stat
        and stat["n"] >= SPEC["confirmations"]
        and stat["median"] >= SPEC["minimum_gain"]
        and stat["ci95"][0] > 0
        and stat["minimum"] > 0
        and stat["median"] > stat["mad"]
    )


def scope(r):
    return (r["platform"], r["cpu"], r["variant"])


def rankings(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("ref") == "base" and row["variant"] != "base":
            groups[scope(row)].append(row)
    data = []
    for (platform, cpu, variant), items in groups.items():
        valid = all(i["quality"] == "identical" for i in items)
        checks = {i.get("dataset") for i in items if i["stage"] == "validate"} == set(SPEC["holdouts"])
        results = [i for i in items if i["stage"] != "validate" and i.get("gain")]
        orders = [r.get("order", "ABBA") for r in results]
        balanced = orders.count("AB") == orders.count("BA")
        metrics = sorted(set().union(*(i["gain"] for i in results)))
        for metric in metrics:
            vals = [r["gain"][metric] for r in results if metric in r["gain"]]
            stats = gains(vals)
            data.append(
                dict(
                    platform=platform,
                    cpu=cpu,
                    variant=variant,
                    metric=metric,
                    **stats,
                    clean=valid,
                    balanced=balanced,
                    recommend=bool(
                        valid and balanced and checks and eligible(stats) and "fast" not in variant.split("+")
                    ),
                )
            )
    return sorted(data, key=lambda x: (x["platform"], x["cpu"], x["metric"], -x["median"]))


def choose(rows):
    winners = {}
    for entry in rankings(rows):
        if entry["recommend"] and entry["metric"] == "pipeline_s":
            winners.setdefault((entry["platform"], entry["cpu"]), entry)
    return list(winners.values())


def clocks(run):
    times = {
        k: run[k]
        for k in (
            "configure_s",
            "build_s",
            "cpack_s",
            "package_s",
            "deploy_s",
            "bundle_s",
            "dmg_s",
            "pipeline_s",
            "size",
        )
        if k in run
    }
    if "build_s" in times:
        times["to_package_s"] = sum(times.get(k, 0) for k in ("configure_s", "build_s", "package_s")) + run.get(
            "pgo_s", 0
        )
    for name, value in run["stages"].items():
        times[name] = value["wall_s"]
        for k in ("solve_s", "load_s", "save_s", "odometry_s"):
            if k in value:
                times[name + "." + k] = value[k]
    return times


def trace(path):
    with np.load(path) as a:
        # Keep each bucket's worst positional and angular errors, including short spikes.
        ids = {0, len(a["mm"]) - 1}
        for v in ("mm", "deg"):
            for start in range(0, len(a[v]), 240):
                ids.add(start + int(np.argmax(a[v][start : start + 240])))
        return np.stack([a[k][sorted(ids)] for k in ("s", "m", "mm", "deg")], axis=1).round(9).tolist()


def differences(a, b, base, candidate):
    if base.get("fixture_sha") != candidate.get("fixture_sha"):
        raise ValueError("Frozen input differs")
    if set(base["stages"]) != set(candidate["stages"]):
        raise ValueError("Stage list differs")
    delta = {}
    for key in base["stages"]:
        if (a / (key + ".tum")).exists():
            delta[key] = compare(a / (key + ".tum"), b / (key + ".tum"))
        else:
            x, y = [read(p / (key + ".json")) for p in (a, b)]
            if key in ["isolated-graph", *SPEC["step2"]["methods"]] and x["before"] != y["before"]:
                raise ValueError("Isolated input poses differ")
            delta[key] = score_poses(poses(x["after"]), poses(y["after"]))
    return delta


def within(delta, limits):
    for k, item in delta.items():
        if "status" in item:
            if item["status"] != "identical":
                return False
        elif not item["exact"]:
            cap = limits.get(k, {})
            if not cap or cap.get("exact") or any(item[m] > cap[m] for m in ["max_mm", "max_deg"]):
                return False
    return True


def evaluate(paths, runs, limits, pilot):
    blind = []
    for path, run in zip(paths, runs):
        row = {"id": path.name, "seconds": clocks(run), "success": run.get("ok", False)}
        if "trial-1" in run["stages"]:
            meta = run["stages"]["trial-1"]
            row.update(
                golden=meta["golden"],
                iterations=meta["iterations"],
                resets=meta["resets"],
                timeouts=meta["timeouts"],
                curve=trace(path / "errors.npz"),
            )
        if "graph" in run["stages"] and "tls" in run:
            row.update(tls=run["tls"], graph=run["stages"]["graph"])
        row["tests_failed"] = run.get("tests_failed", False)
        blind.append(row)
    packet = {"runs": blind, "quality": "error", "gain": {}, "pairs": []}
    if len(runs) not in (2, 4) or not all(item["success"] for item in blind):
        return packet
    pairs = [(0, 1), (3, 2)] if len(paths) == 4 else [(0, 1)]
    good = True
    for i, j in pairs:
        delta = differences(paths[i], paths[j], runs[i], runs[j])
        if pilot:
            # No weaker ceiling than observed A/A, and never extend it after seeing B.
            limits = {k: v for k, v in delta.items() if "exact" in v}
            packet["limits"] = limits
            packet["repeatable"] = all(v["max_mm"] <= 1 and v["max_deg"] <= 0.01 for v in limits.values())
        good = good and within(delta, limits)
        x, y = blind[i]["seconds"], blind[j]["seconds"]
        ratios = {k: 1 - y[k] / v for k, v in x.items() if v > 0 and k in y}
        packet["pairs"].append(dict(ref=i, test=j, delta=delta, gain=ratios))
    statuses = [b["golden"]["status"] for b in blind if "golden" in b]
    packet["quality"] = (
        "regression"
        if "regression" in statuses
        else "changed"
        if not good or "changed" in statuses or not packet.get("repeatable", True)
        else "identical"
    )
    packet["gain"] = {
        k: statistics.median(p["gain"][k] for p in packet["pairs"])
        for k in set.intersection(*(set(p["gain"]) for p in packet["pairs"]))
    }
    if any(run.get("tests_failed") for run in runs):
        packet["quality"] = "test-failure"
    return packet


def render(rows, waiting, dest):
    dest.mkdir(exist_ok=True, parents=True)

    def registration_summary(row):
        poses = [(key, v) for pair in row.get("pairs", []) for key, v in pair["delta"].items() if "exact" in v]
        if not poses:
            return dict(verdict=row["quality"], pose_delta="—")
        changed = any(not v["exact"] for _, v in poses)
        mm = max(v["max_mm"] for _, v in poses)
        deg = max(v["max_deg"] for _, v in poses)
        label = "within A/A" if changed and row["quality"] == "identical" else row["quality"]
        return dict(verdict=label, pose_delta=f"{mm:.6g} mm / {deg:.6g}°")

    rows = [dict(row, **registration_summary(row)) for row in rows]
    stats = rankings(rows)
    wins = choose(rows)
    best = {}
    for s in stats:
        if s["recommend"]:
            best.setdefault((s["platform"], s["cpu"], s["metric"]), s)
    write(dest / "candidates.json", list(best.values()))
    write(dest / "summary.json", dict(rows=rows, waiting=waiting, rankings=stats, winners=wins))
    lines = [
        "# HDMapping · Step 1–3",
        "",
        f"Jobs recorded {len(rows)} · deferred or missing {len(waiting)}",
        "",
        "|Platform|Experiment|Candidate vs control|Quality|Pipeline gain|Worst ATE, mm|Max paired pose differences|",
        "|---|---|---|---|---:|---:|---|",
    ]
    for r in rows:
        speed = r.get("gain", {}).get("pipeline_s")
        gain = "—" if speed is None else f"{speed:+.2%}"
        if r["stage"] == "pilot" and speed is not None:
            gain = f"A/A spread {abs(speed):.2%}"
        errors = [m["golden"]["rmse_mm"] for m in r.get("runs", []) if "golden" in m]
        worst = f"{max(errors):.5f}" if errors else "—"
        lines.append(
            f"|{r['platform']}|{r['group']}|{r['variant']} vs {r['ref']}|{r['verdict']}|{gain}|{worst}|{r['pose_delta']}|"
        )
    lines += ["", "## Confirmed on the measured CPU", ""]
    lines += [f"- {w['platform']} · {w['cpu']} · {w['variant']} · {w['median']:+.1%}" for w in wins] or [
        "No confirmed change. Check baseline quality separately."
    ]
    lines += ["", "## Fastest eligible settings by metric", ""]
    lines += [
        f"- {s['platform']} · {s['cpu']} · {s['metric']} · {s['variant']} · {s['median']:+.1%}" for s in best.values()
    ]
    if waiting:
        lines += ["", "## Pending", "", *["- " + s for s in waiting]]
    (dest / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    content = Path(__file__).with_name("report.html").read_text(encoding="utf8")
    payload = json.dumps(dict(rows=rows, stats=stats, wins=wins, waiting=waiting), allow_nan=False).replace(
        "<", "\\u003c"
    )
    (dest / "report.html").write_text(content.replace("/*DATA*/", payload), encoding="utf8")
