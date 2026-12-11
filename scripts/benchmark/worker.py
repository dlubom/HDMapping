"""One independent A/A or paired comparison in a disposable Actions checkout."""

import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import cpuinfo
from analysis_report import evaluate
from builds import OS, ROOT, package, prepare, retry_readonly, supported
from fixtures import HERE, SPEC, unpack
from measurements import sha, write
from pipeline import command, executable, run_chain, validate_extra


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def hardware():
    cpu = cpuinfo.get_cpu_info()
    model = cpu.get("brand_raw", "unknown")
    if sys.platform == "darwin":
        model = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    return dict(
        cpu=model,
        arch=platform.machine(),
        threads=os.cpu_count(),
        os=platform.platform(),
        image=os.getenv("ImageVersion"),
        features=cpu.get("flags", []),
        cmake=subprocess.check_output(["cmake", "--version"], text=True).splitlines()[0],
    )


def one(spec, variant, path, inputs, seed, golden, record, first):
    p = spec["platform"]
    build = ROOT / "build"
    if (ROOT / "profiles").exists():
        raise ValueError("Unexpected profiles directory")
    if build.exists():
        raise ValueError("Refusing to overwrite an existing build")
    try:
        if variant == "pgo":
            from training import train

            record.update(train(p, inputs, path))
        record.update(prepare(p, variant, path))
        try:
            record["tests_s"] = command(
                ["ctest", "--test-dir", build, "-C", "Release", "--output-on-failure", "--no-tests=error"],
                path / "ctest.log",
            )
        except RuntimeError:
            record["tests_failed"] = True
        with tempfile.TemporaryDirectory(dir=inputs.parent) as wd:
            work = Path(wd)
            binary, pack = package(p, variant, path, work)
            record.update(pack)
            record["binary_sha"] = [sha(executable(binary, i)) for i in [1, 2, 3]]
            write(path / "run.json", record)
            if p != "linux":
                shutil.rmtree(build, onexc=retry_readonly)
            if spec["stage"] == "validate":
                validate_extra(binary, inputs, path, work, record, spec["dataset"])
            else:
                run_chain(binary, inputs, seed, path, work, record, golden, make_seed=first)
        record["ok"] = True
    finally:
        if build.exists():
            shutil.rmtree(build, onexc=retry_readonly)
        if variant == "pgo" and (ROOT / "profiles").exists():
            shutil.rmtree(ROOT / "profiles")


def execute(spec, out, scratch, seed):
    start = time.monotonic()
    p = spec["platform"]
    info = hardware()
    out.mkdir(exist_ok=False, parents=True)
    inputs = scratch / "inputs"
    sha1 = git("rev-parse", "HEAD").decode().strip()
    if sha1 != os.environ["BENCH_SHA"]:
        raise ValueError("Unexpected checkout")
    git("merge-base", "--is-ancestor", SPEC["product_base"], sha1)
    record = dict(
        spec,
        cpu=info["cpu"],
        sha=sha1,
        quality="error",
        runs=[],
        durations=[],
        gain={},
        source=os.environ["GITHUB_RUN_ID"],
        attempt=os.environ["GITHUB_RUN_ATTEMPT"],
    )
    info["setup_s"] = time.time() - float(os.environ["JOB_STARTED"])
    write(out / "machine.json", info)
    (out / "submodules.txt").write_bytes(git("submodule", "status"))
    golden = out / "golden.tum"
    golden.write_bytes(git("show", f"HEAD:tests/golden/calibration-room-trial-1-{OS[p]}.tum"))
    write(out / "inputs.json", {x.name: sha(x) for x in [golden, HERE / "protocol.json", HERE / "calibration.mjp"]})
    try:
        if not all(supported(p, v, info["features"], info["cpu"]) for v in (spec["variant"], spec["ref"])):
            record["quality"] = "unsupported"
            return record
        if spec["stage"] != "validate":
            record["cached_archive"] = (Path(os.environ["RUNNER_TEMP"]) / "lio-dataset/calibration-room.7z").is_file()
            unpack(inputs, "calibration-room")
            (inputs / "calibration-room.7z").unlink()
            # TLS-derived tracks are retained. The source point cloud is not an application input.
            shutil.rmtree(inputs / "calibration-room/TLS-ground-truth")
        record["data_s"] = time.monotonic() - start
        pilot = spec["stage"] == "pilot"
        if not pilot and spec["stage"] != "validate" and sha(seed / "checksums.json") != spec["fixture"]:
            raise ValueError("Unexpected seed manifest")
        paths = []
        runs = []
        mapping = {}
        for idx, letter in enumerate(spec["order"]):
            variant = spec["ref"] if letter == "A" else spec["variant"]
            path = out / f"r{idx + 1}"
            paths.append(path)
            mapping[path.name] = variant
            path.mkdir()
            r = dict(stages={}, free_bytes=shutil.disk_usage(scratch).free)
            runs.append(r)
            tick = time.monotonic()
            try:
                one(spec, variant, path, inputs, seed, golden, r, pilot and idx == 0)
            except Exception:
                r["failure"] = traceback.format_exc()
                print(r["failure"], flush=True)
            finally:
                r["elapsed_s"] = time.monotonic() - tick
                record["durations"].append(r["elapsed_s"])
                write(path / "run.json", r)
            if not r.get("ok"):
                break
        if spec["stage"] != "validate" and (seed / "checksums.json").is_file():
            record["fixture"] = sha(seed / "checksums.json")
        if spec["order"] == "BA":
            paths.reverse()
            runs.reverse()
        blind = evaluate(paths, runs, dict(spec.get("limits", {})), pilot)
        write(out / "blind.json", blind)
        record["blind_sha"] = sha(out / "blind.json")
        write(out / "key.json", dict(sha256=record["blind_sha"], profiles=mapping))
        record.update(blind)
        for row in record["runs"]:
            row["profile"] = mapping[row["id"]]
        if not pilot and not spec["baseline_ok"] and record["quality"] == "identical":
            record["quality"] = "baseline-blocked"
        if len(runs) == 4 and record["gain"]:
            a, b = runs[0]["pipeline_s"], runs[-1]["pipeline_s"]
            record["noise"] = abs(a - b) / max(a, b) >= abs(record["gain"]["pipeline_s"])
        return record
    except Exception:
        record["error"] = traceback.format_exc()
        print(record["error"], flush=True)
        return record
    finally:
        record["charged"] = max(1, math.ceil((time.time() - float(os.environ["JOB_STARTED"])) / 60)) + 3
        write(out / "digests.json", {f.relative_to(out).as_posix(): sha(f) for f in out.rglob("*") if f.is_file()})
        write(ROOT / "summary/result.json", record)
        write(out / "result.json", record)
        print(f"{spec['id']}: {record['quality']}", flush=True)


if __name__ == "__main__":
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("GITHUB_REPOSITORY") != "dlubom/HDMapping":
        sys.exit("Run only in a clean fork Actions job")
    spec = json.loads(os.environ["ITEM"])
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
        result = execute(spec, ROOT / "evidence", Path(scratch), ROOT / "seed")
    sys.exit(1 if result["quality"] == "error" else 0)
