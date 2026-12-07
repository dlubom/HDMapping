import math
import sys

import pytest

from scripts import lio_to_tum

IDENTITY = "1 0 0 0 0 1 0 0 0 0 1 0"
HEADER = "timestamp_nanoseconds pose00 pose01 pose02 pose03 pose10 pose11 pose12 pose13 pose20 pose21 pose22 pose23\n"


def make_chunk(folder, local):
    (folder / "session_ini_poses.mri").write_text(f"1\ncloud7.laz\n{IDENTITY} 0 0 0 1\n")
    (folder / "trajectory_lio_7.csv").write_text(HEADER + local)


def test_cli_composes_chunk_and_local_then_sorts(tmp_path, monkeypatch):
    (tmp_path / "session_ini_poses.mri").write_text(
        f"2\ncloud8.laz\n{IDENTITY} 0 0 0 1\ncloud7.laz\n0 -1 0 5 1 0 0 -2 0 0 1 3 0 0 0 1"
    )
    (tmp_path / "session_poses.mrp").write_text("0")
    (tmp_path / "trajectory_lio_8.csv").write_text(HEADER + f"-1 {IDENTITY}\n")
    (tmp_path / "trajectory_lio_7.csv").write_text(
        HEADER + "\n1779265610934912513 1 0 0 1 0 1 0 4 0 0 1 -2 999 0 0 0\n"
    )
    output = tmp_path / "poses.tum"
    monkeypatch.setattr(sys, "argv", ["lio_to_tum.py", str(tmp_path), str(output)])
    assert lio_to_tum.main() == 0
    assert output.read_bytes() == (
        b"-0.000000001 0.000000 0.000000 0.000000 0.000000000 0.000000000 0.000000000 1.000000000\n"
        b"1779265610.934912513 1.000000 -1.000000 1.000000 0.000000000 0.000000000 0.707106781 0.707106781\n"
    )


@pytest.mark.parametrize("axis", [(4, -2, 1), (-1, 4, 2), (1, 2, -4), (1, 0, 0)])
@pytest.mark.parametrize("angle", [0.7, math.pi - 0.4, math.pi])
def test_quaternion_recovers_axis_and_angle(axis, angle):
    x, y, z = [v / math.hypot(*axis) * math.sin(angle / 2) for v in axis]
    w = math.cos(angle / 2)
    rotation = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    actual = lio_to_tum.quaternion(rotation)
    assert actual == pytest.approx((x, y, z, w)) or actual == pytest.approx((-x, -y, -z, -w))


@pytest.mark.parametrize(
    "contents",
    [
        "",
        "-1",
        "1\ncloud.laz\n" + IDENTITY + " 0 0 0 1",
        "1\ncloud42.laz\n1 0 0",
        "0\ncloud1.laz",
        f"2\ncloud1.laz\n{IDENTITY} 0 0 0 1\ncloud1.laz\n{IDENTITY} 0 0 0 1",
        f"1\ncloud1.laz\n{IDENTITY} 0 0 0 nan",
    ],
)
def test_read_poses_rejects_malformed_chunk_records(tmp_path, contents):
    path = tmp_path / "session_ini_poses.mri"
    path.write_text(contents)
    with pytest.raises(ValueError):
        lio_to_tum.read_poses(path)


@pytest.mark.parametrize("bad_row", ["12 1 2", "5 nan 0 0 0 0 1 0 0 0 0 1 0", f"no-time {IDENTITY}"])
def test_failed_conversion_preserves_existing_output(tmp_path, monkeypatch, bad_row):
    make_chunk(tmp_path, f"10 {IDENTITY}\n{bad_row}\n")
    output = tmp_path / "poses.tum"
    output.write_text("previous run")
    monkeypatch.setattr(sys, "argv", ["lio_to_tum.py", str(tmp_path), str(output)])
    assert lio_to_tum.main() != 0
    assert output.read_text() == "previous run"


def test_header_only_does_not_create_output(tmp_path, monkeypatch):
    make_chunk(tmp_path, "")
    output = tmp_path / "poses.tum"
    monkeypatch.setattr(sys, "argv", ["lio_to_tum.py", str(tmp_path), str(output)])
    assert lio_to_tum.main() == 1
    assert not output.exists()


def test_conversion_requires_timestamp_then_pose_columns(tmp_path):
    make_chunk(tmp_path, "")
    path = tmp_path / "trajectory_lio_7.csv"
    path.write_text(HEADER.replace("pose00", "pose11") + f"2 {IDENTITY}\n")
    with pytest.raises(ValueError, match="header"):
        lio_to_tum.convert(tmp_path)


def test_overflow_in_pose_composition_is_rejected(tmp_path):
    make_chunk(tmp_path, "10 1 0 0 1.7e308 0 1 0 0 0 0 1 0\n")
    (tmp_path / "session_ini_poses.mri").write_text("1\nscan_7.laz\n1 0 0 1.7e308 0 1 0 0 0 0 1 0 0 0 0 1")
    with pytest.raises(ValueError):
        lio_to_tum.convert(tmp_path)


def test_headerless_2024_trajectory_keeps_first_pose(tmp_path):
    make_chunk(tmp_path, "")
    (tmp_path / "trajectory_lio_7.csv").write_text(f"1 {IDENTITY}\n2 {IDENTITY}\n")
    assert [t for t, _ in lio_to_tum.convert(tmp_path)] == [1, 2]


def test_empty_legacy_chunk_does_not_hide_later_poses(tmp_path):
    (tmp_path / "session_ini_poses.mri").write_text(
        f"2\nscan_0.laz\n{IDENTITY} 0 0 0 1\nscan_1.laz\n{IDENTITY} 0 0 0 1"
    )
    (tmp_path / "trajectory_lio_0.csv").write_text("")
    (tmp_path / "trajectory_lio_1.csv").write_text(HEADER + f"25 {IDENTITY}\n")
    assert [t for t, _ in lio_to_tum.convert(tmp_path)] == [25]
