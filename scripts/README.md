# Repository management utilities

* `run_clang_format.py` — runs `clang-format` on all C/C++ source and header files located in:

  * `core`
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

## Step 1–3 performance study on the fork

The opt-in [benchmark](benchmark/) measures the product built from a single PR revision.
[protocol.json](benchmark/protocol.json) fixes the product base, archives, solver settings, limits and budget.
The [workflow](../.github/workflows/hdmapping-benchmark.yml) runs only on the same-repository PR 35 in
`dlubom/HDMapping` when the `benchmark-35` or `benchmark-35-retest` label is added. A push alone does not start a campaign.
No publishing credentials are used. Leave the default `HD_BENCHMARK=OFF` for normal builds.

### Operating the campaign

Run unit checks with Python 3.12. Preview the initial job list locally in an empty scratch directory.

~~~sh
python -m pip install -r scripts/benchmark/requirements.txt
python -m unittest discover scripts/benchmark
repo=$(pwd)
scratch=$(mktemp -d)
(cd "$scratch" && python "$repo/scripts/benchmark/campaign.py" pilot && cat report/plan.json)
~~~

For an authorized new campaign, verify the PR head, ensure there is no running campaign, then add the label once.
Leave the label in place while it runs. The matrix is generated by code. No one needs to edit flags between jobs.

~~~sh
gh pr view 35 -R dlubom/HDMapping --json headRefOid,labels
gh pr edit 35 -R dlubom/HDMapping --add-label benchmark-35
gh run list -R dlubom/HDMapping --workflow hdmapping-benchmark.yml
gh run view "$run" -R dlubom/HDMapping
gh run download "$run" -R dlubom/HDMapping -p 'report-*' -D "$scratch/reports"
~~~

The reducer reads completed jobs and manifests, charges missing results conservatively and writes
`report-<next wave>-<attempt>/plan.json`. Check `spent`, `remaining`, `deferred` and the next job list there.
The 10,000 runner-minute envelope counts elapsed runner minutes across platforms, independent of price.
The planner reserves 70 minutes for coordination, uses at most four simultaneous comparisons, targets 300 minutes
per job and caps its timeout at 330. It budgets by timeout, then releases unused minutes at each boundary.
A missing pilot gets one retry during the survey. A second absence blocks that platform. A failed comparison leaves other comparisons running.
`gh run cancel "$run" -R dlubom/HDMapping` stops a campaign. Download completed artifacts first when possible.
Only rerun a whole campaign. Partial reruns cannot reuse earlier states. Job results and seeds are
scoped by attempt. A full rerun uses the same revision and counts towards the budget. Before retrying, check the remaining envelope
against the **entire** cost of repeated and downstream jobs. Never mix revisions, attempts of one pair,
or regenerated fixtures. Before starting a replacement campaign on a new SHA, stop its predecessor and charge the elapsed minutes
of that run in `protocol.json` under `previous_runs` keyed by run ID. Its observations stay separate.
Keep an incomplete report when the budget or fixture lifetime is exhausted.

For a limited follow-up, use the `benchmark-35-retest` label instead. Its allowlist is the ordered
`retest` array of `platform:variant` entries in `protocol.json`. Inspect the planned platforms locally
with `BENCH_RETEST=true python "$repo/scripts/benchmark/campaign.py" pilot` from the scratch directory.
Only those platforms get fresh pilots. The planner uses remaining minutes for listed pairs, retries
deferred pairs in refine and leaves out unrelated diagnostics and combinations. Confirmation and
validation use only this run. The optional `extra_validation` list reserves three holdout checks
for a clean exploratory lead even when different CPU models prevented confirmation. These measurements
cannot replace missing confirmations. Keep prior pilot and survey evidence for separate comparison.
The budget includes conservative debits for earlier runs, including the cancelled macOS slot.
Use a fresh ledger for a separately authorized campaign.
The new `strict-cxx` experiment limits strict FP to C++ compilation and `lld-exe` changes the linker
only for executables. They are separate hypotheses from all-target strict FP and lld. GCC PGO training
uses atomic counter updates. Windows Ninja generates Release only so deploy selects the intended directory.

