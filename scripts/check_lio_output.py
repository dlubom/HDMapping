#!/usr/bin/env python3
"""Check a fresh calibration-room Step 1 result and optionally its default Step 2 export."""

import argparse
import csv
import json
import math
from pathlib import Path

from lio_to_tum import multiply, quaternion, read_poses


def poses(folder):
    (report,) = folder.glob("HDMapping_results_*.json")
    analysis = json.loads(report.read_bytes())["run_analysis"]
    if analysis["status"] != "completed" or analysis["errors"]:
        raise ValueError(f"{report}: {analysis['status']}, errors: {analysis['errors']}")

    session = json.loads((folder / "session.mjs").read_bytes())
    scans = [entry["file_name"] for entry in session["laz_file_names"]]
    settings = session["Session Settings"]
    initial = settings["initial_poses_file_name"]
    current = settings["poses_file_name"]
    if initial != "session_ini_poses.mri" or current != "session_poses.mrp":
        raise ValueError("Step 1 session does not reference its local pose files")
    chunks = read_poses(folder / initial)
    if scans != [f"scan_lio_{i}.laz" for i in chunks] or chunks != read_poses(folder / current):
        raise ValueError("Step 1 scan list, initial and current poses disagree")

    previous = -math.inf
    for name, (index, chunk) in zip(scans, chunks.items(), strict=True):
        if not (folder / name).stat().st_size:
            raise ValueError(f"Missing or empty session scan: {name}")
        path = folder / f"trajectory_lio_{index}.csv"
        with path.open() as stream:
            columns = next(stream).split()
            if len(columns) < 14 or columns[0] != "timestamp_nanoseconds" or columns[13] != "timestampUnix_nanoseconds":
                raise ValueError(f"{path}: missing timestamp columns")
            count = 0
            for line, text in enumerate(stream, 2):
                row = list(map(float, text.split()))
                if len(row) != len(columns) or not all(map(math.isfinite, row)) or row[0] <= previous:
                    raise ValueError(f"{path}:{line}: invalid pose or out-of-order time")
                previous = row[0]
                local = [row[1:5], row[5:9], row[9:13], [0, 0, 0, 1]]
                pose = multiply(chunk, local)
                xyz = [r[3] for r in pose[:3]]
                q = quaternion(pose)
                # The chunk pose is written with six significant digits.
                if not all(map(math.isfinite, xyz)) or not math.isclose(math.hypot(*q), 1, abs_tol=1e-5):
                    raise ValueError(f"{path}:{line}: invalid global pose")
                yield [row[0], row[13]], xyz, q
                count += 1
            if not count:
                raise ValueError(f"{path}: no poses")


def check_export(expected, path):
    with path.open(newline="") as stream:
        rows = csv.reader(stream)
        for line, ((times, xyz, q), row) in enumerate(zip(expected, rows, strict=True), 1):
            values = list(map(float, row))
            if len(values) != 9 or not all(map(math.isfinite, values)):
                raise ValueError(f"{path}:{line}: expected nine finite values")
            if values[:2] != times or math.dist(xyz, values[2:5]) > 1e-6:
                raise ValueError(f"{path}:{line}: timestamps or position differ from Step 1")
            # Eigen may choose the opposite sign for the same rotation.
            rotation = values[5:]
            if min(math.dist(q, rotation), math.dist(q, [-v for v in rotation])) > 1e-5:
                raise ValueError(f"{path}:{line}: rotation differs from Step 1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("export_csv", nargs="?", type=Path)
    args = parser.parse_args()
    expected = list(poses(args.folder))
    if not expected:
        raise ValueError("Empty Step 1 trajectory")
    if args.export_csv:
        check_export(expected, args.export_csv)
    print(f"Checked {len(expected)} poses")
