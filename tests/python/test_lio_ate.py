import sys

import pytest

from scripts import lio_ate


def compare(tmp_path, monkeypatch, golden_rows, candidate_rows, *options):
    golden, candidate = tmp_path / "golden.tum", tmp_path / "candidate.tum"
    golden.write_text(golden_rows)
    candidate.write_text(candidate_rows)
    monkeypatch.setattr(sys, "argv", ["lio_ate.py", str(golden), str(candidate), *options])
    return lio_ate.main()


def test_load_ignores_comments_and_keeps_timestamp_precision(tmp_path):
    path = tmp_path / "t.tum"
    path.write_text("   # comment\n\n1779265610.934912512 -1 0.25 3 0 0 0 1\n")
    assert lio_ate.load(path) == (["1779265610.934912512"], [(-1, 0.25, 3)])


def test_position_rmse_without_alignment(tmp_path, monkeypatch, capsys):
    golden = "0 0 0 0 0 0 0 1\n1 0 0 0 0 0 0 1\n"
    moved = "0 0 0 0 1 0 0 0\n1 0 0.003 0.004 1 0 0 0\n"
    assert compare(tmp_path, monkeypatch, golden, moved, "--max-ate-m", "0.0036") == 0
    assert "ATE RMSE 3.54 mm  max 5.00 mm  final 5.00 mm" in capsys.readouterr().out
    assert compare(tmp_path, monkeypatch, golden, moved) == 1


@pytest.mark.parametrize(("offset", "status"), [("0.001", 0), ("0.001001", 1)])
def test_default_millimetre_limit_is_inclusive(tmp_path, monkeypatch, offset, status):
    assert compare(tmp_path, monkeypatch, "1 0 0 0 0 0 0 1", f"1 {offset} 0 0 1 0 0 0") == status


@pytest.mark.parametrize(
    ("timestamp", "status"),
    [("1779265610.934902512", 0), ("1779265610.934922512", 0), ("1779265610.934922513", 2)],
)
def test_epoch_timestamp_limit_in_both_directions(tmp_path, monkeypatch, timestamp, status):
    golden = "1779265610.934912512 0 0 0 0 0 0 1"
    assert compare(tmp_path, monkeypatch, golden, f"{timestamp} 0 0 0 0 0 0 1") == status


@pytest.mark.parametrize(
    "candidate",
    ["", "1 0 0", "nan 0 0 0 0 0 0 1", "1 nan 0 0 0 0 0 1", "1 0 0 inf 0 0 0 1", "1 bad 0 0 0 0 0 1"],
)
def test_uncomparable_input_exits_two(tmp_path, monkeypatch, candidate):
    assert compare(tmp_path, monkeypatch, "1 0 0 0 0 0 0 1", candidate) == 2


def test_empty_trajectories_are_not_a_match(tmp_path, monkeypatch):
    assert compare(tmp_path, monkeypatch, "# empty", "") == 2


@pytest.mark.parametrize(("option", "limit"), [("--max-ate-m", "nan"), ("--max-dt-s", "inf"), ("--max-dt-s", "-1")])
def test_invalid_limits_are_argument_errors(tmp_path, monkeypatch, option, limit):
    row = "1 0 0 0 0 0 0 1"
    with pytest.raises(SystemExit) as exc:
        compare(tmp_path, monkeypatch, row, row, option, limit)
    assert exc.value.code == 2


def test_position_only_and_full_tum_rows_are_compatible(tmp_path, monkeypatch):
    assert compare(tmp_path, monkeypatch, "1 0 0 0", "1 0 0 0 0 0 0 -1") == 0


@pytest.mark.parametrize("rotation", ["0 0 0", "0 0 nan 1", "bad 0 0 1"])
def test_malformed_tum_rotation_exits_two(tmp_path, monkeypatch, rotation):
    assert compare(tmp_path, monkeypatch, "1 0 0 0", f"1 0 0 0 {rotation}") == 2


def test_single_spike_above_one_mm_can_pass_position_rmse_gate(tmp_path, monkeypatch):
    golden = "\n".join(f"{i} 0 0 0" for i in range(9))
    candidate = golden.replace("4 0 0 0", "4 0.002 0 0")
    assert compare(tmp_path, monkeypatch, golden, candidate) == 0


def test_zero_limits_match_coincident_poses_in_original_order(tmp_path, monkeypatch):
    rows = "1 -2 0 0\n2 1 4 0"
    assert compare(tmp_path, monkeypatch, rows, rows, "--max-dt-s", "0", "--max-ate-m", "0") == 0


def test_missing_candidate_is_uncomparable(tmp_path, monkeypatch, capsys):
    golden = tmp_path / "golden.tum"
    golden.write_text("0 1 2 3")
    monkeypatch.setattr(sys, "argv", ["lio_ate.py", str(golden), str(tmp_path / "missing.tum")])
    assert lio_ate.main() == 2
    assert "missing.tum" in capsys.readouterr().err
