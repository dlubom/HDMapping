"""Reproduce the two-session reference project from an unmodified Step 1 pair."""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import laspy
import numpy as np
from measurements import read, read_mrp, sha, tum, write
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

HERE = Path(__file__).resolve().parent
SPEC = read(HERE / "protocol.json")
SLOTS = ("trial-1", "trial-2")


def unpack(parent, name):
    root = parent / name
    archive = parent / (name + ".7z")
    parent.mkdir(exist_ok=True, parents=True)
    if not archive.exists() and name == "calibration-room" and os.getenv("RUNNER_TEMP"):
        cache = Path(os.environ["RUNNER_TEMP"]) / "lio-dataset" / archive.name
        if cache.is_file():
            shutil.copyfile(cache, archive)
    if not archive.exists():
        url = f"https://zenodo.org/api/records/{SPEC['record']}/files/{archive.name}/content"
        subprocess.run(["curl", "-fsSL", "--retry", "5", "-o", str(archive), url], check=True)
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "md5").hexdigest() != SPEC["md5"][name]:
            raise ValueError(f"Corrupt archive: {name}")
    if not (root / ".verified").is_file():
        subprocess.run(["cmake", "-E", "tar", "xf", archive.name], cwd=parent, check=True)
        (root / ".verified").write_text(sha(archive))
    return root


def cloud(path):
    points = laspy.read(path).xyz[::11]
    return points[(np.linalg.norm(points, axis=1) > 1) & (np.linalg.norm(points, axis=1) < 25)]


def apply(t, p):
    return p @ t[:3, :3].T + t[:3, 3]


def fit(source, target, seed):
    """Trimmed point-to-point ICP. Only the initial search pose comes from TLS."""
    tree = cKDTree(target)
    t = seed.copy()
    for _ in range(35):
        d, j = tree.query(apply(t, source))
        keep = d < min(0.20, np.quantile(d, 0.8) + 1e-10)
        if keep.sum() < len(source) * 0.40:
            raise ValueError("Insufficient overlap")
        x, y = source[keep], target[j[keep]]
        u, _, v = np.linalg.svd((y - y.mean(0)).T @ (x - x.mean(0)))
        r = u @ np.diag([1, 1, np.linalg.det(u @ v)]) @ v
        new = np.eye(4)
        new[:3, :3] = r
        new[:3, 3] = y.mean(0) - r @ x.mean(0)
        if np.max(abs(t - new)) < 1e-9:
            return new
        t = new
    return t


def from_gt(raw, folder, index):
    with (folder / f"trajectory_lio_{index}.csv").open() as f:
        next(f)
        stamp = int(next(f).split()[0])
    rows = tum(raw / "ground-truth" / "ground_truth.tum")
    row = rows[np.argmin(abs(rows[:, 0] - stamp / 1e9))]
    if abs(row[0] - stamp / 1e9) > 1e-5:
        raise ValueError("Missing reference timestamp")
    m = np.eye(4)
    m[:3, :3] = Rotation.from_quat(row[4:]).as_matrix()
    m[:3, 3] = row[1:4]
    return m, stamp


def edge_matrix(edge):
    t = np.eye(4)
    t[:3, 3] = [edge[k] for k in ("px", "py", "pz")]
    t[:3, :3] = Rotation.from_euler("XYZ", [edge[k] for k in ("om", "fi", "ka")]).as_matrix()
    return t


def project(raw, folders, pairs):
    links = []
    ids = [names(folder) for folder in folders]
    for i, j in pairs:
        a, ts_a = from_gt(raw / SLOTS[0], folders[0], i)
        b, ts_b = from_gt(raw / SLOTS[1], folders[1], j)
        first = cloud(folders[0] / ids[0][i])
        second = cloud(folders[1] / ids[1][j])
        t = fit(second, first, np.linalg.inv(a) @ b)
        aligned = apply(t, second)
        overlap = [float(np.mean(cKDTree(x).query(y)[0] < 0.1)) for x, y in [(first, aligned), (aligned, first)]]
        if min(overlap) < 0.65:
            raise ValueError(f"Weak link {i} {j} {overlap}")
        edge = dict(
            index_session_from=0,
            index_session_to=1,
            index_from=i,
            index_to=j,
            benchmark_ns=[ts_a, ts_b],
            overlap=overlap,
        )
        for k, v in zip(
            ["px", "py", "pz", "om", "fi", "ka"], [*t[:3, 3], *Rotation.from_matrix(t[:3, :3]).as_euler("XYZ")]
        ):
            edge[k] = float(v)
            edge["w_" + k] = float(1 / (0.02 if k.startswith("p") else np.radians(0.2)) ** 2)
            edge["is_fixed_" + k] = False
        links.append(edge)
    return dict(
        session_file_names=[dict(session_file_name=f"{s}/session.mjs") for s in SLOTS],
        loop_closure_edges=links,
        benchmark_clouds=ids,
    )


