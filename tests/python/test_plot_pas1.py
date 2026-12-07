import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from python_scripts import pas1

SCRIPT = Path(pas1.__file__).resolve()


def cli(folder, *args):
    return subprocess.run(
        [sys.executable, SCRIPT, *args], cwd=folder, capture_output=True, text=True, timeout=5, check=False
    )


def test_help_and_unrecognized_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    for args, message, code in [
        ((), "Usage examples", 0),
        (("h",), "Progressive Sets", 0),
        (("help",), "Sliding Window Sets", 0),
        (("bad",), "Unknown argument", 1),
    ]:
        result = cli(tmp_path, *args)
        assert result.returncode == code
        assert message in result.stdout


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("g1", "2", "8", "2"), [(1, 2), (1, 4)]),
        (("g2", "3", "1"), [(1, 2), (4, 5)]),
        (("g3", "1", "invalid", "5", "8", "2"), [(1, 1), (1, 5)]),
    ],
)
def test_generated_sets_copy_exact_chunks_and_preserve_existing_sets(tmp_path, args, expected):
    names = {f"scan{i:04d}.laz" for i in [1, 2, 4, 5]} | {
        "imu0002.csv",
        "serial0001.sn",
        "device7_chunk0002.csv",
        "fix0004.nmea",
        "pose0005.json",
        "location0005.gnss",
    }
    for name in names | {"plot0004.png", "a1.csv"}:
        (tmp_path / name).write_text(name)
    (tmp_path / "junk0001.csv").mkdir()
    result = cli(tmp_path, *args)
    assert result.returncode == 0, result.stdout + result.stderr
    destinations = {f"set_{start:04d}-{end:04d}" for start, end in expected}
    assert {p.name for p in tmp_path.glob("set_*")} == destinations
    for start, end in expected:
        subset = tmp_path / f"set_{start:04d}-{end:04d}"
        assert {p.name: p.read_text() for p in subset.iterdir()} == {
            name: name for name in names if start <= int(Path(name).stem[-4:]) <= end
        }
    first = next(tmp_path.glob("set_*"))
    item = next(first.iterdir())
    item.write_text("already processed")
    assert cli(tmp_path, *args).returncode == 0
    assert item.read_text() == "already processed"


@pytest.mark.parametrize(
    ("overlap", "expected"), [("0", [(1, 3), (4, 5)]), ("1", [(1, 3), (3, 5)]), ("2", [(1, 3), (2, 4), (3, 5)])]
)
def test_sliding_windows_share_requested_number_of_chunks(tmp_path, overlap, expected):
    for i in range(1, 6):
        (tmp_path / f"scan{i:04d}.laz").touch()
    assert cli(tmp_path, "g2", "3", overlap).returncode == 0
    assert {folder.name: sorted(file.name for file in folder.iterdir()) for folder in tmp_path.glob("set_*")} == {
        f"set_{first:04d}-{last:04d}": [f"scan{i:04d}.laz" for i in range(first, last + 1)] for first, last in expected
    }


@pytest.mark.parametrize("args", [("g1", "1", "2", "0"), ("g2", "1", "1"), ("g2", "2", "-1")])
def test_invalid_nonadvancing_window_is_rejected(tmp_path, args):
    (tmp_path / "scan0001.laz").touch()
    assert cli(tmp_path, *args).returncode != 0
    assert not list(tmp_path.glob("set_*"))


def test_default_multiple_target_set_ends_at_25(tmp_path):
    for i in [24, 25, 26]:
        (tmp_path / f"scan{i:04d}.laz").touch()
    assert cli(tmp_path, "g3").returncode == 0
    assert {p.name for p in (tmp_path / "set_0024-0025").iterdir()} == {"scan0024.laz", "scan0025.laz"}


def test_no_input(tmp_path):
    assert cli(tmp_path, "g1").returncode == 1
    assert not list(tmp_path.glob("set_*"))


