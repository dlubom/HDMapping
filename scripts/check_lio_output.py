#!/usr/bin/env python3
"""Check a fresh calibration-room Step 1 result and optionally its default Step 2 export."""

import argparse
import csv
import json
import math
from decimal import Decimal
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
    # Both files come from the same writer until Step 2 edits the current poses.
    tokens = (folder / initial).read_text().split()
    if tokens != (folder / current).read_text().split():
        raise ValueError("Step 1 initial and current poses disagree")
    # Each record contains the scan name followed by a 4 x 4 matrix.
    if len(tokens) != 1 + 17 * len(scans) or int(tokens[0]) != len(scans) or tokens[1::17] != scans:
        raise ValueError("Session and pose file refer to different scans")
    chunks = read_poses(folder / initial)
    if scans != [f"scan_lio_{i}.laz" for i in chunks]:
        raise ValueError("Unexpected or duplicate scan names")
    if set(folder.glob("trajectory_lio_*.csv")) != {folder / f"trajectory_lio_{i}.csv" for i in chunks}:
        raise ValueError("Missing or orphaned trajectory files")

    matrix = [f"pose{r}{c}" for r in range(3) for c in range(4)]
    required = ["timestamp_nanoseconds", *matrix, "timestampUnix_nanoseconds", "om_rad", "fi_rad", "ka_rad"]
    previous = Decimal("-Infinity")
    for name, (index, chunk) in zip(scans, chunks.items(), strict=True):
        if chunk[3] != [0, 0, 0, 1] or not all(math.isfinite(x) for row in chunk for x in row):
            raise ValueError(f"{name}: invalid pose matrix")
        if not (folder / name).stat().st_size:
            raise ValueError(f"Missing or empty session scan: {name}")
        path = folder / f"trajectory_lio_{index}.csv"
        with path.open() as stream:
            columns = next(stream).split()
            if columns[:len(required)] != required:
                raise ValueError(f"{path}: unexpected trajectory columns")
            count = 0
            for line, text in enumerate(stream, 2):
                fields = text.split()
                row = list(map(float, fields))
                if len(row) != len(columns) or not all(map(math.isfinite, row)):
                    raise ValueError(f"{path}:{line}: invalid pose")
                # Converting epoch nanoseconds to float can hide a change of several nanoseconds.
                times = [Decimal(fields[0]), Decimal(fields[13])]
                if times[0] <= previous:
                    raise ValueError(f"{path}:{line}: out-of-order time")
                previous = times[0]
                local = [row[1:5], row[5:9], row[9:13], [0, 0, 0, 1]]
                pose = multiply(chunk, local)
                xyz = [r[3] for r in pose[:3]]
                q = quaternion(pose)
                # The chunk pose is written with six significant digits.
                if not all(map(math.isfinite, xyz)) or not math.isclose(math.hypot(*q), 1, abs_tol=1e-5):
                    raise ValueError(f"{path}:{line}: invalid global pose")
                yield times, xyz, q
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
            if list(map(Decimal, row[:2])) != times or math.dist(xyz, values[2:5]) > 1e-6:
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
