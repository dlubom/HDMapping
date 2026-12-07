"""Run Step 1 and Step 2 using the Release modules built by CMake."""

import argparse
from importlib import import_module
from pathlib import Path
from time import monotonic

DATA_DIR = Path(r"C:\Users\Admin\Documents\Mosaic\hdmapping_experiments\lidar_1_automatic")


def run(data_dir: Path) -> None:
    # core_py registers the WorkerData type returned by run_lidar_odometry.
    import_module("Release.core_py")
    lo = import_module("Release.lidar_odometry_py")
    mvr = import_module("Release.multi_view_tls_registration_py")

    params = lo.LidarOdometryParams()
    for grid in (params.in_out_params_indoor, params.in_out_params_outdoor):
        grid.resolution_X = grid.resolution_Y = grid.resolution_Z = 0.3
    start = monotonic()
    workers = lo.run_lidar_odometry(str(data_dir), params)
    if not workers:
        raise RuntimeError(f"No odometry result for {data_dir}")
    output = Path(lo.save_results_automatic(params, workers, str(data_dir), monotonic() - start))
    session = output / "session.mjs"
    if not session.is_file():
        raise FileNotFoundError(session)
    registration = mvr.TLSRegistration()
    registration.initial_pose_to_identity = True
    registration.use_icp = True
    mvr.run_multi_view_tls_registration(str(session), registration, str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, nargs="?", default=DATA_DIR)
    run(parser.parse_args().data_dir)
