import csv
import io
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from mcap.reader import make_reader
from rosbags.highlevel import AnyReader
from rosbags.rosbag1 import Writer
from rosbags.typesys import Stores, get_typestore
from rosbags.typesys.stores import ros1_noetic as msgs

from scripts import bag_loading_campaign as bag


def recording(url="https://example.org/tiny.bag", archive=""):
    return bag.Recording("tiny", url, 1, "test", "", archive=archive)


def write_recording(path):
    store = get_typestore(Stores.ROS1_NOETIC)
    header = msgs.std_msgs__msg__Header(0, msgs.builtin_interfaces__msg__Time(1, 0), "sensor")
    point = msgs.sensor_msgs__msg__PointCloud2(
        header,
        1,
        1,
        [msgs.sensor_msgs__msg__PointField("x", 0, 7, 1)],
        False,
        4,
        4,
        np.array([0, 0, 128, 63], dtype=np.uint8),
        True,
    )
    xyz = msgs.geometry_msgs__msg__Vector3(1.0, 2.0, 3.0)
    cov = np.zeros(9)
    imu = msgs.sensor_msgs__msg__Imu(
        header, msgs.geometry_msgs__msg__Quaternion(0.0, 0.0, 0.0, 1.0), cov, xyz, cov, xyz, cov
    )
    with Writer(path) as writer:
        for topic, message, times in [
            ("/points", point, (101, 201, 301)),
            ("/sparse_points", point, (101,)),
            ("/imu", imu, (100, 200, 300)),
            ("/other_imu", imu, (102,)),
        ]:
            connection = writer.add_connection(topic, message.__msgtype__, typestore=store)
            for stamp in times:
                writer.write(connection, stamp, store.serialize_ros1(message, message.__msgtype__))


def contents(path):
    with AnyReader([path]) as reader:
        rows = []
        for connection, stamp, raw in reader.messages():
            message = reader.deserialize(raw, connection.msgtype)
            value = (
                bytes(cast(msgs.sensor_msgs__msg__PointCloud2, message).data)
                if connection.topic == "/points"
                else cast(msgs.sensor_msgs__msg__Imu, message).linear_acceleration.z
            )
            rows.append((connection.topic, stamp, value))
    return rows


def test_prepares_all_compressions_and_split_variants(tmp_path):
    rec = recording()
    path = bag.source_file(rec, tmp_path)
    path.parent.mkdir(parents=True)
    write_recording(path)
    assert bag.find_topics(path, "") == bag.Topics("/imu", {"pc2": "/points"}, 100, 302)
    assert bag.find_topics(path, "/other_imu").imu == "/other_imu"
    with pytest.raises(RuntimeError, match="no sensor_msgs/Imu"):
        bag.find_topics(path, "/missing")
    bag.prepare_recording(rec, tmp_path)
    base = tmp_path / "variants" / "tiny" / "pc2"
    assert (base / ".complete").is_file()
    assert {p.name for p in base.iterdir() if p.is_dir()} == {
        "mcap_none",
        "mcap_lz4",
        "mcap_zstd",
        "ros1_none",
        "ros1_bz2",
        "ros1_lz4",
        "split3_mcap_zstd",
        "split3_ros1_bz2",
    }
    expected = [
        (topic, stamp + offset, value)
        for stamp in (100, 200, 300)
        for topic, offset, value in [("/imu", 0, 3.0), ("/points", 1, bytes([0, 0, 128, 63]))]
    ]
    for folder in (p for p in base.iterdir() if p.is_dir()):
        sources = sorted(bag.recordings_in(folder))
        assert sorted(row for src in sources for row in contents(src)) == sorted(expected)
        selected, count, size = bag.variant_input(folder)
        assert count == (3 if folder.name.startswith("split") else 1)
        assert selected == (folder if count == 3 else sources[0])
        assert size == sum(src.stat().st_size for src in sources) / 1e6
        if count == 3:
            assert any(src.parent.name == "part_2" for src in sources)
        for source in sources:
            compression = folder.name.rsplit("_", 1)[1]
            if source.suffix == ".mcap":
                with source.open("rb") as stream:
                    summary = make_reader(stream).get_summary()
                    assert summary and {chunk.compression for chunk in summary.chunk_indexes} == {
                        "" if compression == "none" else compression
                    }
            else:
                assert f"compression={compression}".encode() in source.read_bytes()
    plain = base / "mcap_none" / "tiny.mcap"
    before = plain.stat().st_mtime_ns
    bag.prepare_recording(rec, tmp_path)
    assert plain.stat().st_mtime_ns == before
    # The payload is complete but the original index/footer is truncated.
    broken = tmp_path / "truncated.mcap"
    broken.write_bytes(plain.read_bytes()[:-16])
    recovered = tmp_path / "fixed.mcap"
    assert bag.recover_mcap(broken, recovered) == len(expected)
    assert sorted(contents(recovered)) == sorted(expected)


