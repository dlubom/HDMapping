"""E13 training. Never use benchmark sessions or holdouts as profile inputs."""

import os
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np
from builds import ROOT, prepare
from fixtures import SPEC, from_gt, names, unpack
from measurements import read, sha, write
from pipeline import APPS, command, executable, odometry, registration
from scipy.spatial.transform import Rotation


def check_profile(files):
    for app in APPS:
        if not any(app in str(f) for f in files):
            raise ValueError(f"No training data from {app}")


def training_graph(raw, folder, dest):
    # flat-room contains only one traversal. Train the graph with disjoint windows,
    # linking the nearest distinct scanner poses. The links are never scored.
    ids = names(folder)
    size = min(8, len(ids) // 2)
    if size < 3:
        raise ValueError("Too few flat-room scans")
    files = []
    truth = []
    for offset in (0, size):
        poses = [from_gt(raw, folder, i)[0] for i in range(offset, offset + size)]
        truth.append(poses)
        target = dest / f"part-{offset}"
        target.mkdir()
        data = read(folder / "session.mjs")
        data["laz_file_names"] = data["laz_file_names"][offset : offset + size]
        for i in range(offset, offset + size):
            for file in [ids[i], f"trajectory_lio_{i}.csv"]:
                shutil.copyfile(folder / file, target / file)
        for file in ("session_ini_poses.mri", "session_poses.mrp"):
            lines = (folder / file).read_text().splitlines()
            (target / file).write_text("\n".join([str(size), *lines[1 + 5 * offset : 1 + 5 * (offset + size)]]) + "\n")
        write(target / "session.mjs", data)
        files.append(dict(session_file_name=f"{target.name}/session.mjs"))
    candidates = sorted(
        (float(np.linalg.norm(a[:3, 3] - b[:3, 3])), i, j)
        for i, a in enumerate(truth[0])
        for j, b in enumerate(truth[1])
    )
    links = []
    for _, i, j in candidates:
        if any(e["index_from"] == i or e["index_to"] == j for e in links):
            continue
        t = np.linalg.inv(truth[0][i]) @ truth[1][j]
        e = dict(index_session_from=0, index_session_to=1, index_from=i, index_to=j)
        for k, v in zip(
            ("px", "py", "pz", "om", "fi", "ka"), [*t[:3, 3], *Rotation.from_matrix(t[:3, :3]).as_euler("XYZ")]
        ):
            e[k] = float(v)
            e["w_" + k] = 1000.0
            e["is_fixed_" + k] = False
        links.append(e)
        if len(links) == 3:
            break
    write(dest / "train.mjp", dict(session_file_names=files, loop_closure_edges=links))


def workload(binary, room, work, out):
    raw = work / "hdmapping-raw"
    shutil.copytree(room / "trial-1/hdmapping-raw", raw, ignore=shutil.ignore_patterns("lio_result_*", "cache_*"))
    _, session = odometry(binary, raw, out, "flat-room")
    registration(binary, session, out, "training-icp", "icp")
    training_graph(room / "trial-1", session, work)
    write(out / "training.json", dict(SPEC["step3"], input=str(work / "train.mjp"), out=str(out / "trained.json")))
    command([executable(binary, 3), "--benchmark", out / "training.json"], out / "training-graph.log", cwd=work)
    if len(read(out / "trained.json")["after"]) != 2:
        raise ValueError("Missing training session")


def train(p, inputs, path):
    out = path / "pgo"
    out.mkdir()
    room = unpack(inputs, "flat-room")
    prof = ROOT / "profiles"
    prof.mkdir()
    t = time.monotonic()
    meta = prepare(p, "pgo", out, True)
    if p == "mac":
        os.environ["LLVM_PROFILE_FILE"] = str(prof / "%m-%p.profraw")
    try:
        with tempfile.TemporaryDirectory(dir=inputs.parent) as wd:
            workload(ROOT / "build/bin", room, Path(wd), out)
    finally:
        os.environ.pop("LLVM_PROFILE_FILE", None)
    if p == "mac":
        files = list(prof.glob("*.profraw"))
        command(["xcrun", "llvm-profdata", "merge", "-o", prof / "default.profdata", *files], out / "merge.log")
        command(["xcrun", "llvm-profdata", "show", "--all-functions", prof / "default.profdata"], out / "coverage.log")
        functions = (out / "coverage.log").read_text(errors="replace")
        if any(x not in functions for x in ("registerSession", "registerProject", "lidar_odometry")):
            raise ValueError("Missing training functions")
    else:
        files = list(prof.rglob("*.gcda"))
        check_profile(files)
    write(out / "profiles.json", {f.name: sha(f) for f in files})
    shutil.rmtree(ROOT / "build")
    return dict(pgo_s=time.monotonic() - t, instrumented=meta)
