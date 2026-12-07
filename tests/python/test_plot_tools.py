import csv
import runpy
import sys
from math import pi
from pathlib import Path

import laspy
import matplotlib.pyplot as plt
import numpy as np
import pytest
from matplotlib.collections import EllipseCollection
from matplotlib.patches import Rectangle

from python_scripts import draw_histogram
from scripts import plot_session_uncertainty as uncertainty

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def headless_figures(monkeypatch):
    plt.switch_backend("Agg")
    monkeypatch.setattr(plt, "show", lambda: None)
    yield
    plt.close("all")


def test_weighted_histogram_and_gaussian():
    centers = np.array([-3.0, 1.0, 5.0])
    counts = np.array([1.0, 1.0, 2.0])
    assert draw_histogram.calculate_weighted_stats(centers, counts) == pytest.approx((2, np.sqrt(11)))
    assert draw_histogram.calculate_weighted_stats(centers, 0 * counts) == (0, 0)
    x = np.array([-1, 1, 3])
    np.testing.assert_array_equal(draw_histogram.gaussian_distribution(x, 1, 0), [0, 0, 0])
    height = 1 / np.sqrt(8 * pi)
    np.testing.assert_allclose(draw_histogram.gaussian_distribution(x, 1, 2), height * np.exp([-0.5, 0, -0.5]))


@pytest.mark.parametrize("symmetric, expected", [(False, (-2.3, 4.3)), (True, (-10.5, 10.5))])
def test_histogram_cli_files_bins_and_metric_units(tmp_path, monkeypatch, symmetric, expected):
    hist = tmp_path / "distances.csv"
    hist.write_text(" Class start ; Class end ;Value;\n-2;0;1;\n0;4;3;\n")
    output = tmp_path / "comparison.png"
    args = ["draw_histogram.py", str(hist), "-o", str(output), "--xlabel_cm", "cm", "--xlabel", "m"]
    if symmetric:
        extra = tmp_path / "second.csv"
        extra.write_text("Value;Class start;Class end\n5;-10;-9\n")
        args.insert(2, str(extra))
        args.append("--symmetric")
    monkeypatch.setattr(sys, "argv", args)
    draw_histogram.main()
    assert output.read_bytes().startswith(b"\x89PNG")
    assert output.with_suffix(".eps").read_bytes().startswith(b"%!PS-Adobe")
    axes = plt.gcf().axes
    assert len(axes) == (3 if symmetric else 2)
    assert axes[0].get_xlim() == pytest.approx(expected)
    assert axes[-1].get_xlim() == pytest.approx(np.asarray(expected) * 100)
    assert axes[-1].get_xlabel() == "cm"
    assert axes[-2].get_xlabel() == "m"
    bins = [bar for bar in axes[0].patches if isinstance(bar, Rectangle)]
    assert [(bar.get_x(), bar.get_width(), bar.get_height()) for bar in bins] == [(-2, 2, 1), (0, 4, 3)]
    x, y = np.asarray(axes[0].lines[0].get_xydata()).T
    mean, std = 1.25, np.sqrt(1.6875)
    np.testing.assert_allclose(y, 14 * np.exp(-0.5 * ((x - mean) / std) ** 2) / (std * np.sqrt(2 * pi)))