def names(folder):
    result = [row["file_name"] for row in read(folder / "session.mjs")["laz_file_names"]]
    if result != [f"scan_lio_{i}.laz" for i in range(len(result))] or len(result) < 2:
        raise ValueError("Missing or unordered scans")
    for key in ["session_ini_poses.mri", "session_poses.mrp"]:
        check_sessions(result, list(read_mrp(folder / key)))
    return result


def check_sessions(expected, observed):
    if not expected or expected != observed:
        raise ValueError("Session or scan identity changed")


def copy_session(src, dst, count=None):
    ids = names(src)
    dst.mkdir(parents=True, exist_ok=False)
    mjs = read(src / "session.mjs")
    size = count or len(ids)
    if size > len(ids):
        raise ValueError("Too few clouds")
    mjs["laz_file_names"] = mjs["laz_file_names"][:size]
    write(dst / "session.mjs", mjs)
    for i, name in enumerate(ids[:size]):
        for key in (name, f"trajectory_lio_{i}.csv"):
            shutil.copyfile(src / key, dst / key)
    for name in ("session_ini_poses.mri", "session_poses.mrp"):
        lines = (src / name).read_text().splitlines()
        (dst / name).write_text("\n".join([str(size), *lines[1 : 5 * size + 1]]) + "\n")


def verify_links(root, graph):
    check_sessions(graph["benchmark_clouds"], [names(root / k) for k in SLOTS])
    for link in graph["loop_closure_edges"]:
        for k, i, t in zip(SLOTS, [link["index_from"], link["index_to"]], link["benchmark_ns"], strict=True):
            with (root / k / f"trajectory_lio_{i}.csv").open() as f:
                next(f)
                if abs(int(next(f).split()[0]) - t) > 10000:
                    raise ValueError("Scan epoch changed")


def residuals(data, graph):
    residual = []
    for e in graph["loop_closure_edges"]:
        a = data[f"0/scan_lio_{e['index_from']}.laz"]
        b = data[f"1/scan_lio_{e['index_to']}.laz"]
        diff = np.linalg.inv(a @ edge_matrix(e)) @ b
        residual.append(
            [
                float(np.linalg.norm(diff[:3, 3]) * 1000),
                float(np.degrees(Rotation.from_matrix(diff[:3, :3]).magnitude())),
            ]
        )
    return residual


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    folders = [root / k / "hdmapping-raw/lio_result_0" for k in SLOTS]
    write(sys.argv[2], project(root, folders, SPEC["pairs"]))


def tls_scores(raw, root, graph_result):
    """Check all scan origins against the TLS-derived tracks using a single fixed anchor."""
    from measurements import poses, score_poses

    truth = {}
    for i, k in enumerate(SLOTS):
        rows = tum(raw / k / "ground-truth/ground_truth.tum")
        for idx, name in enumerate(names(root / k)):
            with (root / k / f"trajectory_lio_{idx}.csv").open() as f:
                next(f)
                stamp = int(next(f).split()[0]) / 1e9
            row = rows[np.argmin(abs(rows[:, 0] - stamp))]
            if abs(row[0] - stamp) > 1.0e-5:
                raise ValueError("Missing TLS reference")
            m = np.eye(4)
            m[:3, :3] = Rotation.from_quat(row[4:]).as_matrix()
            m[:3, 3] = row[1:4]
            truth[f"{i}/{name}"] = m
    origin = "0/scan_lio_0.laz"
    align = truth[origin] @ np.linalg.inv(poses(graph_result["before"])[origin])
    return {
        stage: score_poses(truth, {k: align @ v for k, v in poses(graph_result[stage]).items()})
        for stage in ("before", "after")
    }
