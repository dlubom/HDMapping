import tempfile
import unittest
from pathlib import Path

from analysis_report import choose, eligible, gains, render
from campaign import allocate, experiments, rounds


class Campaign(unittest.TestCase):
    def test_equal_or_tiny_gain_not_a_winner(self):
        for v in ([0.02] * 4, [0.15, 0.2, -0.01], [0.1, 0.12]):
            self.assertFalse(eligible(gains(v)))
        self.assertTrue(eligible(gains([0.06, 0.08, 0.07])))
        self.assertAlmostEqual(gains([0.06, 0.08, 0.07])["median"], 0.07)

    def test_golden_change_or_missing_validation_disqualifies(self):
        def row(idx):
            return dict(
                id=str(idx),
                platform="win",
                cpu="EPYC",
                ref="base",
                variant="avx2",
                stage="confirm",
                quality="identical",
                gain={"pipeline_s": 0.15},
            )

        rows = [row(i) for i in range(3)]
        self.assertFalse(choose(rows))
        rows.extend(
            dict(row(4 + i), stage="validate", dataset=k)
            for i, k in enumerate(["underground-garage", "long-corridor", "outdoor-urk"])
        )
        self.assertTrue(choose(rows))
        rows[0]["quality"] = "changed"
        self.assertFalse(choose(rows))

    def test_budget_and_split(self):
        jobs = list(experiments())
        self.assertEqual({j["group"] for j in jobs}, {f"E{i:02}" for i in range(1, 16)})
        self.assertEqual(rounds(80), ["AB", "BA"])
        self.assertEqual(rounds(50), ["ABBA"])
        picked, waiting = allocate([dict(id="x", minutes=110), dict(id="y", minutes=90)], 150)
        self.assertEqual([x["id"] for x in picked], ["x"])
        self.assertEqual([x["id"] for x in waiting], ["y"])

    def test_report_handles_partial_batch(self):
        with tempfile.TemporaryDirectory() as d:
            render([], ["stopped"], Path(d))
            self.assertTrue((Path(d) / "report.html").stat().st_size > 500)


class Safety(unittest.TestCase):
    def test_missing_one_holdout_is_inconclusive(self):
        def row(n):
            return dict(
                id=str(n),
                platform="mac",
                cpu="M1",
                group="F",
                ref="base",
                variant="thin",
                stage="confirm",
                quality="identical",
                gain={"pipeline_s": 0.1},
            )

        r = [row(i) for i in range(3)]
        r.extend(
            [
                dict(row(i + 3), stage="validate", dataset=k)
                for i, k in enumerate(["underground-garage", "long-corridor"])
            ]
        )
        self.assertFalse(choose(r))

    def test_regression_even_if_baseline_matches(self):
        from analysis_report import within

        self.assertFalse(within({"trial-2": {"status": "changed"}}, {}))
        self.assertFalse(
            within(
                {"graph": {"exact": False, "max_mm": 0.02, "max_deg": 0}},
                {"graph": {"exact": False, "max_mm": 0.01, "max_deg": 0.01}},
            )
        )

    def test_check_pgo_requires_all_three_apps(self):
        from training import check_profile

        with self.assertRaises(ValueError):
            check_profile(["lidar_odometry_step_1/abc.gcda"])


class Reducer(unittest.TestCase):
    def test_budget_accounts_for_stopped_jobs_and_uploads(self):
        from campaign import billed

        jobs = [
            dict(
                id=1,
                name="pilot",
                started_at="2026-01-02T00:00:00Z",
                completed_at="2026-01-02T00:01:03Z",
                steps=[
                    dict(
                        name="Run actions/upload-artifact@v4",
                        started_at="2026-01-02T00:01:00Z",
                        completed_at="2026-01-02T00:01:03Z",
                    )
                ],
            )
        ]
        cost, uploads = billed(jobs)
        self.assertEqual(cost, 2)
        self.assertEqual(uploads["pilot"], 3)

    def test_invalid_partial_run_is_not_graded(self):
        from analysis_report import evaluate

        with tempfile.TemporaryDirectory() as d:
            packet = evaluate([Path(d)], [{"stages": {}, "failure": "test"}], {}, False)
        self.assertEqual(packet["quality"], "error")