@pytest.mark.parametrize(
    ("first", "last", "seconds"),
    [
        ("", "5000000000", 3),
        ("bad", "5000000000", 0),
        ("timestamp-corrupt", "5000000000", 0),
        ("0", "", 2),
        ("0", "bad", 0),
        ("1000000000 x", "3250000000,x", 2.25),
    ],
)
def test_imu_duration_reads_first_and_last_chunk(tmp_path, first, last, seconds):
    assert pas1.calculate_td2(tmp_path) == 0
    (tmp_path / "imu0002.csv").write_text(last)
    (tmp_path / "imu0001.csv").write_text(first + "\n2000000000")
    assert pas1.calculate_td2(tmp_path) == seconds


def test_headered_imu_chunks_skip_empty_edges_and_trailing_blanks(tmp_path):
    header = "timestamp gyroX gyroY gyroZ accX accY accZ imuId timestampUnix\n"
    for i, contents in enumerate(
        [header, "", header + "1724282368309929810 0\n", header + "1724282398332346170 0\n  \n", " \n", header]
    ):
        (tmp_path / f"imu{i:04d}.csv").write_text(contents)
    assert pas1.calculate_td2(tmp_path) == pytest.approx(30.02241636, rel=0, abs=1e-12)


def test_empty_and_header_only_imu_series(tmp_path):
    (tmp_path / "imu0000.csv").write_text("timestamp gyroX\n\n")
    (tmp_path / "imu0001.csv").touch()
    assert pas1.calculate_td2(tmp_path) == 0


def test_processing_logs_only_selected_directories(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(pas1.def_config, "working_dir", "")
    exe = tmp_path / "processor"
    exe.touch()
    monkeypatch.setattr(pas1, "exe_path", exe)
    recordings = ["set_0001-0002", "ordinary survey"]
    for folder in recordings:
        survey = tmp_path / folder
        survey.mkdir()
        (survey / "imu0001.csv").write_text("timestamp gyroX\n1000000000 0\n3500000000 1\n\n")
    (tmp_path / "junk").mkdir()
    (tmp_path / "junk" / "123.csv").touch()
    now = datetime(2025, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(pas1, "datetime", SimpleNamespace(now=lambda: now))
    processed = []

    def process(cmd, *, check):
        nonlocal now
        now += timedelta(seconds=10)
        app, folder, config, destination = cmd
        assert app == str(exe) and config == str(pas1.config_file)
        assert Path(destination).parent == Path(folder)
        (Path(destination) / "result.txt").write_text(folder)
        processed.append(folder)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", process)
    for mode, expected in [("set", recordings[:1]), ("all", sorted(recordings))]:
        monkeypatch.setattr(sys, "argv", ["pas1.py", mode])
        now += timedelta(days=1)
        processed.clear()
        pas1.main()
        assert processed == expected
        for folder in expected:
            output = next((tmp_path / folder).glob("res_*_F2_10")) / "result.txt"
            assert output.read_text() == folder
    log = (tmp_path / "procesare_log.tsv").read_text()
    assert log.count("Folder\tStart_date\t") == 1
    rows = [line.split("\t") for line in log.splitlines() if "\t" in line][1:]
    assert [row[0] for row in rows] == [*recordings[:1], *sorted(recordings)]
    assert all(len(row) == 8 and row[5:] == ["10.00", "2.50", "400.00%"] for row in rows)


def test_processor_failure_propagates_without_success_result(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(pas1.def_config, "working_dir", "")
    exe = tmp_path / "processor"
    exe.touch()
    monkeypatch.setattr(pas1, "exe_path", exe)
    target = tmp_path / "set_0001-0002"
    target.mkdir()
    monkeypatch.setattr(sys, "argv", ["pas1.py", "set"])
    monkeypatch.setattr(subprocess, "run", lambda cmd, *, check: subprocess.CompletedProcess(cmd, 19))
    with pytest.raises(SystemExit) as failure:
        pas1.main()
    assert failure.value.code == 19
    assert not list(target.glob("res_*_F*"))
    assert "Processing failed (exit 19)" in (tmp_path / "procesare_log.tsv").read_text()
