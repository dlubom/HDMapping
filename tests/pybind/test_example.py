"""Run with the CMake bin directory on PYTHONPATH and its matching Python."""

import unittest
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


class BindingExampleTests(unittest.TestCase):
    def test_registration_receives_the_session_saved_by_odometry(self):
        from pybind import example

        core = import_module("Release.core_py")
        lo = import_module("Release.lidar_odometry_py")
        tls = import_module("Release.multi_view_tls_registration_py")
        worker_data = [core.WorkerData()]
        with TemporaryDirectory() as folder:
            scan = Path(folder)
            result = scan / "lio_result_2"
            result.mkdir()
            (result / "session.mjs").touch()
            with (
                patch.object(lo, "run_lidar_odometry", return_value=worker_data) as odometry,
                patch.object(lo, "save_results_automatic", return_value=str(result)) as save,
                patch.object(tls, "run_multi_view_tls_registration") as register,
            ):
                example.run(scan)

            input_dir, params = odometry.call_args.args
            self.assertEqual(input_dir, str(scan))
            for grid in (params.in_out_params_indoor, params.in_out_params_outdoor):
                for resolution in (grid.resolution_X, grid.resolution_Y, grid.resolution_Z):
                    self.assertAlmostEqual(resolution, 0.3)
            self.assertEqual(save.call_args.args[:3], (params, worker_data, str(scan)))
            session, settings, output_dir = register.call_args.args
            self.assertEqual(Path(session), result / "session.mjs")
            self.assertEqual(Path(output_dir), result)
            self.assertTrue(settings.initial_pose_to_identity)
            self.assertTrue(settings.use_icp)

    def test_missing_session_stops_before_step_2(self):
        from pybind import example

        core = import_module("Release.core_py")
        lo = import_module("Release.lidar_odometry_py")
        tls = import_module("Release.multi_view_tls_registration_py")
        with (
            TemporaryDirectory() as folder,
            patch.object(lo, "run_lidar_odometry", return_value=[core.WorkerData()]),
            patch.object(lo, "save_results_automatic", return_value=folder),
            patch.object(tls, "run_multi_view_tls_registration") as register,
        ):
            with self.assertRaises(FileNotFoundError) as error:
                example.run(Path(folder))
            self.assertEqual(error.exception.args[0], Path(folder) / "session.mjs")
            register.assert_not_called()

    def test_empty_recording_stops_before_registration(self):
        from pybind import example

        with TemporaryDirectory() as folder, self.assertRaisesRegex(RuntimeError, "odometry"):
            example.run(Path(folder))