| Checkpoint | Action and evidence | Gate |
| --- | --- | --- |
| P01 | Pin checkout, submodules, OS image, CPU features, CMake and dependencies | Reject unexpected revision or unsupported ISA |
| P02 | Fetch [Zenodo 21318128](https://doi.org/10.5281/zenodo.21318128), verify archive MD5 and hash platform golden from Git | Stop on checksum errors |
| P03 | Configure clean Release, record cache, CMake File API commands, verbose build and Eigen SIMD/FMA | Reject absent requested options |
| P04 | Run CTest, package, extract and hash binaries, inventory contents | Test or deployment failures exclude promotion |
| P05 | Run default Step 1 on full calibration-room trial 1, convert to TUM and run lio_ate.py | Preserve the 1 mm limit and check exact bytes separately |
| P06 | Build frozen Step 2 and Step 3 inputs from the first control, hash every file | Verify scan IDs, order and link timestamps |
| P07 | Run each Step 2 solver on its own copy of the same eight scans | Check actual iterations, changes and saved transforms |
| P08 | Run isolated Step 3 on both post-ICP sessions | Check solver, residuals, IDs and MRP round trip |
| P09 | Run both raw trials through ICP and the shared graph for each build | Keep trial 1 timing shared with P05, check TLS-derived tracks |
| P10 | Pilot E00 builds A twice per recipe | Freeze per-stage translation and rotation maxima before B |
| P11 | Survey E01–E15 in independent paired jobs | ABBA, split into AB and BA if needed |
| P12 | Refine with D01–D04, repeat R01 and at most one C01 per platform | Diagnose changes, never combine a failed variant |
| P13 | Confirm leaders for pipeline and time to package | Require independent matched jobs on the same CPU model |
| P14 | Validate Step 1 against paired controls on three held-out environments | Require all three TUMs to be byte-identical to their controls |
| P15 | Freeze neutral quality packet before writing profile key for each pair | Recompute from evidence, keep failed cases |
| P16 | Generate summary, offline report and eligible candidates by metric | Leave settings unchanged when evidence is insufficient |

### What each comparison measures

`builds.py` follows the Release recipes including utilities and tests. Windows x64 uses MSVC GENERIC,
CPack and the deploy ZIP. Ubuntu 24.04 x64 uses GCC GENERIC from the build tree. Debian amd64 uses
the Ubuntu package job with system libraries, AUTO and the extracted DEB. Apple Silicon uses Apple Clang
AUTO, Homebrew TBB, the directory bundle and a mounted DMG. Benchmark binaries are disposable.
Separate clocks cover setup, input preparation, configuration, build including link, tests, packaging,
upload and application processes. Only the compressed calibration-room archive can be restored from the existing regression cache.
Each job verifies its checksum before extraction. Build directories start empty. OS caches can be warm.
Time to package adds configuration, build, any PGO training and packaging. For ordinary Ubuntu the endpoint
is the built product. Postprocessing, integrity checks, downloads and data copies are outside application time.

| Groups | Independent interventions |
| --- | --- |
| E01–04 | Windows AVX, AVX2. Linux AVX2 without FMA, AVX2 with FMA |
| E05–08 | Linux O3, macOS O2, GCC LTO, Apple ThinLTO, MSVC without GL/LTCG |
| E09–10 | CPU tuning, M4 tuning alone and with ThinLTO only on M4, DEB GENERIC |
| E11–12 | Clang, clang-cl, lld and mold where available |
| E13 | GCC and Apple PGO with separate flat-room training and profile checks |
| E14 | FP contraction off, MSVC strict and exploratory fast math |
| E15 | Parallelism, Ninja, ZIP Fastest, DEB Zstandard or DMG ULFO compression |
| D01–04 | Disable Eigen vectorization, contraction, FMA or the suspect LTO/fast math option relative to the changed build |

`training.py` uses two disjoint windows of the single flat-room traversal for graph training. It never uses the
scored recordings. Unsupported CPU features are reported. Do not extrapolate between Intel, AMD and Apple
models or recommend a CPU-specific binary as the generic release.

### Reproducing registration

`fixtures.py` generates the frozen [project](benchmark/calibration.mjp) from two unmodified Step 1 outputs.
Each link starts from timestamp-matched TLS poses and is refined by trimmed point-to-point ICP on every
eleventh point at 1–25 m. At least 65% of sampled points in **each** direction must be within 10 cm.
The fixed pairs are (2,42), (10,13), (37,35). Edge sigmas are 2 cm and 0.2 degrees.
The graph fixes the first scan, uses 1 cm and 0.1 degree odometry sigmas and runs 100 iterations.
The TLS comparison uses a single anchor for the two sessions. Its reference also initialized the links,
so it is a consistency check. It cannot establish independent survey accuracy.

~~~sh
python scripts/benchmark/fixtures.py /path/to/calibration-room /tmp/reconstructed.mjp
cmake -B build -DCMAKE_BUILD_TYPE=Release -DHD_BENCHMARK=ON
cmake --build build --config Release --target multi_view_tls_registration_step_2 multi_session_registration_step_3
~~~

For a local replay, extract `fixture-<attempt>-<platform>` outside the repository. Copy it to a new directory per run.
`pipeline.py` calls the two existing applications with `--benchmark /absolute/config.json`. This writes
`session_poses.mrp` **in place**. Use only disposable copies. For Step 3 keep the project beside
`trial-1/session.mjs` and `trial-2/session.mjs`. For Step 2 use the isolated `step2/session.mjs`.
Example configurations follow. Replace the paths and use different output files for each run.

~~~json
{"input":"/tmp/copy/step2/session.mjs","out":"/tmp/icp.json","method":"icp","iterations":3,"threads":2,"voxel":0.35}
~~~

~~~json
{"input":"/tmp/copy/calibration.mjp","out":"/tmp/graph.json","iterations":100,"voxel":0.35,"sigma_m":0.01,"sigma_deg":0.1}
~~~

The other isolated methods are ndt (6 iterations), plane (3) and pgslam (6, add `"seed":35` to its configuration).
Full-chain time sums Step 1 and ICP for both full trials plus Step 3 once. Do not add P05 again.

### Reading evidence and investigating a regression

* `worker.py` stores the machine, configuration, full logs, command lines, hashes, TUM, per-pose series,
  iteration traces, parameters, full-precision matrices and saved poses in `evidence-<job>-<attempt>`.
  The frozen input artifact lasts seven days. Download it early for offline reproduction.
  Evidence and reports request 90 days. Keep an external local copy for longer investigations.
* `measurements.py` checks identity and finite rigid poses in the original frame. Any different TUM bytes
  trigger review even below the upstream limit. An RMSE above 1 mm is a regression. Trial 2 and holdouts
  are compared to their own paired controls. Registration changes must stay within the E00 envelope.
  The report marks nonzero registration differences inside this envelope as `within A/A`.
  E00 spread above 1 mm or 0.01 degrees, or a changed baseline, blocks promotion. Never widen a limit.
* Review `blind.json` before opening `key.json` and named build logs. These are stored together after
  automated scoring. This is a review convention, not access control. To verify an extracted packet run
  `python scripts/benchmark/replay.py /path/to/evidence-directory` with the pinned dependencies on the original OS.
  For cross-platform diagnosis add `--report-angle-roundoff`. This prints the largest rounding difference
  and allows at most 1e-12 degrees only in recomputed angular maxima and quantiles. Hashes, original
  quality decisions, all translations and the default exact replay remain unchanged. The campaign never uses this option.
* In `report-finish-*/report.html`, filter by platform and metric. Overlay traces by time or distance.
  Check first changed pose, peak and endpoint, counts above 1 mm, angular error and p50/p90/p95/p99/max.
  Use `errors.npz` for full resolution. Compare iteration counts, resets and timeouts with `*-iterations.json`,
  then inspect the first affected cloud, isolated versus chained poses, graph residuals and compiler options.
  Record observed differences, proposed cause, counterexample, diagnostic pair and unresolved questions separately.
* `analysis_report.py` summarizes paired fractional gains (1 − candidate/control) per runner job.
  Positive values mean less time or fewer bytes. `summary.json` includes all outcomes and paired deltas.
  `candidates.json` lists the fastest eligible configurations per metric. Recommendations require balanced
  orders, at least three jobs, all gains positive, median gain ≥3% and larger than MAD, positive lower
  bound of a 95% bootstrap interval and complete clean validation. Fast math stays exploratory.
  Treat intervals based on few jobs as descriptive. Inspect the raw evidence before making any change.