@pytest.mark.parametrize("kind", ["zip", "tar.gz"])
def test_extracts_smallest_original_recording_once(tmp_path, kind):
    rec = recording("https://example.org/files/data/content", kind)
    out = tmp_path / "downloads" / "tiny"
    out.mkdir(parents=True)
    archive = out / f"tiny.{kind}"
    entries = {"nested/a.bag": b"longer", "b.mcap": b"tiny", "b_recovered.mcap": b"x", "notes": b""}
    if kind == "zip":
        with zipfile.ZipFile(archive, "w") as zipped:
            for name, payload in entries.items():
                zipped.writestr(name, payload)
    else:
        with tarfile.open(archive, "w:gz") as tar:
            for name, payload in entries.items():
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
    with pytest.raises(RuntimeError, match="run the download step"):
        bag.source_file(rec, tmp_path)
    assert bag.download_name(rec) == "data"
    assert bag.download_name(recording()) == "tiny.bag"
    bag.download_recording(rec, tmp_path)
    archive.unlink()
    bag.download_recording(rec, tmp_path)
    assert bag.source_file(rec, tmp_path).read_bytes() == b"tiny"


@pytest.mark.parametrize("partial_response", [True, False])
def test_resumes_partial_download_or_restarts_if_range_ignored(tmp_path, monkeypatch, partial_response):
    path = tmp_path / "data.bag"
    path.with_suffix(".bag.part").write_bytes(b"abc")

    class Response(io.BytesIO):
        status = 206 if partial_response else 200

        @property
        def headers(self):
            return {"Content-Length": str(len(self.getvalue()))}

    def open_url(request):
        assert request.get_header("Range") == "bytes=3-"
        return Response(b"def" if partial_response else b"abcdef")

    monkeypatch.setattr(bag.urllib.request, "urlopen", open_url)
    bag.download("https://example.org/bag", path)
    bag.download("https://example.org/bag", path)
    assert path.read_bytes() == b"abcdef"
    assert not path.with_suffix(".bag.part").exists()


