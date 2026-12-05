#!/usr/bin/env python3
"""Smoke-test a trusted HDMapping Windows ZIP."""

import argparse
import os
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "archive", type=Path, help="trusted ZIP produced by deploy_mandeye.bat"
    )
    args = parser.parse_args()

    with TemporaryDirectory(
        prefix="HDMapping test ", dir=os.environ.get("RUNNER_TEMP")
    ) as directory:
        package = Path(directory) / "package"
        with ZipFile(args.archive) as archive:
            archive.extractall(package)

        for name in ("proj.db", "egm96_15.gtx"):
            resource = package / name
            if not resource.is_file() or resource.stat().st_size == 0:
                raise ValueError(f"Missing or empty packaged file: {name}")

        env = os.environ.copy()
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        # Put the TOML outside the extracted tree so Step 1 must create it.
        params = Path(directory) / "parametry-Żółć.toml"
        subprocess.run(
            [package / "lidar_odometry_step_1.exe", "--dump-default-params", params],
            cwd=package,
            env=env,
            check=True,
            timeout=30,
        )
        if not tomllib.loads(params.read_text(encoding="utf-8")):
            raise ValueError("Empty default parameter set")


if __name__ == "__main__":
    main()
