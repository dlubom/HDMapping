#!/usr/bin/env python3
"""Benchmark Windows Step 1 with MSVC GENERIC and AVX2 with Eigen SSE."""

import argparse
from contextlib import contextmanager, nullcontext
import ctypes
from decimal import Decimal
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
ARCH_FLAGS = {"A": "", "G": "/arch:AVX2"}
RUN_ORDER = ("1-A", "2-G", "3-G", "4-A")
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


@contextmanager
def eigen_sse(artifacts):
    # Limit only Eigen's packet selection and alignment. Leave MSVC AVX2 enabled.
    header = REPO / "3rdparty/eigen/Eigen/src/Core/util/ConfigureVectorization.h"
    original = header.read_bytes()
    source = original.decode("utf-8")
    for marker in ("#elif defined(__AVX__)", "#ifdef __SSE3__", "#if defined(__AVX512F__)"):
        if source.count(marker) != 1:
            raise RuntimeError(f"Unexpected Eigen configuration near {marker}")
    source = source.replace("#elif defined(__AVX__)", "#elif defined(__AVX__) && !defined(_MSC_VER)")
    source = source.replace("#ifdef __SSE3__", "#if !defined(_MSC_VER)\n#ifdef __SSE3__")
    source = source.replace("#if defined(__AVX512F__)", "#endif // benchmark: SSE2 on MSVC\n#if defined(__AVX512F__)")
    try:
        header.write_bytes(source.encode("utf-8"))
        shutil.copyfile(header, artifacts / header.name)
        yield
    finally:
        header.write_bytes(original)


def probe_eigen(root, artifacts):
    # Compile a separate probe against the pinned Eigen headers, outside the build timers.
    probe = root / "probe"
    probe.mkdir()
    (probe / "probe.cpp").write_text(r"""
#include <Eigen/Core>
#include <cstdio>
#include <intrin.h>

#if !defined(_MSC_VER) || !defined(_M_X64)
#error Expected MSVC x64
#endif

int main()
{
    int registers[4];
    __cpuid(registers, 1);
    // CPUID.01H:ECX.FMA[bit 12]. Windows AVX support is checked before running the probe.
    const bool cpu_fma = (registers[2] & (1 << 12)) != 0;
#ifdef EIGEN_VECTORIZE_FMA
    const bool eigen_fma = true;
#else
    const bool eigen_fma = false;
#endif
#if defined(EIGEN_VECTORIZE_AVX) || defined(EIGEN_VECTORIZE_FMA) || !defined(EIGEN_VECTORIZE_SSE2)
#error Expected Eigen SSE without AVX or FMA
#endif
    static_assert(Eigen::internal::packet_traits<double>::size == 2);
    static_assert(EIGEN_MAX_ALIGN_BYTES == 16);
#ifdef __AVX2__
    const bool arch_avx2 = true;
#else
    const bool arch_avx2 = false;
#endif
    std::printf("{\"cpu_fma\":%s,\"eigen_fma\":%s,\"compiler_avx2\":%s,\"simd\":\"%s\",\"alignment\":%d,\"packet_doubles\":%d}\n",
                cpu_fma ? "true" : "false", eigen_fma ? "true" : "false",
                arch_avx2 ? "true" : "false", Eigen::SimdInstructionSetsInUse(),
                EIGEN_MAX_ALIGN_BYTES, int(Eigen::internal::packet_traits<double>::size));
}
""", encoding="utf-8")
    project = """
cmake_minimum_required(VERSION 4.0)
project(eigen_fma_probe LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
include_directories("${EIGEN_INCLUDE_DIR}")
"""
    for variant, arch in ARCH_FLAGS.items():
        target = f"probe_{variant}"
        project += f"add_executable({target} probe.cpp)\n"
        if arch:
            project += f"target_compile_options({target} PRIVATE {arch} /fp:precise)\n"
    (probe / "CMakeLists.txt").write_text(project, encoding="utf-8")
    build_dir = probe / "build"
    logged([
        "cmake", "-S", probe, "-B", build_dir, "-A", "x64",
        f"-DEIGEN_INCLUDE_DIR={REPO / '3rdparty/eigen'}",
    ], artifacts / "configure-eigen-probe.log")
    for variant in ARCH_FLAGS:
        with eigen_sse(artifacts) if variant == "G" else nullcontext():
            logged(["cmake", "--build", build_dir, "--config", "Release", "--target", f"probe_{variant}"],
                   artifacts / f"build-eigen-probe-{variant}.log")
    observations = {}
    for variant, arch in ARCH_FLAGS.items():
        log = artifacts / f"eigen-probe-{variant}.log"
        logged([build_dir / "Release" / f"probe_{variant}.exe"], log)
        observations[variant] = {"arch_flag": arch, **json.loads(log.read_text(encoding="utf-8"))}
        if observations[variant]["simd"] != observations["A"]["simd"]:
            raise RuntimeError("Eigen SIMD differs from A")
        if observations[variant]["compiler_avx2"] != (variant == "G"):
            raise RuntimeError("Unexpected AVX2 mode")
        if not observations[variant]["cpu_fma"]:
            raise RuntimeError("The Windows runner did not report FMA support")
    write_json(artifacts / "eigen-fma.json", observations)


