"""Step 1 must report missing trajectory coverage without changing the saved poses (#773)."""

import json
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def write_las(path, times, omit):
    # Uncompressed LAS 1.2, point format 1 (GPS time). No external Python packages.
    header = bytearray(227)
    struct.pack_into("<4s20xBB", header, 0, b"LASF", 1, 2)
    count = len(times) - len(omit)
    struct.pack_into("<HI4xBHII", header, 94, 227, 227, 1, 28, count, count)
    struct.pack_into("<3d", header, 131, 0.001, 0.001, 0.001)
    struct.pack_into("<6d", header, 179, 2, -2, 2, -2, 0.6, -0.6)
    with path.open("wb") as stream:
        stream.write(header)
        for i, t in enumerate(times):
            if i in omit:
                continue
            # A stationary scanner facing four walls.
            x, y = math.cos(i * math.tau / 1001), math.sin(i * math.tau / 1001)
            scale = 2000 / max(abs(x), abs(y))
            stream.write(struct.pack("<iiiHB5xd", round(x * scale), round(y * scale),
                                     (i % 7 - 3) * 200, 64, 9, t))


def run(skipped):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "calibration.json").write_text('{"calibration":{"SIM":{"identity":true}},"imuToUse":"SIM"}')
        for chunk in (0, 1):
            (folder / f"lidar{chunk:04}.sn").write_text("0 SIM\n")
            with (folder / f"imu{chunk:04}.csv").open("w") as imu:
                imu.write("timestamp gyroX gyroY gyroZ accX accY accZ imuId timestampUnix\n")
                for i in (range(200) if chunk == 0 else range(200, 801)):
                    ns = 1_000_000_000_000 + i * 5_000_000
                    imu.write(f"{ns} 0 0 0 0 0 1 0 {ns}\n")
            # Step 1 skips the first file and uses 10,000 points for initialization.
            times = [1000 + chunk + i / 10000 for i in range(10000)]
            omit = set()
            if chunk:
                times.extend(1002 + i / 10010 for i in range(20 * 1001))
                omit = {10000 + window * 1001 + 500 for window in skipped}
            write_las(folder / f"lidar{chunk:04}.las", times, omit)

        log = subprocess.check_output([*sys.argv[1:], tmp])
        out = folder / "lio_result_0"
        report = json.loads(next(out.glob("HDMapping_results_*.json")).read_bytes())["run_analysis"]
        assert report["status"] == "completed" and not report["errors"], report["errors"]
        rows = (out / "trajectory_lio_0.csv").read_text().splitlines()[1:]
        expected = [1_002_000_000_000 + i * 5_000_000 for i in range(400) if i // 20 not in skipped]
        assert [int(row.split()[0]) for row in rows] == expected, (skipped, len(rows))
        print(f"skipped={skipped}, {len(rows)} poses, completed")
        return report, log.count(b"Warning: trajectory gaps")


control, control_warnings = run(set())
sparse, sparse_warnings = run({10})
assert control_warnings == 0 and sparse_warnings == 1, "Expected one trajectory warning only at 1000 points"
assert control["trajectory_gaps"]["skipped_windows"] == 0
gaps = sparse["trajectory_gaps"]
assert gaps["skipped_windows"] == gaps["count"] == 1
# The saved poses are 105 ms apart, but only 100 ms of coverage was removed.
assert math.isclose(gaps["total_missing_seconds"], 0.1)
assert math.isclose(gaps["longest_gap_seconds"], 0.1)

multiple, warnings = run({0, 9, 10, 19})
gaps = multiple["trajectory_gaps"]
assert warnings == 1 and gaps["skipped_windows"] == 4 and gaps["count"] == 3
assert math.isclose(gaps["total_missing_seconds"], 0.4)
assert math.isclose(gaps["longest_gap_seconds"], 0.2)
