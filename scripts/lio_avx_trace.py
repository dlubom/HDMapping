"""Compare Windows Step 1 traces without rounding the optimizer state."""

import csv
import hashlib
import struct
from itertools import zip_longest
import json
from pathlib import Path
import sys

# SHA-256 of the uninstrumented full TUMs from Actions run 48818777804.
EXPECTED = {
    "1-A": "6961e21308ea77a8318c85cbb6266aeae72e34662578065fc3ebc99892fd4fe2",
    "2-C": "701e402341b9c0b11891e24fc83641d8f5a769440d5adc834dc7e7b7e476a095",
}


def records(path):
    with path.open("rb") as stream:
        while header := stream.readline():
            node, iteration, stage, count = header.decode("ascii").split()
            data = stream.read(8 * int(count))
            if len(data) != 8 * int(count):
                raise ValueError(f"Truncated {path} at {header}")
            yield (int(node), int(iteration), stage), data


def difference(a, c):
    if a == c:
        return None
    left, right = memoryview(a).cast("d"), memoryview(c).cast("d")
    first = None
    count, maximum = 0, 0.0
    for i, (x, y) in enumerate(zip_longest(left, right)):
        if x != y:
            if first is None:
                first = (i, x, y)
            count += 1
            if x is not None and y is not None:
                maximum = max(maximum, abs(x - y))
    # A sign bit on zero is not a numerical difference.
    if first is not None:
        return (*first, count, maximum if len(a) == len(c) else None)


def compare(root, artifacts):
    first = {}
    snapshots = artifacts / "snapshots"
    snapshots.mkdir()
    seen = set()
    finished = set()
    with (artifacts / "trace.csv").open("w", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(("node", "iteration", "stage", "first_index_0", "A", "C", "changed", "max_abs"))
        for a, c in zip_longest(records(root / "1-A.bin"), records(root / "2-C.bin")):
            if not a or not c or a[0] != c[0]:
                raise ValueError(f"Trace order differs: {a and a[0]} vs {c and c[0]}")
            node, iteration, stage = a[0]
            seen.add(a[0])
            if stage == "final":
                finished.add(node)
            diff = difference(a[1], c[1])
            rows.writerow((*a[0], *(diff or ("", "", "", 0, 0))))
            if stage in ("cell_pair", "cell_third", "initial_inverse_probe") or (node == 1 and stage == "initial"):
                for label, record in zip(("A", "C"), (a, c)):
                    (snapshots / f"{stage}-{label}.bin").write_bytes(record[1])
            if not diff:
                continue
            for key in [stage] + ([f"node129_{stage}"] if node == 129 else []):
                if key not in first:
                    first[key] = dict(node=node, iteration=iteration, index=diff[0], A=diff[1], C=diff[2],
                                      changed=diff[3], max_abs=diff[4])
                    for label, record in zip(("A", "C"), (a, c)):
                        (snapshots / f"{key}-{label}.bin").write_bytes(record[1])
    for node in range(1, 132):
        for stage in ("initial", "entry", "predicted"):
            if (node, 0, stage) not in seen:
                raise ValueError(f"Missing {stage} at node {node}")
        if (node, 1, "solution") not in seen or node not in finished:
            raise ValueError(f"Incomplete node {node}")
    return first


def control_trace(root, run):
    # Hash the exact binary prefix through normal_before, including the original AVX normal.
    full = hashlib.sha256()
    snapshots = root / "artifacts" / run / "control"
    snapshots.mkdir()
    normals = {}
    for (node, iteration, stage), data in records(root / f"{run}.bin"):
        full.update(f"{node} {iteration} {stage} {len(data) // 8}\n".encode("ascii"))
        full.update(data)
        if stage in ("normal_before", "normal_used"):
            if node != 129 or iteration != 0 or stage in normals:
                raise ValueError(f"Unexpected intervention at {node}, {iteration}")
            if stage == "normal_before":
                prefix = full.copy()
            normals[stage] = struct.unpack("<3d", data)
        if node == 129 and (iteration == 1 or stage in ("predicted", "final")):
            (snapshots / f"{stage}.bin").write_bytes(data)
        if node > 129 and stage == "final":
            (snapshots / f"final-{node}.bin").write_bytes(data)
    if len(normals) != 2 or not (snapshots / "final-131.bin").exists():
        raise ValueError(f"Incomplete control trace for {run}")
    return dict(**normals, prefix_sha256=prefix.hexdigest(), trace_sha256=full.hexdigest())


def check_control(root, runs, controls):
    traces = {run: control_trace(root, run) for run in runs}
    a, c = traces["1-A"], traces["2-C"]
    if a["normal_before"] != a["normal_used"] or c["normal_before"] != c["normal_used"]:
        raise ValueError("A baseline normal was modified")
    if a["normal_used"] == c["normal_used"]:
        raise ValueError("No baseline normal difference")
    for run in controls:
        if traces[run]["prefix_sha256"] != c["prefix_sha256"] or traces[run]["normal_used"] != a["normal_used"]:
            raise ValueError(f"Intervention mismatch in {run}")
    for key in ("trace_sha256", "sha256"):
        source = traces if key == "trace_sha256" else runs
        if len({source[run][key] for run in controls}) != 1:
            raise ValueError(f"Control repeats differ in {key}")
    return traces


def main(root):
    from windows_lio_avx2_ab import CONTROL_RUNS

    artifacts = root / "artifacts"
    runs = {run: json.loads((artifacts / run / "metrics.json").read_text()) for run in (*EXPECTED, *CONTROL_RUNS)}
    reproduced = {run: runs[run]["sha256"] == digest for run, digest in EXPECTED.items()}
    report = {"matches_uninstrumented": reproduced, "first_differences": compare(root, artifacts)}
    report["control"] = check_control(root, runs, CONTROL_RUNS)
    text = json.dumps(report, indent=2, allow_nan=False)
    (artifacts / "diagnosis.json").write_text(text + "\n")
    print(text, flush=True)
    if not all(reproduced.values()) or not report["first_differences"]:
        raise RuntimeError("The diagnostic runs did not reproduce the original experiment")
    # Keep the standard ATE failure visible even when the probes reproduce both outputs.
    return int(any(run["ate_exit_code"] != 0 for run in runs.values()))


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