def runner(root, artifacts):
    import winreg

    from ctypes import wintypes

    processor_has_feature = ctypes.WinDLL("kernel32").IsProcessorFeaturePresent
    processor_has_feature.argtypes = [wintypes.DWORD]
    processor_has_feature.restype = wintypes.BOOL
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    avx = bool(processor_has_feature(39))  # PF_AVX_INSTRUCTIONS_AVAILABLE
    avx2 = bool(processor_has_feature(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE
    write_json(artifacts / "runner.json", {
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=REPO).strip(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "avx": avx,
        "avx2": avx2,
        "image": os.getenv("ImageOS"),
        "image_version": os.getenv("ImageVersion"),
    })
    subprocess.run(["git", "submodule", "status"], cwd=REPO, check=True)
    # Compare against the committed bytes even when Git converts checkout line endings.
    (artifacts / "golden-Windows.tum").write_bytes(
        subprocess.check_output(["git", "show", f"HEAD:{GOLDEN.as_posix()}"], cwd=REPO)
    )
    if not (avx and avx2):
        raise RuntimeError("The Windows runner must report AVX and AVX2 support")
    probe_eigen(root, artifacts)


def verify_cl_flags(build_dir, variant, log):
    arch = ARCH_FLAGS[variant]
    expected = [arch.upper()] if arch else []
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
    arch = ARCH_FLAGS[variant]
    if arch:
        for key in ("CFLAGS", "CXXFLAGS"):
            env[key] = (env.get(key, "") + " " + arch + " /fp:precise").strip()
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
    if variant != "A":
        baseline = json.loads((artifacts / "build-A.json").read_text(encoding="utf-8"))
        if compilers != baseline["compilers"]:
            raise RuntimeError(f"Build {variant} selected different compilers from build A")
    build_s, _ = logged([
        "cmake", "--build", build_dir, "--config", "Release", "--parallel", "2",
        "--target", "lidar_odometry_step_1",
    ], artifacts / f"build-{variant}.log")
    commands = verify_cl_flags(build_dir, variant, artifacts / f"cl-commands-{variant}.log")
    write_json(artifacts / f"build-{variant}.json", {
        "configure_s": configure_s, "build_s": build_s, "compilers": compilers, "command_logs": len(commands),
        "compiler_commands": sum(commands.values()), "verified_arch_flag": arch,
    })


def inspect_binary(build_dir, artifacts, variant):
    binary = build_dir / "bin/Release/lidar_odometry_step_1.exe"
    config, = build_dir.glob("CMakeFiles/*/CMakeCXXCompiler.cmake")
    compiler = re.search(r'set\(CMAKE_CXX_COMPILER "([^"]+)"', config.read_text(encoding="utf-8"))
    dumpbin = Path(compiler.group(1)).with_name("dumpbin.exe")
    assembly = build_dir / "step1.asm"
    with assembly.open("wb") as stream:
        subprocess.run([dumpbin, "/nologo", "/disasm:nobytes", binary], stdout=stream, check=True)
    fma = []
    ymm = 0
    with assembly.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if re.search(r"\bvfn?m(?:add|sub)", line, re.I):
                fma.append(line.strip())
            if re.search(r"\bymm[0-9]+", line, re.I):
                ymm += 1
    write_json(artifacts / f"instructions-{variant}.json", {
        "ymm_lines": ymm, "fma_lines": len(fma), "examples": fma[:10],
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
    })


def trajectory_stats(reference, candidate):
    reference_times, reference_xyz = load(reference)
    candidate_times, candidate_xyz = load(candidate)
    before, after = reference.read_bytes(), candidate.read_bytes()
    def pose_rows(contents):
        return [row for row in contents.splitlines() if row.strip() and not row.lstrip().startswith(b"#")]

    changed = [i for i, (a, b) in enumerate(zip(pose_rows(before), pose_rows(after))) if a != b]

    def describe_pose(index):
        stamp = candidate_times[index]
        return {
            "pose": index + 1,
            "timestamp_s": stamp,
            "elapsed_s": float(Decimal(stamp) - Decimal(candidate_times[0])),
        }

    stats = {
        "positions": len(candidate_xyz),
        "byte_identical": before == after,
        "sha256": hashlib.sha256(after).hexdigest(),
        "first_changed_tum_row": describe_pose(changed[0]) if changed else None,
    }
    # Match the stock ATE script's pairing and timestamp rules for the high-precision report.
    if len(reference_times) == len(candidate_times) and candidate_times and all(
        abs(float(a) - float(b)) <= 1e-5 for a, b in zip(reference_times, candidate_times)
    ):
        errors = [math.dist(a, b) for a, b in zip(reference_xyz, candidate_xyz)]
        # TUM positions have micrometre resolution. Remove floating-point noise at exactly 1 mm.
        over_1mm = [i for i, error in enumerate(errors) if round(error, 12) > 0.001]
        stats.update(
            ate_rmse_mm=math.sqrt(mean(e * e for e in errors)) * 1000,
            max_error_mm=max(errors) * 1000,
            changed_tum_rows=len(changed),
            positions_over_1mm=len(over_1mm),
            percent_positions_over_1mm=100 * len(over_1mm) / len(errors),
            first_position_over_1mm=describe_pose(over_1mm[0]) if over_1mm else None,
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
    for path in result.glob("trajectory_lio_*.csv"):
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
        for variant in ARCH_FLAGS
    }
    saved = {
        variant: {timer: averages["A"][timer] - averages[variant][timer] for timer in TIMERS}
        for variant in ("G",)
    }
    reduction = {
        variant: {timer: 100 * saved[variant][timer] / averages["A"][timer] for timer in TIMERS}
        for variant in saved
    }
    trajectories = {run_id: artifacts / run_id / "calibration-room-trial-1.tum" for run_id in RUN_ORDER}
    comparisons = {
        f"{a} vs {b}": trajectory_stats(trajectories[a], trajectories[b]) for a, b in combinations(RUN_ORDER, 2)
    }
    raw = {}
    for run_id in RUN_ORDER:
        folder = artifacts / run_id
        files = [folder / "session_ini_poses.mri", *sorted(folder.glob("trajectory_lio_*.csv"))]
        raw[run_id] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    write_json(artifacts / "raw-hashes.json", raw)
    write_json(artifacts / "summary.json", {
        "raw_files_identical": all(files == raw["1-A"] for files in raw.values()),
        "csv_count": len(raw["1-A"]) - 1,
        "runs": runs, "average_seconds": averages, "seconds_saved_vs_A": saved, "percent_less_time_vs_A": reduction,
        "pairwise": comparisons,
    })
    for variant in ARCH_FLAGS:
        inspect_binary(artifacts.parent / f"build-{variant}", artifacts, variant)
    return int(any(run["ate_exit_code"] != 0 or not run["byte_identical"] for run in runs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("runner")
    commands.add_parser("build").add_argument("variant", choices=ARCH_FLAGS)
    commands.add_parser("run").add_argument("run_id", choices=RUN_ORDER)
    commands.add_parser("summarize")
    args = parser.parse_args()
    root = Path(os.environ["RUNNER_TEMP"]) / "lio-avx2"
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    if args.command == "runner":
        return runner(root, artifacts)
    if args.command == "build":
        if args.variant == "G":
            with eigen_sse(artifacts):
                return build(root, artifacts, args.variant)
        return build(root, artifacts, args.variant)
    if args.command == "run":
        return regression(root, artifacts, args.run_id)
    return summarize(artifacts)


if __name__ == "__main__":
    sys.exit(main())