def cli(tmp_path, *args):
    return subprocess.run(
        [sys.executable, bag.__file__, "--data", str(tmp_path), *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_lists_and_filters_recordings_through_cli(tmp_path):
    result = cli(tmp_path, "--list")
    assert result.returncode == 0
    assert all(r.name in result.stdout and r.url in result.stdout for r in bag.RECORDINGS)
    assert not list(tmp_path.iterdir())
    assert cli(tmp_path, "wrong").returncode == 2


@pytest.mark.parametrize("full", [False, True])
def test_run_cli_counts_outputs_and_checks_variants(tmp_path, full):
    base = tmp_path / "variants" / "koide_mid360" / "pc2"
    for variant, count in (("ros1_none", 17), ("ros1_bz2", 18), ("ignored", 19)):
        folder = base / variant
        folder.mkdir(parents=True)
        (folder / "test.bag").write_text(
            "from pathlib import Path\nPath('cache').mkdir()\n"
            f"print('IMU samples: 42')\nprint('Loading point clouds')\nprint('TOTAL: {count}')\nprint('loading finished')\n"
        )
    result = cli(
        tmp_path,
        "run",
        "--step1",
        sys.executable,
        "--only",
        "koide_mid360",
        "--default-params",
        "--variants",
        "ros1_bz2",
        "ros1_none",
        *(["--full"] if full else []),
    )
    assert result.returncode == 1
    assert "points differ" in (tmp_path / "results.md").read_text()
    with (tmp_path / "results.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(r["variant"], r["points"], r["imu_samples"]) for r in rows] == [
        ("ros1_bz2", "18", "42"),
        ("ros1_none", "17", "42"),
    ]
    assert all(float(r["total_s"]) >= float(r["imu_s"]) >= 0 for r in rows)
    assert all((base / r["variant"] / "cache").is_dir() == full for r in rows)
    assert sorted(p.name for p in (tmp_path / "logs").glob("*.log")) == [
        "koide_mid360__pc2__ros1_bz2.log",
        "koide_mid360__pc2__ros1_none.log",
    ]


@pytest.mark.parametrize(
    ("program", "expected", "status"),
    [
        ("raise SystemExit(4)", 1, "exit 4"),
        ("import time\ntime.sleep(2)", 1, "timeout"),
        ("print('loading finished')", 0, "exit 0"),
    ],
)
def test_full_cli_propagates_child_result(tmp_path, program, expected, status):
    folder = tmp_path / "variants" / "koide_mid360" / "pc2" / "ros1_none"
    folder.mkdir(parents=True)
    (folder / "test.bag").write_text(program)
    result = cli(
        tmp_path,
        "run",
        "--step1",
        sys.executable,
        "--only",
        "koide_mid360",
        "--default-params",
        "--full",
        "--timeout",
        "0.5" if status == "timeout" else "10",
    )
    assert result.returncode == expected
    assert status in result.stdout


def test_empty_campaign_is_reported_as_failure(tmp_path):
    result = cli(tmp_path, "run", "--only", "koide_mid360", "--step1", sys.executable, "--default-params")
    assert result.returncode != 0
    assert "no" in (result.stdout + result.stderr).lower()


def test_campaign_params_preserve_other_defaults(tmp_path, monkeypatch):
    def dump(command, **kwargs):
        assert list(map(str, command[:2])) == [sys.executable, "--dump-default-params"]
        Path(command[2]).write_text("skip_first_file = true\nthreads = 4\n")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(bag.subprocess, "run", dump)
    assert bag.campaign_params(Path(sys.executable), tmp_path).read_text() == "skip_first_file = false\nthreads = 4\n"


def test_short_download_keeps_partial_for_retry(tmp_path, monkeypatch):
    partial = io.BytesIO(b"abc")
    monkeypatch.setattr(partial, "headers", {"Content-Length": "6"}, raising=False)
    monkeypatch.setattr(bag.urllib.request, "urlopen", lambda request: partial)
    path = tmp_path / "recording.bag"
    with pytest.raises(OSError):
        bag.download("https://example.org/bag", path)
    assert not path.exists()
    assert (tmp_path / "recording.bag.part").read_bytes() == b"abc"


def test_variant_input_counts_files_only(tmp_path):
    (tmp_path / "subdir.bag").mkdir()
    file = tmp_path / "subdir.bag" / "data.mcap"
    file.write_bytes(b"0123456789")
    assert bag.variant_input(tmp_path) == (file, 1, 0.00001)


def test_loading_only_cleanup_preserves_unrelated_outputs(tmp_path):
    folder = tmp_path / "variants" / "koide_mid360" / "pc2" / "ros1_none"
    folder.mkdir(parents=True)
    (folder / "test.bag").write_text(
        "from pathlib import Path\n"
        "for name in ['cache', 'preview', 'lio_result_2', 'other survey']:\n"
        "    Path(name).mkdir(exist_ok=True)\n"
        "Path('field-notes.txt').touch()\n"
        "print('loading finished')\n"
    )
    (folder / "cache").mkdir()
    result = cli(tmp_path, "run", "--step1", sys.executable, "--only", "koide_mid360", "--default-params")
    assert result.returncode == 0
    assert {p.name for p in folder.iterdir()} == {"cache", "field-notes.txt", "other survey", "test.bag"}


@pytest.mark.parametrize(
    ("only", "large", "expected"),
    [
        (["koide_mid360"], False, ["koide_mid360"]),
        (None, False, [r.name for r in bag.RECORDINGS if not r.large]),
        (["koide_mid360", "hilti2022_exp14"], True, ["koide_mid360", "hilti2022_exp14"]),
    ],
)
def test_download_selection_uses_catalogue_and_large_flag(tmp_path, monkeypatch, only, large, expected):
    calls = []
    monkeypatch.setattr(bag, "download_recording", lambda rec, data: calls.append((rec.name, data)))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "campaign",
            "download",
            "--data",
            str(tmp_path),
            *(["--only", *only] if only else []),
            *(["--large"] if large else []),
        ],
    )
    assert bag.main() == 0
    assert calls == [(name, tmp_path) for name in expected]


