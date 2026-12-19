# Repository management utilities

* `run_clang_format.py` — runs `clang-format` on all C/C++ source and header files located in:

  * `core`
  * `processing`
  * `apps`
  * `pybind`
  * `shared`
  * `raylib_widgets`
  * `rosbags`
  * `recording_sources`

* `run_check_clang_format.py` — checks whether running `clang-format` would modify any tracked project files. The script runs `run_clang_format.py` and then checks the Git working tree for changes. If formatting would produce changes, the check fails and lists the affected files.

* `run_submodules_sync_update.py` — initializes and updates Git submodules recursively using:
  `git submodule sync` and `git submodule update --init --recursive`.

* `run_pull_submodules_changes.py` — updates submodules located under `3rdparty`. For each submodule, the script:

  * reads the branch configured in `.gitmodules`;
  * initializes the submodule if it is missing;
  * fetches from `origin`;
  * switches to the configured branch;
  * performs a fast-forward-only pull;
  * reports whether the submodule was actually updated.

  Submodules without a branch configured in `.gitmodules` are reported and skipped.

## Building the macOS DMG locally

From the repository root, build the distribution with Homebrew oneTBB so HDMapping and OpenCV use the same library. Enable utility applications to include MR calibration.

```sh
brew install cmake opencv proj tbb create-dmg
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DFREEGLUT_COCOA=ON -DBUILD_WITH_BUNDLED_ONETBB=OFF -DBUILD_WITH_UTILITY_APPLICATION=ON
cmake --build build --parallel
./macos_bundle_toolkit/create_dir_bundle.sh && ./macos_bundle_toolkit/create_dir_bundle_dmg.sh
```

# Data utilities

* `resample_imu.py` — resamples Mandeye IMU CSV files to a lower rate (default 200 Hz) by averaging all samples in each 1/rate window, so vibration above the new Nyquist rate is attenuated instead of aliased. Handles `imu****.csv` and external-IMU subfolders such as `MURATA_IMU/`. Given a scan folder, it writes a copy (`<folder>_imu200hz` by default; other files hard-linked when possible) with the IMU resampled, leaving the input untouched:

  ```
  python3 scripts/resample_imu.py /path/to/continousScanning_0013 --rate 200
  ```

* `lio_to_tum.py` — converts a `lidar_odometry_step_1` result folder (`lio_result_N`) to a TUM trajectory (`timestamp tx ty tz qx qy qz qw`). Uses `session_ini_poses.mri`, the poses step 1 wrote, because steps 2 and 3 overwrite `session_poses.mrp`. Timestamps with a fractional nanosecond part (step 1 writes them as a double, e.g. `128007970059.99998474` when time counts from device power-on) are rounded to the nearest nanosecond. Standard library only:

  ```
  python3 scripts/lio_to_tum.py /path/to/lio_result_0 trajectory.tum
  ```

* `bag_loading_campaign.sh` (with `bag_loading_campaign.py`) — loading test campaign for ROS1 bags and MCAP files. Downloads public lidar + IMU recordings from Hugging Face and Zenodo, writes each in every format step 1 reads (MCAP none/lz4/zstd, ROS1 bag none/bz2/lz4, a recording split into several files), times `lidar_odometry_step_1` loading each one and checks that all variants load the same points and IMU samples. Runs in bash on Linux, macOS and MSYS2 (on Windows with the python.org Python); keeps its Python environment, downloads (about 2.8 GB, 9 GB with `--large`) and results in `~/hdmapping_bag_campaign`:

  ```
  scripts/bag_loading_campaign.sh --list
  scripts/bag_loading_campaign.sh --step1 build/bin/lidar_odometry_step_1
  scripts/bag_loading_campaign.sh run --variants ros1_bz2 mcap_zstd
  ```

* `lio_ate.py` — absolute trajectory error of a TUM trajectory against a golden one: poses paired in order with timestamps within `--max-dt-s` (default 10 µs), position RMSE without alignment. Exits 0 when the RMSE is within `--max-ate-m` (default 0.001 m), 1 when it is not, 2 when the poses or timestamps differ. Standard library only:

  ```
  python3 scripts/lio_ate.py golden.tum trajectory.tum --max-ate-m 0.001
  ```

* `plot_session_uncertainty.py` — plots the CSV written by `session_uncertainty_calculation` (any `--method`): a top view of the trajectory coloured by the position sigma with the x-y covariance ellipses, and the pose sigmas over time with sigma0 and correspondences (or converged Monte Carlo runs). Shows the figures, or saves them with `--output`. Needs `numpy` and `matplotlib`:

  ```
  python3 scripts/plot_session_uncertainty.py uncertainty.csv --output uncertainty.png
  ```

# MCP developer checks

`run_mcp_checks.py` runs fail-on-difference gofmt, the pinned golangci-lint
(govet, staticcheck, errcheck, unused), contract tests, journal parser fuzzing
and govulncheck. Ordinary tests replay the fuzz seed corpus; `mcp-check` also
requires discovery of `FuzzDecodeJournal` and runs it with `-fuzztime=10s`
and two workers on each native CI platform.
CMake uses Go 1.27.5 for MCP builds and checks. If the host version differs,
it downloads the official archive and verifies the SHA-256 pinned in
[`cmake/go.cmake`](../cmake/go.cmake). MCP OFF does not require Go.
Quality tools are built from the separate
`apps/hdmapping_mcp/tools` module and are never installed with the product.

