"""Recompute the blinded packet from an extracted evidence-* artifact. No rebuild or network."""

import argparse
import sys
import tempfile
from pathlib import Path

from analysis_report import evaluate
from measurements import read, sha, write


def verify(root):
    for name, digest in read(root / "digests.json").items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()) or sha(path) != digest:
            raise ValueError(f"Corrupt artifact: {name}")
    if sha(root / "blind.json") != read(root / "key.json")["sha256"]:
        raise ValueError("Blind packet digest differs")


def angular_roundoff(original, current, path=()):
    """Bound and report platform rounding in derived angular statistics only."""
    if original == current:
        return 0.0
    if isinstance(original, dict) and isinstance(current, dict) and original.keys() == current.keys():
        return max(angular_roundoff(v, current[k], path + (k,)) for k, v in original.items())
    if isinstance(original, list) and isinstance(current, list) and len(original) == len(current):
        return max(angular_roundoff(a, b, path + (i,)) for i, (a, b) in enumerate(zip(original, current)))
    if path[-1:] == ("max_deg",) or path[-3:-1] == ("quantiles", "deg"):
        if isinstance(original, float) and isinstance(current, float) and abs(original - current) <= 1e-12:
            return abs(original - current)
    raise ValueError(f"Recomputed packet differs at {path}")


def replay(root, report_roundoff=False):
    verify(root)
    result = read(root / "result.json")
    paths = [root / f"r{i + 1}" for i in range(len(result["runs"]))]
    if result["order"] == "BA":
        paths.reverse()
    runs = [read(path / "run.json") for path in paths]
    packet = evaluate(paths, runs, dict(result.get("limits", {})), result["stage"] == "pilot")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "blind.json"
        write(target, packet)
        original, current = read(root / "blind.json"), read(target)
        if report_roundoff:
            delta = angular_roundoff(original, current)
            print(f"Maximum difference in derived angle statistics {delta:.6g} degrees", file=sys.stderr)
        elif original != current:
            raise ValueError("Recomputed packet differs")
    return packet["quality"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--report-angle-roundoff",
        action="store_true",
        help="Report differences up to 1e-12 degrees in derived angle statistics when replaying on another OS.",
    )
    args = parser.parse_args()
    print(replay(args.directory, args.report_angle_roundoff))
