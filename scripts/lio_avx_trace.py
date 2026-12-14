"""Compare Windows Step 1 traces without rounding the optimizer state."""

import csv
from itertools import zip_longest
import json
from pathlib import Path
import struct
import sys

from windows_lio_avx2_ab import CONTROL_RUN

# Full TUMs from Actions 48818777804 (A, B) and 49175496242 (controlled C).
EXPECTED = {
    "1-A": "6961e21308ea77a8318c85cbb6266aeae72e34662578065fc3ebc99892fd4fe2",
    CONTROL_RUN: "a7d5c922705910b223f7612db8cf1c36bb48c408c09dfb38ca725a57e948727d",
    "3-B": "0ebf07c9aec734f64a410f6850a5d990583dbdc6bcfc5a98ab6d3ee06ebb3b94",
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


def optimizer_records(path):
    # Cell creation order can differ between the two map threads.
    for key, data in records(path):
        if key[2] not in ("cell_pair", "cell_third"):
            yield key, data


def compare(artifacts, candidate):
    first = {}
    seen = set()
    normals = {}
    trace_a = optimizer_records(artifacts / "1-A" / "trace.bin")
    trace_b = optimizer_records(artifacts / candidate / "trace.bin")
    with (artifacts / candidate / "trace.csv").open("w", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(("node", "iteration", "stage", "first_index_0", "A", candidate, "changed", "max_abs"))
        for a, b in zip_longest(trace_a, trace_b):
            if not a or not b or a[0] != b[0]:
                raise ValueError(f"Trace order differs: {a and a[0]} vs {b and b[0]}")
            node, iteration, stage = a[0]
            if a[0] in seen:
                raise ValueError(f"Duplicate trace record {a[0]}")
            seen.add(a[0])
            if stage in ("normal_before", "normal_used"):
                if (node, iteration) != (129, 0):
                    raise ValueError(f"Unexpected intervention at {a[0]}")
                normals[stage] = [struct.unpack("<3d", data) for data in (a[1], b[1])]
            diff = difference(a[1], b[1])
            rows.writerow((*a[0], *(diff or ("", "", "", 0, 0))))
            if diff and node >= 599 and stage not in first:
                first[stage] = dict(node=node, iteration=iteration, index=diff[0], A=diff[1], candidate=diff[2],
                                    changed=diff[3], max_abs=diff[4])
    for node in range(599, 606):
        for stage in ("initial", "entry", "points", "predicted"):
            if (node, 0, stage) not in seen:
                raise ValueError(f"Missing {stage} at node {node}")
        final, = [i for n, i, stage in seen if n == node and stage == "final"]
        if not final:
            raise ValueError(f"No iterations at node {node}")
        for i in range(1, final + 1):
            for stage in ("keys", "buckets", "accepted", "AtPA", "AtPB", "solution", "updated", "delta"):
                if (node, i, stage) not in seen:
                    raise ValueError(f"Missing {stage} at node {node}, iteration {i}")
    generic, before = normals["normal_before"]
    if candidate == CONTROL_RUN and before == generic:
        raise ValueError("No AVX normal difference at node 129")
    if normals["normal_used"] != [generic, generic if candidate == CONTROL_RUN else before]:
        raise ValueError(f"Unexpected normal at node 129 for {candidate}")
    return {"node129": normals, "first_in_window": first}


def main(root):
    artifacts = root / "artifacts"
    runs = {run: json.loads((artifacts / run / "metrics.json").read_text()) for run in EXPECTED}
    reproduced = {run: runs[run]["sha256"] == digest for run, digest in EXPECTED.items()}
    report = {"matches_previous_tum": reproduced}
    for run in (CONTROL_RUN, "3-B"):
        report[run] = compare(artifacts, run)
    text = json.dumps(report, indent=2, allow_nan=False)
    (artifacts / "diagnosis.json").write_text(text + "\n")
    print(text, flush=True)
    if not all(reproduced.values()):
        raise RuntimeError("The diagnostic runs did not reproduce the original experiment")
    return int(any(run["ate_exit_code"] != 0 for run in runs.values()))


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
