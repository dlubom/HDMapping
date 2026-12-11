"""Recompute the blinded packet from an extracted evidence-* artifact. No rebuild or network."""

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


def replay(root):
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
        if read(target) != read(root / "blind.json"):
            raise ValueError("Recomputed packet differs")
    return packet["quality"]


if __name__ == "__main__":
    print(replay(Path(sys.argv[1])))
