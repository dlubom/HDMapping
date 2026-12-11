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
