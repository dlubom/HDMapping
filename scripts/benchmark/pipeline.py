"""One trial of the benchmark. Scratch space is always private to the run."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from fixtures import (
    HERE,
    SLOTS,
    SPEC,
    check_sessions,
    copy_session,
    names,
    residuals,
    tls_scores,
    unpack,
    verify_links,
)
from measurements import compare, poses, read, read_mrp, score_poses, sha, write

APPS = ("lidar_odometry_step_1", "multi_view_tls_registration_step_2", "multi_session_registration_step_3")
SCRIPTS = HERE.parent


def command(args, log, cwd=None, env=None, timeout=None):
    start = time.monotonic()
    with log.open("wb") as stream:
        result = subprocess.run(args, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} exit {result.returncode} (see {log.name})")
    return time.monotonic() - start


def executable(folder, step):
    prefix = "hdmapping-" if (folder / ("hdmapping-" + APPS[0])).exists() else ""
    return folder / (prefix + APPS[step - 1] + (".exe" if os.name == "nt" else ""))


def odometry(binary, raw, out, key, golden=None):
    log = out / (key + ".log")
    wall = command([executable(binary, 1), raw], log, cwd=raw)
    result = raw / "lio_result_0"
    ids = names(result)
    tumfile = out / (key + ".tum")
    command([sys.executable, SCRIPTS / "lio_to_tum.py", result, tumfile], out / (key + "-convert.log"))
    for pat in ("session_ini_poses.mri", "HDMapping_params_*.toml", "HDMapping_results_*.json"):
        (f,) = result.glob(pat)
        shutil.copyfile(f, out / (key + "-" + f.name))
    info = read(f)["processing_info"]
    text = log.read_text(errors="replace")
    steps = re.findall(r" - (\d+) / \d+ at iteration (\d+).*?acc_distance ([\d.]+)", text)
    loops = int(re.findall(r"total_iterations: (\d+)", text)[-1])
    resets = [int(b[0]) for a, b in zip(steps, steps[1:]) if float(a[2]) - float(b[2]) > 100]
    write(out / (key + "-iterations.json"), steps)
    record = dict(
        wall_s=wall,
        odometry_s=info["elapsed_time_seconds"],
        iterations=loops,
        timeouts=text.count("real-time threshold reached:"),
        resets=resets,
        clouds=len(ids),
        sha=sha(tumfile),
    )
    if golden:
        rc = subprocess.run(
            [sys.executable, SCRIPTS / "lio_ate.py", golden, tumfile, "--max-ate-m", "0.001"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        (out / "golden.log").write_bytes(rc.stdout)
        record["ate_exit"] = rc.returncode
        record["golden"] = compare(golden, tumfile, out / "errors.npz")
        if rc.returncode not in (0, 1) or (rc.returncode == 1) != (record["golden"]["status"] == "regression"):
            raise ValueError("Golden comparison did not complete consistently")
    return record, result


def registration(binary, root, out, key, method):
    step = 3 if method == "graph" else 2
    graph = read(HERE / "calibration.mjp") if step == 3 else None
    if graph:
        verify_links(root, graph)
        entry = root / "benchmark.mjp"
        write(entry, graph)
        folders = [root / k for k in SLOTS]
        cfg = dict(SPEC["step3"])
    else:
        entry = root / "session.mjs"
        folders = [root]
        cfg = {k: SPEC["step2"][k] for k in ("voxel", "threads")}
        cfg.update(method=method, iterations=SPEC["step2"]["methods"][method])
        if method == "pgslam":
            cfg["seed"] = SPEC["step2"]["seed"]
    ids = [names(folder) for folder in folders]
    path = out / (key + ".json")
    config = out / (key + "-cfg.json")
    write(config, dict(cfg, input=str(entry), out=str(path)))
    log = out / (key + ".log")
    wall = command([executable(binary, step), "--benchmark", config], log, cwd=root)
    text = log.read_text(errors="replace")
    if "FAILED" in text or "using initial poses from" in text:
        raise ValueError(f"{key}: solver failure or missing pose file")
    data = read(path)
    for k in ("before", "after"):
        check_sessions(ids, [[c["id"] for c in group] for group in data[k]])
    before, after = poses(data["before"]), poses(data["after"])
    change = score_poses(before, after)
    if change["exact"] or data["solve_s"] <= 0:
        raise ValueError(f"{key}: no update")
    saved = {}
    for i, folder in enumerate(folders):
        file = folder / "session_poses.mrp"
        shutil.copyfile(file, out / f"{key}-{i}.mrp")
        for name, value in read_mrp(file).items():
            saved[f"{i}/{name}"] = value
    for name in after:
        if not np.allclose(after[name], saved[name], atol=1.0e-7, rtol=6.0e-6):
            raise ValueError("Pose did not survive round trip")
    meta = dict(
        wall_s=wall,
        iterations=cfg["iterations"],
        change=change,
        roundtrip=score_poses(after, saved),
        **{k: data[k] for k in ("load_s", "solve_s", "save_s")},
    )
    if graph:
        meta["residuals_before"] = residuals(before, graph)
        meta["residuals_after"] = residuals(after, graph)
        first = next(iter(before))
        meta["anchor"] = score_poses({first: before[first]}, {first: after[first]})
        if np.mean(meta["residuals_after"], axis=0)[0] >= np.mean(meta["residuals_before"], axis=0)[0]:
            raise ValueError("Graph did not reduce mean translation residual")
    else:
        counts = re.findall(r"(?im)^iteration: (\d+) of (\d+)", text)
        if method == "pgslam":
            count = text.count("optimizing with tait bryan finished")
            if count < cfg["iterations"]:
                raise ValueError("Incomplete PGSLAM")
        elif not counts or int(counts[-1][0]) != cfg["iterations"]:
            raise ValueError("Incomplete solver trace")
    return meta


def frozen_hashes(folder):
    return {
        p.relative_to(folder).as_posix(): sha(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "checksums.json"
    }


def run_chain(binary, inputs, seed, out, work, record, golden, make_seed=False):
    """Time only application execution. Keep copy, integrity checks and Python comparison outside."""
    raw = inputs / "calibration-room"
    stages = record["stages"]
    for i, k in enumerate(SLOTS):
        scratch = work / "hdmapping-raw"
        shutil.copytree(raw / k / "hdmapping-raw", scratch, ignore=shutil.ignore_patterns("lio_result_*", "cache_*"))
        stages[k], folder = odometry(binary, scratch, out, k, golden if i == 0 else None)
        write(out / "run.json", record)
        if make_seed and not i:
            copy_session(folder, seed / "step2", SPEC["step2"]["isolated_clouds"])
        folder.rename(work / k)
        shutil.rmtree(scratch)
        stages["icp-" + k] = registration(binary, work / k, out, "icp-" + k, "icp")
        if make_seed:
            copy_session(work / k, seed / k)
        write(out / "run.json", record)
    if make_seed:
        shutil.copyfile(HERE / "calibration.mjp", seed / "calibration.mjp")
        write(seed / "checksums.json", frozen_hashes(seed))
    stages["graph"] = registration(binary, work, out, "graph", "graph")
    record["tls"] = tls_scores(raw, work, read(out / "graph.json"))
    record["pipeline_s"] = sum(stages[k]["wall_s"] for k in [*SLOTS, "icp-trial-1", "icp-trial-2", "graph"])
    for k in SLOTS:
        shutil.rmtree(work / k)
    if frozen_hashes(seed) != read(seed / "checksums.json"):
        raise ValueError("Frozen data changed")
    record["fixture_sha"] = sha(seed / "checksums.json")
    for method in SPEC["step2"]["methods"]:
        with tempfile.TemporaryDirectory(dir=work) as sub:
            dst = Path(sub) / "step2"
            shutil.copytree(seed / "step2", dst)
            stages[method] = registration(binary, dst, out, method, method)
            write(out / "run.json", record)
    for k in SLOTS:
        shutil.copytree(seed / k, work / k)
    stages["isolated-graph"] = registration(binary, work, out, "isolated-graph", "graph")
    write(out / "run.json", record)


def validate_extra(binary, inputs, out, work, record, name):
    if name not in SPEC["holdouts"]:
        raise ValueError("Invalid holdout")
    root = unpack(inputs, name)
    with tempfile.TemporaryDirectory(dir=work) as sub:
        raw = Path(sub) / "raw"
        shutil.copytree(root / "trial-1/hdmapping-raw", raw)
        record["stages"][name], _ = odometry(binary, raw, out, name)
        write(out / "run.json", record)
    shutil.rmtree(root)
    (inputs / (name + ".7z")).unlink()
