#!/usr/bin/env python3
"""Run the Windows LIO AVX2 A/B workflow and preserve its measurements."""

import argparse
import ctypes
import hashlib
from itertools import combinations
import json
import math
import os
from pathlib import Path
import re
import shutil
from statistics import mean
import subprocess
import sys
from time import perf_counter

from lio_ate import load

REPO = Path(__file__).resolve().parents[1]
GOLDEN = Path("tests/golden/calibration-room-trial-1-Windows.tum")
ARCHIVE_MD5 = "f965681f362701e48b4631e95e54bd10"
MAX_ATE_M = "0.001"
RUN_ORDER = ("1-A", "2-B", "3-B", "4-A")
TIMERS = ("regression_s", "step1_s", "odometry_s")


def write_json(path, data):
    report = json.dumps(data, indent=2)
    path.write_text(report + "\n", encoding="utf-8")
    print(report, flush=True)


def logged(args, log, *, cwd=REPO, env=None, check=True):
    print(subprocess.list2cmdline([str(arg) for arg in args]), flush=True)
    with log.open("wb") as stream:
        start = perf_counter()
        result = subprocess.run(args, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
        seconds = perf_counter() - start
    with log.open("rb") as stream:
        stream.seek(max(0, log.stat().st_size - 12288))
        print(stream.read().decode("utf-8", errors="replace"), flush=True)
    if check:
        result.check_returncode()
    return seconds, result.returncode


def runner(artifacts):
    import winreg

    from ctypes import wintypes

    # Win32 IsProcessorFeaturePresent(PF_AVX2_INSTRUCTIONS_AVAILABLE).
    processor_has_feature = ctypes.WinDLL("kernel32").IsProcessorFeaturePresent
    processor_has_feature.argtypes = [wintypes.DWORD]
    processor_has_feature.restype = wintypes.BOOL
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    avx2 = bool(processor_has_feature(40))
    write_json(artifacts / "runner.json", {
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=REPO).strip(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "avx2": avx2,
        "image": os.getenv("ImageOS"),
        "image_version": os.getenv("ImageVersion"),
    })
    subprocess.run(["git", "submodule", "status"], cwd=REPO, check=True)
    # Compare against the committed bytes even when Git converts checkout line endings.
    (artifacts / "golden-Windows.tum").write_bytes(
        subprocess.check_output(["git", "show", f"HEAD:{GOLDEN.as_posix()}"], cwd=REPO)
    )
    if not avx2:
        raise RuntimeError("The Windows runner did not report AVX2 support")


def verify_cl_flags(build_dir, variant, log):
    expected = ["/ARCH:AVX2"] if variant == "B" else []
    counts = {}
    mismatches = []
    with log.open("w", encoding="utf-8") as report:
        for tlog in sorted(build_dir.rglob("CL.command.1.tlog")):
            relative_path = tlog.relative_to(build_dir)
            # CMake identifies the compiler in its own Debug projects before initializing language flags.
            if relative_path.parts[0] == "CMakeFiles" and relative_path.parts[2] in ("CompilerIdC", "CompilerIdCXX"):
                continue
            relative = relative_path.as_posix()
            entries = [line for line in tlog.read_text(encoding="utf-16").splitlines() if line and not line.startswith("^")]
            counts[relative] = len(entries)
            report.write(f"[{relative}]\n")
            for command in entries:
                report.write(command + "\n")
                flags = re.findall(r"(?:^|\s)[/-]ARCH:[A-Z0-9]+(?=\s|$)", command.upper())
                flags = ["/" + flag.strip()[1:] for flag in flags]
                if flags != expected:
                    mismatches.append(relative)
            if entries and "/lidar_odometry_step_1.dir/" in f"/{relative.lower()}":
                print(f"{relative} example compiler command:\n{entries[0]}")
    verified = sum(counts.values())
    if not verified or not any(count and "lidar_odometry_step_1.dir/" in name.lower() for name, count in counts.items()):
        raise RuntimeError(f"Missing Step 1 CL command tracking logs in {build_dir}")
    if mismatches:
        raise RuntimeError(f"Expected architecture flags {expected} in every CL command. Mismatches: {sorted(set(mismatches))}")
    print(f"Verified architecture flags {expected} in {verified} CL command log entries across {len(counts)} tracking logs")
    return counts


def build(root, artifacts, variant):
    build_dir = root / f"build-{variant}"
    env = os.environ.copy()
    for key in ("CL", "_CL_"):
        if env.get(key):
            raise RuntimeError(f"Unexpected runner compiler override {key}")
    if variant == "B":
        for key in ("CFLAGS", "CXXFLAGS"):
            env[key] = (env.get(key, "") + " /arch:AVX2").strip()
    configure_s, _ = logged([
        "cmake", "-S", REPO, "-B", build_dir, "-A", "x64", "-DCMAKE_BUILD_TYPE=Release",
        "-DBUILD_WITH_UTILITY_APPLICATION=ON", "-DBUILD_TESTING=ON", "-DHD_CPU_OPTIMIZATION=GENERIC",
    ], artifacts / f"configure-{variant}.log", env=env)
    compilers = {}
    for language in ("C", "CXX"):
        config, = build_dir.glob(f"CMakeFiles/*/CMake{language}Compiler.cmake")
        lines = config.read_text(encoding="utf-8").splitlines()
        compilers[language] = [line for line in lines if line.startswith((
            f"set(CMAKE_{language}_COMPILER ", f"set(CMAKE_{language}_COMPILER_ID ",
            f"set(CMAKE_{language}_COMPILER_VERSION ",
        ))]
        if f'set(CMAKE_{language}_COMPILER_ID "MSVC")' not in compilers[language]:
            raise RuntimeError(f"Expected MSVC for {language}: {compilers[language]}")
    if variant == "B":
        baseline = json.loads((artifacts / "build-A.json").read_text(encoding="utf-8"))
        if compilers != baseline["compilers"]:
            raise RuntimeError("The two builds selected different compilers")
    build_s, _ = logged([
        "cmake", "--build", build_dir, "--config", "Release", "--parallel", "2",
        "--target", "lidar_odometry_step_1",
    ], artifacts / f"build-{variant}.log")
    commands = verify_cl_flags(build_dir, variant, artifacts / f"cl-commands-{variant}.log")
    write_json(artifacts / f"build-{variant}.json", {
        "configure_s": configure_s, "build_s": build_s, "compilers": compilers, "command_logs": len(commands),
        "compiler_commands": sum(commands.values()),
    })


def trajectory_stats(reference, candidate):
    reference_times, reference_xyz = load(reference)
    candidate_times, candidate_xyz = load(candidate)
    before, after = reference.read_bytes(), candidate.read_bytes()
    stats = {
        "positions": len(candidate_xyz),
        "byte_identical": before == after,
        "sha256": hashlib.sha256(after).hexdigest(),
    }
    # Match the stock ATE script's pairing and timestamp rules for the high-precision report.
    if len(reference_times) == len(candidate_times) and candidate_times and all(
        abs(float(a) - float(b)) <= 1e-5 for a, b in zip(reference_times, candidate_times)
    ):
        errors = [math.dist(a, b) for a, b in zip(reference_xyz, candidate_xyz)]
        stats.update(
            ate_rmse_mm=math.sqrt(mean(e * e for e in errors)) * 1000,
            max_error_mm=max(errors) * 1000,
            changed_tum_rows=sum(a != b for a, b in zip(before.splitlines(), after.splitlines())),
        )
    return stats


def regression(root, artifacts, run_id):
    run_dir = root / run_id
    run_dir.mkdir()
    evidence = artifacts / run_id
    evidence.mkdir()
    variant = run_id[-1]
    binary = root / f"build-{variant}" / "bin" / "Release" / "lidar_odometry_step_1.exe"
    archive = root.parent / "lio-dataset" / "calibration-room.7z"
    golden = artifacts / "golden-Windows.tum"
    print(f"{run_id}: {shutil.disk_usage(root).free / (1 << 30):.1f} GiB free before extraction", flush=True)
    start = perf_counter()
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "md5").hexdigest()
    print(f"Dataset MD5 {digest}", flush=True)
    if digest != ARCHIVE_MD5:
        raise RuntimeError("Unexpected LIO regression archive checksum")
    logged(["cmake", "-E", "tar", "xf", archive], evidence / "extract.log", cwd=run_dir)
    recording = run_dir / "calibration-room"
    for folder in (recording / "trial-2", recording / "TLS-ground-truth"):
        if folder.exists():
            shutil.rmtree(folder)
    raw = recording / "trial-1" / "hdmapping-raw"
    step1_s, _ = logged([binary, raw], evidence / "step1.log")
    result = raw / "lio_result_0"
    report, = result.glob("HDMapping_results_*.json")
    params, = result.glob("HDMapping_params_*.toml")
    for path in (report, params, result / "session_ini_poses.mri"):
        shutil.copyfile(path, evidence / path.name)
    trajectory = evidence / "calibration-room-trial-1.tum"
    logged([sys.executable, REPO / "scripts/lio_to_tum.py", result, trajectory], evidence / "lio_to_tum.log")
    _, ate_rc = logged([
        sys.executable, REPO / "scripts/lio_ate.py", golden, trajectory, "--max-ate-m", MAX_ATE_M,
    ], evidence / "lio_ate.log", check=False)
    regression_s = perf_counter() - start
    processing = json.loads(report.read_text(encoding="utf-8"))["processing_info"]
    write_json(evidence / "metrics.json", {
        "run": run_id, "regression_s": regression_s, "step1_s": step1_s,
        "odometry_s": processing["elapsed_time_seconds"], "odometry_scope": processing["elapsed_time_scope"],
        "ate_exit_code": ate_rc, **trajectory_stats(golden, trajectory),
    })
    shutil.rmtree(run_dir)  # Keep evidence while freeing space for the next fresh extraction.