def test_consistency_compares_loaded_samples_within_each_topic_and_recording():
    def result(recording, lidar, variant, samples, status="loaded"):
        return bag.Result(recording, lidar, variant, 1, 0.0, points=20, imu_samples=samples, status=status)

    runs = [
        result("A", "pc2", "ros1", 37),
        result("A", "pc2", "mcap", 38, "exit 0 after 1 s"),
        result("A", "other", "ros1", 1),
        result("B", "pc2", "ros1", 2),
        result("A", "pc2", "partial", 0, "exit 1 after 2 s"),
    ]
    assert bag.check_consistency(runs) == ["A/pc2: imu_samples differ: ros1=37, mcap=38"]


def test_rewrite_and_recovery_preserve_mcap_metadata(tmp_path):
    from mcap.writer import Writer as McapWriter

    source = tmp_path / "source.mcap"
    payload = bytes.fromhex("000100002a000000")
    with source.open("wb") as stream:
        writer = McapWriter(stream)
        writer.start(profile="ros2")
        schema = writer.register_schema("std_msgs/msg/UInt32", "ros2msg", b"uint32 data")
        channel = writer.register_channel("/counter", "cdr", schema, {"unit": "samples"})
        writer.add_message(channel, 120, payload, publish_time=102, sequence=7)
        writer.finish()
    rewritten, recovered = tmp_path / "rewritten.mcap", tmp_path / "recovered.mcap"
    bag.rewrite_mcap(source, rewritten, "zstd", start_ns=120, end_ns=121)
    source.write_bytes(source.read_bytes()[:-16])
    assert bag.recover_mcap(source, recovered) == 1
    for target in (rewritten, recovered):
        with target.open("rb") as stream:
            [(schema, channel, message)] = make_reader(stream).iter_messages()
            assert schema and (schema.name, schema.encoding, schema.data) == (
                "std_msgs/msg/UInt32",
                "ros2msg",
                b"uint32 data",
            )
            assert (channel.topic, channel.message_encoding, channel.metadata) == (
                "/counter",
                "cdr",
                {"unit": "samples"},
            )
            assert (message.log_time, message.publish_time, message.sequence, message.data) == (120, 102, 7, payload)


def test_load_only_cli_stops_child_at_loading_marker(tmp_path):
    folder = tmp_path / "variants" / "koide_mid360" / "pc2" / "ros1_none"
    folder.mkdir(parents=True)
    (folder / "test.bag").write_text("import time\nprint('loading finished', flush=True)\ntime.sleep(10)\n")
    result = cli(
        tmp_path, "run", "--step1", sys.executable, "--only", "koide_mid360", "--default-params", "--timeout", "4"
    )
    assert result.returncode == 0
    assert "loaded" in result.stdout