def test_histogram_cli_skips_unusable_inputs(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty.csv").write_text("Class start;Class end;Value\n")
    (tmp_path / "other.csv").write_text("other\n2\n")
    (tmp_path / "malformed.csv").write_text('Class start;Class end;Value\n"')
    monkeypatch.setattr(sys, "argv", ["hist", "empty.csv", "other.csv", "absent.csv", "malformed.csv"])
    draw_histogram.main()
    assert "No valid data found to plot." in capsys.readouterr().out
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize("single", [True, False])
def test_histogram_function_csv(tmp_path, monkeypatch, single):
    monkeypatch.chdir(tmp_path)
    script = ROOT / "python_scripts" / "plot-hist-func.py"
    hist = tmp_path / "trial.hist.csv"
    hist.write_text("x,count\n3,2\n" + ("" if single else "\n5,1"))
    func = tmp_path / "trial.func.csv"
    func.write_text("x,value\n0,0.5\n2,1.25")
    monkeypatch.setattr(sys, "argv", [str(script), str(hist), str(func)])
    runpy.run_path(str(script), run_name="__main__")
    assert (tmp_path / "trial.hist-trial.func.png").exists()
    ax = plt.gca()
    np.testing.assert_allclose(np.asarray(ax.lines[0].get_xydata()), [[0, 0.5], [2, 1.25]])
    bars = [p for p in ax.patches if isinstance(p, Rectangle)]
    assert [bar.get_width() for bar in bars] == ([0.75] if single else [1.5, 1.5])
    assert [bar.get_height() for bar in bars] == ([2] if single else [2, 1])


def test_histogram_function_cli_requires_two_nonempty_inputs(tmp_path, monkeypatch):
    script = ROOT / "python_scripts" / "plot-hist-func.py"
    monkeypatch.setattr(sys, "argv", [str(script)])
    with pytest.raises(SystemExit) as error:
        runpy.run_path(str(script), run_name="__main__")
    assert error.value.code == 1
    empty = tmp_path / "empty.csv"
    empty.touch()
    monkeypatch.setattr(sys, "argv", [str(script), str(empty), str(empty)])
    with pytest.raises(SystemExit, match="at least one sample"):
        runpy.run_path(str(script), run_name="__main__")


def test_rms_uses_first_windows_row_as_reference_and_merges_methods(tmp_path, monkeypatch):
    work = tmp_path / "scripts"
    work.mkdir()
    monkeypatch.chdir(work)
    dataset = tmp_path / "data" / "RESSO" / "experiment"
    dataset.mkdir(parents=True)
    (dataset / "result_win.csv").write_text("id_method;rms\n0;0.35\n1;0.04\n3;0.08\n")
    (dataset / "result_linux.csv").write_text("id_method;rms\n0;0.2\n2;0.09\n")
    runpy.run_path(str(ROOT / "python_scripts" / "plotRMS.py"), run_name="__main__")
    assert (dataset / "plot.eps").read_bytes().startswith(b"%!PS-Adobe")
    ax = plt.gca()
    np.testing.assert_allclose(np.asarray(ax.collections[0].get_offsets()), [[1, 0.04], [3, 0.08], [2, 0.09]])
    assert ax.get_yscale() == "log"
    assert np.all(ax.lines[0].get_ydata() == 0.35)


def run_trajectory(monkeypatch, title, path):
    inputs = iter([title, str(path)])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))
    runpy.run_path(str(ROOT / "trajectories_plot" / "trajectories_plot.py"), run_name="__main__")


def test_trajectory_accepts_csv_layouts_and_scaled_laz(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "track.CSV").write_text(
        "\n".join(
            [
                "",
                "ignored",
                "t,x,y,z,a,b,c,d",
                "0 1 11 0 0 0 0 0",
                "0,0,2,12,0,0,0,0,0",
                "0 3 13 " + "0 " * 10,
                "0,0,4,14," + ",".join(["0"] * 10),
            ]
        )
    )
    header = laspy.LasHeader()
    header.offsets = np.array([100, -500, 300])
    header.scales = np.array([0.01, 0.02, 0.01])
    data = laspy.LasData(header)
    data.x = [102.12, 103.22]
    data.y = [-510, -511.04]
    data.write(tmp_path / "scanner.laz")
    (tmp_path / "broken.laz").write_bytes(b"bad")
    run_trajectory(monkeypatch, "survey", "")
    assert (tmp_path / "trajectories_plot.png").is_file()
    ax = plt.gca()
    tracks = {line.get_label(): np.asarray(line.get_xydata()) for line in ax.lines}
    assert tracks.keys() == {"track.CSV", "scanner.laz"}
    np.testing.assert_allclose(tracks["track.CSV"], [[1, 11], [2, 12], [3, 13], [4, 14]])
    np.testing.assert_allclose(tracks["scanner.laz"], [[102.12, -510], [103.22, -511.04]])
    assert ax.get_title() == "survey"


