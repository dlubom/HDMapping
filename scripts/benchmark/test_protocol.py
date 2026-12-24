import tempfile
import unittest
from pathlib import Path

import numpy as np
from fixtures import check_sessions, fit
from measurements import compare, read_mrp, score_poses


class Protocol(unittest.TestCase):
    def test_submillimetre_change_is_not_identical(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a", Path(d) / "b"
            a.write_text("0 0 0 0 0 0 0 1\n1 0 0 0 0 0 0 1\n")
            b.write_text("0 0 0 0 0 0 0 -1\n1 0.0011 0 0 0 0 0 1\n")
            q = compare(a, b)
            self.assertEqual(q["status"], "changed")
            self.assertAlmostEqual(q["max_mm"], 1.1)
            self.assertEqual(q["over_mm"], 1)
            self.assertEqual(q["max_deg"], 0)
            self.assertEqual(compare(a, a)["status"], "identical")
            b.write_text(b.read_text().replace("0.0011", "0.002"))
            self.assertEqual(compare(a, b)["status"], "regression")
            for invalid in ["nan", "inf"]:
                b.write_text(a.read_text().replace("0 0", invalid + " 0"))
                with self.assertRaises(ValueError):
                    compare(a, b)

    def test_pose_ids_and_precision(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "session_poses.mrp"
            row = "scan.laz\n1 0 0 0\n0 1 0 0\n0 0 1 0\n0 0 0 1\n"
            p.write_text("2\n" + row * 2)
            with self.assertRaises(ValueError):
                read_mrp(p)
            p.write_text("1\n" + row)
            m = read_mrp(p)
            with self.assertRaises(ValueError):
                score_poses(m, {"other": np.eye(4)})
            x = np.eye(4)
            x[1, 3] = 0.000023
            self.assertAlmostEqual(score_poses(m, {"scan.laz": x})["max_mm"], 0.023)

    def test_fit_maps_source_into_target(self):
        pts = np.random.default_rng(42).normal(size=(6000, 3))
        t = fit(pts, pts + [0.01, 0.02, 0], np.eye(4))
        np.testing.assert_allclose(t[:3, 3], [0.01, 0.02, 0], atol=1.0e-6)

    def test_graph_rejects_reordered_clouds(self):
        with self.assertRaises(ValueError):
            check_sessions([["a", "b"], ["x"]], [["b", "a"], ["x"]])


class Builds(unittest.TestCase):
    def test_deb_reuses_release_recipe(self):
        from builds import options

        base = options("deb", "base")
        candidate = options("deb", "generic")
        self.assertIn("-DHD_CPU_OPTIMIZATION=AUTO", base)
        self.assertIn("-DHD_CPU_OPTIMIZATION=GENERIC", candidate)
        self.assertIn("-DBUILD_WITH_BUNDLED_ONETBB=OFF", base)
        self.assertIn("-DBUILD_WITH_BUNDLED_ONETBB=OFF", candidate)

    def test_compiler_override_is_checked_for_effect(self):
        from builds import check_flags

        with self.assertRaises(ValueError):
            check_flags("-O3 -march=x86-64 -O2", "", ["-O3"], [])
        with self.assertRaises(ValueError):
            check_flags("-flto -O2", "", ["-flto"], ["-flto"])
        check_flags("-O2 -O3 -flto", "-flto", ["-flto", "-O3"], ["-flto"])

    def test_windows_unsupported_isa(self):
        from builds import supported

        self.assertFalse(supported("win", "avx2", set(), "AMD EPYC"))
        self.assertFalse(supported("mac", "m4", set(), "Apple M1"))
        self.assertTrue(supported("linux", "avx2", ["avx", "avx2"], "AMD EPYC"))


class Package(unittest.TestCase):
    def test_deb_fast_package_differs_from_default_gzip(self):
        from unittest.mock import patch

        from builds import package

        with tempfile.TemporaryDirectory() as d:
            with patch("builds.command", side_effect=RuntimeError("dry run")) as command:
                with self.assertRaises(RuntimeError):
                    package("deb", "compress", Path(d), Path(d))
            self.assertIn("CPACK_DEBIAN_COMPRESSION_TYPE=zstd", command.call_args.args[0])

    def test_skip_parallel_noop(self):
        from unittest.mock import patch

        from builds import supported

        with patch("builds.os.cpu_count", return_value=2):
            self.assertFalse(supported("linux", "parallel", [], "AMD"))

    def test_deb_payload_must_confirm_compressor(self):
        from builds import check_deb

        check_deb("data.tar.zst\ncontrol.tar.gz", "compress")
        with self.assertRaises(ValueError):
            check_deb("data.tar.gz\ncontrol.tar.zst", "compress")


class DisposableBuild(unittest.TestCase):
    def test_windows_git_pack_attribute_is_repaired_only_on_permission_error(self):
        import stat

        from builds import retry_readonly

        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "pack.idx"
            target.write_bytes(b"index")
            target.chmod(stat.S_IREAD)
            with self.assertRaises(FileNotFoundError):
                retry_readonly(Path.unlink, target, FileNotFoundError())

            def unlink(path):
                self.assertTrue(path.stat().st_mode & stat.S_IWRITE)
                path.unlink()

            retry_readonly(unlink, target, PermissionError("Access denied"))
            self.assertFalse(target.exists())

    def test_corrupt_cached_archive_cannot_reach_extraction(self):
        from unittest.mock import patch

        from fixtures import unpack

        with tempfile.TemporaryDirectory() as d, patch("fixtures.subprocess.run") as cmd:
            base = Path(d)
            (base / "lio-dataset").mkdir()
            (base / "lio-dataset/calibration-room.7z").write_bytes(b"bad")
            with patch.dict("os.environ", {"RUNNER_TEMP": str(base)}), self.assertRaises(ValueError):
                unpack(base / "inputs", "calibration-room")
            cmd.assert_not_called()


class WindowsNinja(unittest.TestCase):
    def test_only_generate_release_so_deploy_selects_the_built_directory(self):
        from builds import options

        self.assertIn("-DCMAKE_CONFIGURATION_TYPES=Release", options("win", "ninja"))
        self.assertNotIn("-DCMAKE_CONFIGURATION_TYPES=Release", options("win", "base"))
        self.assertNotIn("-DCMAKE_CONFIGURATION_TYPES=Release", options("linux", "ninja"))


class RetestFlags(unittest.TestCase):
    def test_only_gcc_instrumented_build_gets_atomic_updates(self):
        from builds import flags

        self.assertIn("-fprofile-update=atomic", flags("linux", "pgo", True)[0])
        self.assertNotIn("-fprofile-update=atomic", flags("linux", "pgo")[0])
        self.assertNotIn("-fprofile-update=atomic", flags("mac", "pgo", True)[0])

    def test_reduced_scopes_still_check_actual_app_commands(self):
        from builds import flags, options

        self.assertIn("/fp:strict", flags("win", "strict-cxx")[0])
        self.assertIn("-fuse-ld=lld", flags("linux", "lld-exe")[1])
        self.assertIn("-DHD_BENCH_FLAGS=$<$<COMPILE_LANGUAGE:CXX>:/fp:strict>", options("win", "strict-cxx"))
        self.assertIn(
            "-DHD_BENCH_LINK=$<$<STREQUAL:$<TARGET_PROPERTY:TYPE>,EXECUTABLE>:-fuse-ld=lld>",
            options("linux", "lld-exe"),
        )


class RunnerCPU(unittest.TestCase):
    def test_uppercase_intel_can_run_windows_tuning(self):
        from builds import supported

        self.assertTrue(supported("win", "no-ltcg+tune", [], "INTEL(R) XEON(R) PLATINUM 8573C"))
        self.assertFalse(supported("win", "tune", [], "unknown"))
