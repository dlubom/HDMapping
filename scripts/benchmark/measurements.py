"""Regression evidence in the original coordinate frame, with no best-fit alignment."""

import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, allow_nan=False, sort_keys=True, indent=2), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def tum(path):
    a = np.loadtxt(path, ndmin=2)
    if a.shape[1] != 8 or not len(a) or not np.isfinite(a).all() or np.any(np.diff(a[:, 0]) <= 0):
        raise ValueError(f"Invalid timestamps or nonfinite TUM: {path}")
    if not np.allclose(np.linalg.norm(a[:, 4:], axis=1), 1, atol=2e-5):
        raise ValueError("Invalid quaternion")
    return a


def compare(reference, candidate, series=None):
    a, b = tum(reference), tum(candidate)
    if a.shape != b.shape or np.max(abs(a[:, 0] - b[:, 0])) > 1e-5:
        raise ValueError("Mismatched timestamps or pose count")
    mm = np.linalg.norm(a[:, 1:4] - b[:, 1:4], axis=1) * 1000
    deg = np.degrees((Rotation.from_quat(a[:, 4:]).inv() * Rotation.from_quat(b[:, 4:])).magnitude())
    deg[np.all(a[:, 4:] == b[:, 4:], axis=1)] = 0
    sec = a[:, 0] - a[0, 0]
    dist = np.r_[0, np.cumsum(np.linalg.norm(np.diff(a[:, 1:4], axis=0), axis=1))]

    def event(i):
        return dict(pose=int(i) + 1, s=float(sec[i]), distance_m=float(dist[i]), timestamp_s=float(a[i, 0]))

    def first(mask):
        return event(np.argmax(mask)) if np.any(mask) else None

    rmse = float(np.sqrt(np.mean(mm**2)))
    changed = np.any(a != b, axis=1)
    status = "identical" if sha(reference) == sha(candidate) else "changed" if rmse <= 1 else "regression"
    if series:
        np.savez_compressed(series, s=sec, m=dist, mm=mm, deg=deg)
    return dict(
        status=status,
        poses=len(a),
        changed_rows=int(changed.sum()),
        first=first(changed),
        first_over_mm=first(mm > 1),
        over_mm=int((mm > 1).sum()),
        peak=event(np.argmax(mm)),
        rmse_mm=rmse,
        max_mm=float(mm.max()),
        final_mm=float(mm[-1]),
        max_deg=float(deg.max()),
        quantiles={k: np.percentile(v, [50, 90, 95, 99, 100]).tolist() for k, v in [("mm", mm), ("deg", deg)]},
    )


def matrix(values):
    m = np.eye(4)
    m[:3] = np.asarray(values, dtype=float).reshape((3, 4))
    r = m[:3, :3]
    if not np.isfinite(m).all() or not np.allclose(r.T @ r, np.eye(3), atol=5e-5) or np.linalg.det(r) < 0:
        raise ValueError("Invalid rigid transform")
    return m


def read_mrp(path):
    tokens = Path(path).read_text().split()
    if not tokens or int(tokens[0]) < 1 or 1 + 17 * int(tokens[0]) != len(tokens):
        raise ValueError("Incomplete pose file")
    result = {}
    for i in range(1, len(tokens), 17):
        key = Path(tokens[i]).name
        if key in result or list(map(float, tokens[i + 13 : i + 17])) != [0, 0, 0, 1]:
            raise ValueError("Duplicate cloud or invalid matrix")
        result[key] = matrix(tokens[i + 1 : i + 13])
    return result


def score_poses(a, b):
    if not a or list(a) != list(b):
        raise ValueError("Different session/cloud identities")
    x, y = np.stack(list(a.values())), np.stack(list(b.values()))
    mm = 1000 * np.linalg.norm(x[:, :3, 3] - y[:, :3, 3], axis=1)
    rot = Rotation.from_matrix(x[:, :3, :3]).inv() * Rotation.from_matrix(y[:, :3, :3])
    return dict(
        max_mm=float(mm.max()),
        max_deg=0.0 if np.array_equal(x, y) else float(np.degrees(rot.magnitude()).max()),
        exact=bool(np.array_equal(x, y)),
        worst=list(a)[int(mm.argmax())],
        rmse_mm=float(np.mean(mm**2) ** 0.5),
    )


def poses(rows):
    out = {}
    for index, session in enumerate(rows):
        for cloud in session:
            key = f"{index}/{cloud['id']}"
            if key in out:
                raise ValueError("Duplicate cloud id")
            out[key] = matrix(cloud["matrix"])
    return out