class Integrity(unittest.TestCase):
    def test_unbalanced_or_missing_pair_cannot_win(self):
        def row(i):
            return dict(
                id=str(i),
                platform="deb",
                cpu="AMD",
                stage="confirm",
                ref="base",
                variant="generic",
                quality="identical",
                order="AB",
                gain={"pipeline_s": 0.1},
            )

        rows = [row(i) for i in range(3)]
        rows.extend(
            dict(row(4 + i), stage="validate", dataset=k)
            for i, k in enumerate(["underground-garage", "long-corridor", "outdoor-urk"])
        )
        self.assertFalse(choose(rows))
        rows.extend(dict(row(i + 8), order="BA") for i in range(3))
        self.assertTrue(choose(rows))
        rows.append(dict(row(15), quality="missing", gain={}))
        self.assertFalse(choose(rows))

    def test_regression_in_one_leg_excludes_combination(self):
        from campaign import next_wave

        def row(v, q):
            return dict(platform="linux", stage="survey", ref="base", variant=v, quality=q, gain={"pipeline_s": 0.1})

        cases = [row("O3", "identical"), row("contract", "identical"), row("contract", "regression")]
        self.assertFalse(any(job["group"] == "C01" for job in next_wave("refine", cases)))

    def test_step3_changed_output_is_auditable(self):
        from analysis_report import evaluate
        from measurements import write

        with tempfile.TemporaryDirectory() as d:
            paths = [Path(d) / "r1", Path(d) / "r2"]

            def pose(x):
                return [[dict(id="scan.laz", matrix=[1, 0, 0, x, 0, 1, 0, 0, 0, 0, 1, 0])]]

            for i, path in enumerate(paths):
                write(path / "isolated-graph.json", dict(before=pose(0), after=pose(i * 0.0005)))
            runs = [dict(ok=True, stages={"isolated-graph": {"wall_s": 1}})] * 2
            result = evaluate(paths, runs, {"isolated-graph": {"exact": True}}, False)
            self.assertEqual(result["quality"], "changed")
            self.assertEqual(result["pairs"][0]["delta"]["isolated-graph"]["max_mm"], 0.5)


class Replay(unittest.TestCase):
    def test_tampering_is_detected_before_replay(self):
        from measurements import sha, write
        from replay import verify

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write(root / "blind.json", {"quality": "changed"})
            write(root / "key.json", {"sha256": sha(root / "blind.json")})
            write(root / "digests.json", {"blind.json": sha(root / "blind.json")})
            verify(root)
            write(root / "blind.json", {"quality": "identical"})
            with self.assertRaises(ValueError):
                verify(root)


class Coverage(unittest.TestCase):
    def results(self):
        rows = []
        for p in ["win", "linux", "deb", "mac"]:
            rows.append(
                dict(
                    platform=p,
                    stage="pilot",
                    variant="base",
                    ref="base",
                    fixture="abc",
                    limits={"graph": {"exact": True}},
                    durations=[1200] * 2,
                    quality="identical",
                    repeatable=True,
                )
            )
            for v, pipe, pack in [("a", 0.12, 0.01), ("b", 0.01, 0.12)]:
                for k in range(3):
                    rows.append(
                        dict(
                            platform=p,
                            cpu="test",
                            stage="survey" if not k else "confirm",
                            variant=v,
                            ref="base",
                            gain={"pipeline_s": pipe, "to_package_s": pack},
                            quality="identical",
                            order="ABBA",
                        )
                    )
        return rows

    def test_validate_in_complete_sets_across_platforms(self):
        from campaign import schedule

        jobs, _ = schedule("validate", self.results(), 2204)
        self.assertEqual(len(jobs), 12)
        self.assertEqual({j["platform"] for j in jobs}, {"win", "linux", "deb", "mac"})
        self.assertEqual({j["variant"] for j in jobs}, {"a"})

    def test_unconfirmed_slowdown_skips_validation(self):
        from campaign import schedule

        rows = self.results()
        rows[2]["gain"]["pipeline_s"] = -0.025
        jobs, _ = schedule("validate", rows, 8200)
        self.assertFalse(any(j["platform"] == "win" and j["variant"] == "a" for j in jobs))

    def test_missing_pilot_retries_once(self):
        from campaign import schedule

        rows = [r for r in self.results() if r["platform"] != "mac"]
        jobs, _ = schedule("survey", rows, 8000)
        self.assertEqual([j["order"] for j in jobs if j["platform"] == "mac"], ["AA"])
        jobs, _ = schedule("refine", rows, 8000)
        self.assertFalse(any(j["platform"] == "mac" for j in jobs))

    def test_refuse_history_from_prior_attempt(self):
        from unittest.mock import patch

        from campaign import reduce
        from measurements import write

        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict("os.environ", {"BENCH_SHA": "same", "GITHUB_RUN_ATTEMPT": "2"}),
        ):
            src = Path(d) / "sources"
            write(src / "plan.json", dict(attempt="1", jobs=[], deferred=[]))
            with self.assertRaises(ValueError):
                reduce("survey", src, Path(d) / "report")