def summarize(artifacts):
    runs = [json.loads((artifacts / run_id / "metrics.json").read_text(encoding="utf-8")) for run_id in RUN_ORDER]
    averages = {
        variant: {timer: mean(run[timer] for run in runs if run["run"].endswith(variant)) for timer in TIMERS}
        for variant in ("A", "B")
    }
    reduction = {timer: 100 * (1 - averages["B"][timer] / averages["A"][timer]) for timer in TIMERS}
    trajectories = {run_id: artifacts / run_id / "calibration-room-trial-1.tum" for run_id in RUN_ORDER}
    comparisons = {
        f"{a} vs {b}": trajectory_stats(trajectories[a], trajectories[b]) for a, b in combinations(RUN_ORDER, 2)
    }
    write_json(artifacts / "summary.json", {
        "runs": runs, "average_seconds": averages, "percent_less_time_B_vs_A": reduction,
        "pairwise": comparisons,
    })
    return int(any(run["ate_exit_code"] != 0 for run in runs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("runner")
    commands.add_parser("build").add_argument("variant", choices=("A", "B"))
    commands.add_parser("run").add_argument("run_id", choices=RUN_ORDER)
    commands.add_parser("summarize")
    args = parser.parse_args()
    root = Path(os.environ["RUNNER_TEMP"]) / "lio-avx2"
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    if args.command == "runner":
        return runner(artifacts)
    if args.command == "build":
        return build(root, artifacts, args.variant)
    if args.command == "run":
        return regression(root, artifacts, args.run_id)
    return summarize(artifacts)


if __name__ == "__main__":
    sys.exit(main())
