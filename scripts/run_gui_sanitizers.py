"""Run one Linux process under the GUI Clang sanitizers and retain all three report channels."""

import argparse
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import time


DIAGNOSTIC = re.compile(
    r"runtime error:|(?:ERROR|WARNING|SUMMARY): (?:Address|UndefinedBehavior|Leak)?Sanitizer"
    r"|Sanitizer(: ?DEADLYSIGNAL| CHECK failed| has encountered a fatal error|: nested bug)"
)


def evaluate(directory, pid, code):
    initialized = checking = leaks = False
    reports = []
    frames = []
    for path in sorted(directory.iterdir()):
        with path.open(errors="replace") as stream:
            for number, line in enumerate(stream, 1):
                initialized |= f"=={pid}==AddressSanitizer Init done" in line
                checking |= f"=={pid}==LeakSanitizer: checking for leaks" in line
                leaks |= f"=={pid}==ERROR: LeakSanitizer: detected memory leaks" in line
                if reports and line.lstrip().startswith("#") and re.search(r":\d+:\d+", line):
                    frames.append(line.strip())
                if DIAGNOSTIC.search(line):
                    reports.append(f"{path.name}:{number}: {line.rstrip()}")

    # A signal, _Exit(0) or an early sanitizer abort can bypass the exit-time leak check.
    passed = code == 0 and initialized and checking and not reports
    return {
        "status": "PASS" if passed else "FAIL",
        "asan_initialized": initialized,
        "leak_check_started": checking,
        "lsan": "FAIL" if leaks else "PASS" if passed else "NOT RUN",
        "reports": reports,
        "frames": frames,
    }


def sample(pid):
    proc = Path("/proc") / str(pid)
    try:
        fields = dict(line.split(":", 1) for line in (proc / "status").read_text().splitlines())
        return [int(fields["VmRSS"].split()[0]), int(fields["Threads"]), len(list((proc / "fd").iterdir()))]
    except (OSError, KeyError):
        return None  # The process can exit between reads.


def sanitizer_options(destination):
    options = {
        "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1",
        "UBSAN_OPTIONS": "print_stacktrace=1:halt_on_error=1",
        "LSAN_OPTIONS": "exitcode=23",
        "ASAN_SYMBOLIZER_PATH": "/usr/bin/llvm-symbolizer-18",
    }
    for key in options:
        options[key] = os.environ.get(key, options[key])
    options["ASAN_OPTIONS"] += f":verbosity=1:log_path={destination}"
    return options


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", choices=("file", "stdout", "stderr"), default="file")
    parser.add_argument("directory", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command:
        parser.error("expected a command")
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    destination = directory / "sanitizer" if args.log == "file" else args.log
    options = sanitizer_options(destination)

    samples = []
    start = time.monotonic()
    with (directory / "stdout").open("xb") as out, (directory / "stderr").open("xb") as err:
        with subprocess.Popen(args.command, stdout=out, stderr=err, env={**os.environ, **options}) as child:
            while child.poll() is None:
                values = sample(child.pid)
                if values:
                    samples.append([round(time.monotonic() - start, 6), *values])
                time.sleep(0.01)

    result = {
        "command": args.command,
        "options": options,
        "pid": child.pid,
        "returncode": child.returncode,
        "seconds": time.monotonic() - start,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
        **evaluate(directory, child.pid, child.returncode),
    }
    with (directory / "resources.csv").open("w") as stream:
        print("seconds,rss_kib,threads,fds", file=stream)
        for row in samples:
            print(*row, sep=",", file=stream)
    (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