```sh
cmake -B build -DBUILD_WITH_MCP=ON -DBUILD_TESTING=ON -DHDMAPPING_MCP_QUALITY=ON
cmake --build build --target hdmapping_mcp_build mcp-check mcp-check-controls
ctest --test-dir build -L mcp --output-on-failure
```

On Linux amd64 enable `-DHDMAPPING_MCP_RACE=ON` (cgo and a C compiler required),
then run `cmake --build build --target mcp-race`; `mcp-check-controls` also checks
the race detector with a temporary reproducer. Controls copy sources into a
temporary directory, inject known format/analyzer/test failures, require the
expected diagnostics and remove the copies. Product files are not modified.

The vulnerability matrix is darwin/linux/windows × amd64/arm64, `CGO_ENABLED=0`,
no build tags. Tests run natively; analysis of another GOOS does not qualify its
runtime. CMake's `mcp-contract` test uses the built executable. To test a relocated
installation, run from `apps/hdmapping_mcp` with the pinned Go on PATH:

```sh
HDMAPPING_MCP_EXECUTABLE='/path with spaces/żółć/bin/hdmapping-hdmapping_mcp' go test -vet=off -count=1 ./...
```

The subprocess runs with an empty PATH and a temporary working directory.
Go/Python are developer dependencies only. `-vet=off` avoids duplicating the full
vet pass already owned by golangci-lint. `go test ./...` remains usable directly.

`check_mcp_install.py` installs the complete `applications` component into a
temporary prefix, moves it to a path with spaces and Polish characters, then
reuses CTest's SDK contract against that executable. It takes `--build-dir`,
`--config` (default `Release`) and `--mcp ON|OFF`. OFF checks the absence of MCP
tests, the installed executable and Go bootstrap artifacts; use a fresh build
directory and configure with `-DHDMAPPING_GO_EXECUTABLE=must-not-run-go` to prove
OFF does not consult Go. To check an existing package instead of CMake install,
also pass `--package-dir` and its relative `--package-executable`; the entire
package is copied and relocated before testing. The macOS checks require the
bundled PROJ database and the ON variant runs the native CRS test with external
PROJ databases blocked. Temporary copies are removed.

MCP defaults to ON in fresh build directories. The product workflows use this
default and also build with explicit OFF on MCP branches. Use
`-DBUILD_WITH_MCP=OFF` for cross-compilation or macOS universal binaries. ON runs
Go quality gates including the process tests and fuzzing
of both the journal and IPC frame parsers. On Windows run
`python scripts/run_mcp_checks.py --build-dir build --checks format lint test fuzz vuln controls`
from a standalone console after configuring
with `HDMAPPING_MCP_QUALITY=ON`. The hosted Windows runner uses
`check_mcp_windows.ps1` to run these checks, CTest and relocation under the
same account in an independent Windows process. Both variants build the full product,
run CTest and check installation/relocation. The checker starts the adapter,
coordinator and worker from the moved Windows deploy directory, extracted DEB
or mounted DMG with an empty product PATH. OFF checks for all three binaries.

P03 C++ checks run in the bundled Ubuntu workflow. Build with
`BUILD_WITH_MCP=ON`, `BUILD_TESTING=ON`, `CMAKE_EXPORT_COMPILE_COMMANDS=ON`
and `HDMAPPING_PROCESSING_TIDY=ON` using Ninja or Makefiles. Run
`cmake --build build --target processing-tidy processing-check-controls`
and `ctest --test-dir build -L processing-runtime --output-on-failure`.
Use clang-tidy 18.1.3 on Ubuntu or 22.1.8 on macOS and clang-format 21.
For sanitizers, configure separate Clang builds with
`HDMAPPING_PROCESSING_SANITIZER=address-undefined` and `thread` respectively
and run the instrumented `processing_runtime_test` and negative controls.

For P04 run `ctest --test-dir build -L processing-snapshot --output-on-failure`.
The Ubuntu sanitizer jobs also run this CTest with the instrumented processing
and session snapshot targets. To exercise a real session in the raylib step 2
test build, set `HDMAPPING_SNAPSHOT_TEST_DIRECTORY` to a new directory under
an existing parent, start `multi_view_tls_registration_step_2 session.mjs`,
and press F9 in the loaded window. Close the window and use
`processing_snapshot_test --read-gui-snapshot <directory>` to check the
snapshot in a fresh headless process.

For P05 build `processing_publication_test` with MCP and testing enabled.
`ctest --test-dir build -L processing-publication --output-on-failure` runs the
publication contracts and a Python 3 subprocess test. The test binary also
provides `--publish <session.mjs> <destination> <attempt-id>`,
`--export <published-directory> <destination>` and `--read <published-directory>`
for a native session round trip on an existing dataset.