def test_trajectory_missing_folder_and_no_data(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as failure:
        run_trajectory(monkeypatch, "", tmp_path / "absent")
    assert failure.value.code == 1
    (tmp_path / "bad.csv").write_text("wrong layout\n")
    run_trajectory(monkeypatch, "", tmp_path)
    assert "No data found to plot." in capsys.readouterr().out
    assert not (tmp_path / "trajectories_plot.png").exists()


def test_uncertainty_read_bad_cells_and_mirror_covariance(tmp_path):
    path = tmp_path / "input.csv"
    path.write_text("x,y,z\n1,broken,3\n2,4\n")
    cols = uncertainty.read_csv(path)
    np.testing.assert_equal(cols, {"x": [1.0, 2.0], "y": [np.nan, 4.0], "z": [3.0, np.nan]})
    assert uncertainty.covariance_matrices(cols, np) is None
    for i, a in enumerate(uncertainty.PARAMETERS):
        for j, b in enumerate(uncertainty.PARAMETERS[i:], i):
            cols[f"cov_{a}_{b}"] = [10 * i + j, 100 + 10 * i + j]
    matrix = uncertainty.covariance_matrices(cols, np)
    expected = [[10 * min(i, j) + max(i, j) for j in range(6)] for i in range(6)]
    np.testing.assert_array_equal(matrix, [expected, 100 + np.asarray(expected)])


@pytest.mark.parametrize("monte_carlo", [True, False])
def test_uncertainty_time_series_and_outputs(tmp_path, monkeypatch, monte_carlo):
    folder = tmp_path / "survey.v2"
    folder.mkdir()
    source = folder / "nodes.csv"
    cols = {
        "x": [0, 3, 6],
        "y": [1, 2, 3],
        "timestamp_lidar": [1e9, 2e9, 3e9] if monte_carlo else [5, 6, 7],
        "sigma_px": [0.003, 0.006, float("inf")],
        "sigma_py": [0.004, 0.008, 1],
        "sigma_pz": [0.012, 0.024, 0],
        "sigma_om": [pi / 4, pi / 6, pi / 3],
        "sigma_fi": [pi / 2] * 3,
        "sigma_ka": [pi] * 3,
    }
    if monte_carlo:
        cols.update(number_of_converged_runs=[5, 3, 0], number_of_runs=[5, 5, 5])
    else:
        cols.update({"sigma0(RMS)": [0.007, 0.008, 0.009], "number_of_correspondences": [30, 20, 0]})
    for i, a in enumerate(uncertainty.PARAMETERS):
        for j, b in enumerate(uncertainty.PARAMETERS[i:], i):
            cols[f"cov_{a}_{b}"] = [int(i == j)] * 3
    cols["cov_px_px"] = [4] * 3
    with source.open("w", newline="") as file:
        csv.writer(file).writerows([cols.keys(), *zip(*cols.values())])
    args = [
        "plot_session_uncertainty.py",
        str(source),
        "--output",
        str(folder / ("result.png" if monte_carlo else "result")),
    ]
    if monte_carlo:
        args += ["--log"]
    else:
        args += ["--ellipse-scale", "3", "--ellipse-step", "2"]
    monkeypatch.setattr(sys, "argv", args)
    uncertainty.main()
    for name in ("result.png", "result_time.png"):
        assert (folder / name).read_bytes().startswith(b"\x89PNG")
    top, time = [plt.figure(num) for num in plt.get_fignums()]
    ax = top.axes[0]
    np.testing.assert_allclose(np.asarray(ax.collections[0].get_offsets()), [[6, 3]])
    np.testing.assert_allclose(np.asarray(ax.collections[1].get_array()), [13, 26])
    position, attitude, extra = time.axes[:3]
    np.testing.assert_allclose(np.asarray(position.lines[0].get_xydata()), [[0, 3], [1, 6], [2, np.inf]])
    np.testing.assert_allclose(np.asarray(attitude.lines[0].get_ydata()), [45, 30, 60])
    ellipses = next(item for item in ax.collections if isinstance(item, EllipseCollection))
    # Covariance diag(4, 1) has 2 m and 1 m sigma axes. The automatic major half-axis is 1% of the 6 m extent.
    np.testing.assert_allclose(np.asarray(ellipses.get_widths()), 0.12 if monte_carlo else 12)
    np.testing.assert_allclose(np.asarray(ellipses.get_heights()), 0.06 if monte_carlo else 6)
    if monte_carlo:
        assert position.get_yscale() == "log"
        np.testing.assert_array_equal(extra.lines[0].get_ydata(), [5, 3, 0])
        np.testing.assert_array_equal(extra.lines[1].get_ydata(), [5, 5, 5])
    else:
        np.testing.assert_allclose(np.asarray(ellipses.get_offsets()), [[0, 1], [6, 3]])
        np.testing.assert_allclose(np.asarray(extra.lines[0].get_ydata()), [7, 8, 9])
        np.testing.assert_allclose(np.asarray(time.axes[3].lines[0].get_ydata()), [30, 20, 0])


def test_uncertainty_empty_file_reports_no_nodes(tmp_path, monkeypatch):
    source = tmp_path / "empty.csv"
    source.touch()
    monkeypatch.setattr(sys, "argv", ["plot_session_uncertainty.py", str(source)])
    with pytest.raises(SystemExit, match="no nodes"):
        uncertainty.main()
