import os
import sys

import pytest

from scripts import resample_imu as imu


def csv(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)
    return path


def test_windows_cross_files_and_preserve_ids_and_integer_clocks(tmp_path):
    header = "timestamp gyroX imuId timestampUnix\n"
    base = 1_779_265_610_934_910_000
    a = csv(tmp_path / "imu0.csv", header + f"{base + 8} -2 01 {base + 13}\n{base + 2} 7 02 {base + 11}\n")
    b = csv(tmp_path / "imu1.csv", header + f"{base + 10} 9 01 {base + 20}\n{base + 1} 3 01 {base + 10}\n")
    assert imu.resample_series([a, b], 100_000_000) == {
        a: (header.split(), [[str(base + 2), "7", "02", str(base + 11)]]),
        b: (
            header.split(),
            [[str(base + 4), "0.5", "01", str(base + 11)], [str(base + 10), "9", "01", str(base + 20)]],
        ),
    }


def test_external_imu_without_id_and_empty_chunk(tmp_path):
    header = "timestamp gyroX\n"
    a = csv(tmp_path / "a.csv", header)
    b = csv(tmp_path / "b.csv", header + "0 1\n4 0\n9 0\n")
    assert imu.resample_series([a, b], 100_000_000) == {
        a: (header.split(), []),
        b: (header.split(), [["4", "0.333333333"]]),
    }


def test_unsorted_stream_rate_uses_distinct_time_extrema(tmp_path):
    p = csv(tmp_path / "imu.csv", "timestamp a\n1000000 1\n3000000 2\n1000000 3\n")
    assert imu.input_rate([p]) == 1000


def test_rate_counts_intervals_within_each_imu(tmp_path):
    p = csv(tmp_path / "imu.csv", "timestamp imuId\n0 0\n1000000 0\n10000000 1\n11000000 1\n")
    assert imu.input_rate([p]) == 1000


@pytest.mark.parametrize("data", ["", "0 0\n", "42 0\n42 0\n", "0 0\n10000 1\n"])
def test_rate_requires_an_interval_within_a_stream(tmp_path, data):
    assert imu.input_rate([csv(tmp_path / "i.csv", "timestamp imuId\n" + data)]) is None


def test_mixed_headers_report_source(tmp_path):
    a = csv(tmp_path / "a.csv", "timestamp a\n1 1\n")
    b = csv(tmp_path / "b.csv", "timestamp b\n2 1\n")
    with pytest.raises(SystemExit, match="b.csv"):
        imu.resample_series([a, b], 200)


def test_folder_cli_preserves_raw_scan_and_filters_derived_folders(tmp_path, monkeypatch):
    folder = tmp_path / "scan"
    source = csv(folder / "imu0000.csv", "timestamp gyroX\n0 1\n2500000 3\n5000000 9\n")
    csv(folder / "MURATA_IMU/external.csv", "timestamp gyroX\n0 1\n10000000 4\n")
    csv(folder / "MURATA_IMU/id.txt", "board-7")
    csv(folder / "calibration.json", "{}")
    csv(folder / "lio_result_0/noise.csv", "pose x y\n1 0 0\n")
    monkeypatch.setattr(sys, "argv", ["resample_imu.py", str(folder)])
    imu.main()
    output = tmp_path / "scan_imu200hz"
    assert (output / source.name).read_text() == "timestamp gyroX\n1250000 2\n5000000 9\n"
    assert source.read_text() == "timestamp gyroX\n0 1\n2500000 3\n5000000 9\n"
    for p in ["calibration.json", "MURATA_IMU/id.txt", "MURATA_IMU/external.csv"]:
        assert (output / p).read_bytes() == (folder / p).read_bytes()
    assert not (output / "lio_result_0").exists()