class Restart(unittest.TestCase):
    def test_prior_run_is_charged_without_importing_results(self):
        from unittest.mock import patch

        from campaign import reduce
        from measurements import read

        with (
            tempfile.TemporaryDirectory() as d,
            patch("campaign.SPEC", dict(budget_min=10000, previous_runs={"test": 235}, job_min=300, hard_min=330)),
        ):
            reduce("pilot", Path(d) / "empty", Path(d) / "plan")
            p = read(Path(d) / "plan/plan.json")
            self.assertEqual(p["spent"], 235)
            self.assertEqual(p["remaining"], 9695)


class Report(unittest.TestCase):
    def test_surface_pose_changes_within_spread(self):
        with tempfile.TemporaryDirectory() as d:
            row = dict(
                id="aa",
                cpu="M2",
                platform="mac",
                group="E00",
                stage="pilot",
                ref="base",
                variant="base",
                quality="identical",
                pairs=[dict(delta={"graph": dict(max_mm=0.00027, max_deg=0.000033, exact=False)})],
            )
            render([row], [], Path(d))
            result = (Path(d) / "summary.md").read_text()
            self.assertIn("within A/A", result)
            self.assertIn("0.00027", result)
            self.assertIn("3.3e-05", result)


class OfflineEvidence(unittest.TestCase):
    def test_roundoff_report_keeps_every_nonangular_value_strict(self):
        from replay import angular_roundoff

        expected = {"quality": "changed", "delta": [{"max_deg": 0.0, "max_mm": 0.0, "quantiles": {"deg": [1.0]}}]}
        computed = {
            "quality": "changed",
            "delta": [{"max_deg": 1e-14, "max_mm": 0.0, "quantiles": {"deg": [1.0 + 1e-15]}}],
        }
        self.assertEqual(angular_roundoff(expected, computed), 1e-14)
        with self.assertRaises(ValueError):
            angular_roundoff(expected, dict(computed, quality="identical"))
        for field, value in (("max_deg", 1e-7), ("max_mm", 1e-16)):
            with self.assertRaises(ValueError):
                angular_roundoff(expected, dict(computed, delta=[dict(computed["delta"][0], **{field: value})]))


class Retest(unittest.TestCase):
    def test_scoped_retest_keeps_only_requested_recipes_and_cases(self):
        from unittest.mock import patch

        from campaign import SPEC, next_wave

        with (
            patch.dict("os.environ", {"BENCH_RETEST": "true"}),
            patch.dict(SPEC, retest=["win:ninja", "linux:lld-exe", "win:strict-cxx"]),
        ):
            self.assertEqual([j["platform"] for j in next_wave("pilot", [])], ["win", "linux"])
            rows = [dict(stage="pilot", platform=p) for p in ["win", "linux"]]
            self.assertEqual([j["variant"] for j in next_wave("survey", rows)], ["ninja", "lld-exe", "strict-cxx"])
            rows.extend(dict(r, stage="survey", quality="error", gain={}) for r in list(next_wave("survey", rows)))
            self.assertEqual(list(next_wave("refine", rows)), [])

    def test_unknown_scope_stops_before_pilot(self):
        from unittest.mock import patch

        from campaign import SPEC, next_wave

        with patch.dict("os.environ", {"BENCH_RETEST": "true"}), patch.dict(SPEC, retest=["mac:avx2"]):
            with self.assertRaises(ValueError):
                list(next_wave("pilot", []))


class ExploratoryValidation(unittest.TestCase):
    def test_validation_does_not_count_as_confirmation(self):
        from unittest.mock import patch

        from campaign import SPEC, next_wave

        with (
            patch.dict("os.environ", {"BENCH_RETEST": "true"}),
            patch.dict(SPEC, retest=["linux:clang"], extra_validation=["linux:clang"]),
        ):
            trial = dict(
                platform="linux",
                cpu="EPYC",
                ref="base",
                variant="clang",
                stage="survey",
                quality="identical",
                gain={"pipeline_s": 0.09},
                order="ABBA",
            )
            jobs = list(next_wave("validate", [trial]))
            self.assertEqual({j["dataset"] for j in jobs}, set(SPEC["holdouts"]))
            self.assertFalse(choose([trial] + [dict(trial, stage="validate", dataset=j["dataset"]) for j in jobs]))
            self.assertFalse(list(next_wave("validate", [dict(trial, quality="changed")])))

    def test_retest_keeps_validation_budget(self):
        from unittest.mock import patch

        from campaign import SPEC, schedule

        with (
            patch.dict("os.environ", {"BENCH_RETEST": "true"}),
            patch.dict(SPEC, retest=["linux:clang", "linux:lld-exe"], extra_validation=["linux:clang"]),
        ):
            pilot = dict(
                stage="pilot",
                platform="linux",
                limits={"graph": {"exact": True}},
                durations=[1200] * 2,
                fixture="abc",
                quality="identical",
                repeatable=True,
            )
            jobs, _ = schedule("survey", [pilot], 700)
            self.assertEqual([j["variant"] for j in jobs], ["clang"])