@pytest.mark.parametrize("rate", ["0", "-1", "inf", "nan", "3000000000"])
def test_cli_rejects_unrepresentable_rate(tmp_path, monkeypatch, rate):
    source = csv(tmp_path / "i.csv", "timestamp a\n0 3\n1000000 1\n")
    monkeypatch.setattr(sys, "argv", ["resample_imu.py", str(source), "-o", str(tmp_path / "out"), "--rate", rate])
    with pytest.raises(SystemExit, match="rate"):
        imu.main()


def test_individual_mode_prevents_name_collision(tmp_path, monkeypatch):
    a = csv(tmp_path / "a/imu.csv", "timestamp value\n0 4\n")
    b = csv(tmp_path / "b/imu.csv", "timestamp value\n10000000 2\n")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["resample_imu.py", str(a), str(b), "-o", str(out)])
    with pytest.raises(SystemExit):
        imu.main()
    assert not (out / "imu.csv").exists()


def test_resampling_into_prior_hard_link_does_not_change_source(tmp_path, monkeypatch):
    data = "timestamp a\n0 1\n1000000 5\n"
    source = csv(tmp_path / "in/imu.csv", data)
    out = tmp_path / "out"
    out.mkdir()
    os.link(source, out / source.name)
    monkeypatch.setattr(sys, "argv", ["resample_imu.py", str(source), "-o", str(out)])
    imu.main()
    assert (out / source.name).read_text() == "timestamp a\n500000 3\n"
    assert source.read_text() == data


def test_link_falls_back_to_copy(tmp_path, monkeypatch):
    source = csv(tmp_path / "x", "abc")

    def unavailable(*args):
        raise OSError("different volumes")

    monkeypatch.setattr(os, "link", unavailable)
    dest = tmp_path / "child/copy"
    imu.link_or_copy(source, dest)
    assert source.read_bytes() == dest.read_bytes()
    assert not dest.samefile(source)


@pytest.mark.parametrize("data", ["10 0\n", "10 0 1 extra\n"])
def test_rows_match_header_width(tmp_path, data):
    path = csv(tmp_path / "imu.csv", "timestamp a b\n" + data)
    with pytest.raises(ValueError, match="imu.csv:2"):
        imu.resample_series([path], 100)


@pytest.mark.parametrize("bad_rate", [0, -2, float("nan"), 3_000_000_000])
def test_direct_resample_rejects_bad_rate(bad_rate):
    with pytest.raises(ValueError):
        imu.resample_series([], bad_rate)


def test_filename_collisions_use_the_output_filesystem_rules(tmp_path, monkeypatch):
    a = csv(tmp_path / "a/imu.csv", "timestamp value\n0 4\n")
    b = csv(tmp_path / "b/IMU.csv", "timestamp value\n10000000 2\n")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["resample_imu.py", str(a), str(b), "-o", str(out)])
    if a.with_name("IMU.csv").exists():
        with pytest.raises(SystemExit, match="collide"):
            imu.main()
        assert list(out.iterdir()) == []
    else:
        imu.main()
        assert (out / a.name).read_bytes() == a.read_bytes()
        assert (out / b.name).read_bytes() == b.read_bytes()
    assert a.read_text() == "timestamp value\n0 4\n"
    assert b.read_text() == "timestamp value\n10000000 2\n"


def test_passthrough_includes_five_percent_rate_margin(tmp_path, monkeypatch):
    # 21 intervals over 200 ms give an input rate of exactly 105 Hz.
    rows = "".join(f"{i * 200_000_000 // 21} {i:.3f}\n" for i in range(22))
    source = csv(tmp_path / "imu.csv", "timestamp a\n" + rows)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["resample_imu.py", str(source), "--rate", "100", "-o", str(out)])
    imu.main()
    assert (out / source.name).read_bytes() == source.read_bytes()


def test_empty_files_keep_their_header(tmp_path):
    p = csv(tmp_path / "unused.csv", "timestamp a b\n")
    assert imu.resample_series([p], 200) == {p: (["timestamp", "a", "b"], [])}
    assert imu.resample_series([], 200) == {}
