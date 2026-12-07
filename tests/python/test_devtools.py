import os
import subprocess
import sys

import pytest

from scripts import run_check_clang_format as check
from scripts import run_clang_format as clang
from scripts import run_find_step1_cache as cache
from scripts import run_pull_submodules_changes as pull
from scripts import run_submodules_sync_update as sync


@pytest.fixture(autouse=True)
def isolated_git_config(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_formatter_passes_file_as_one_argument_and_propagates_error(tmp_path, monkeypatch):
    header = tmp_path / "nested folder" / "point.h"
    header.parent.mkdir()
    header.touch()
    (tmp_path / "notes.txt").touch()
    commands = []

    def fail(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 7)

    monkeypatch.setattr(clang, "FILE_LOCATIONS", [str(tmp_path)])
    monkeypatch.setattr(clang.subprocess, "run", fail)
    with pytest.raises(SystemExit) as exc:
        clang.main()
    assert exc.value.code == 7
    assert commands == [["clang-format", "-i", str(header)]]


def test_formatter_processes_each_supported_extension(tmp_path, monkeypatch):
    sources = []
    for extension in (".c", ".h", ".cpp", ".hpp", ".txt"):
        path = tmp_path / ("cloud" + extension)
        path.touch()
        if extension != ".txt":
            sources.append(str(path))
    formatted = []

    def format_file(path):
        formatted.append(path)
        return 0

    monkeypatch.setattr(clang, "format_file", format_file)
    monkeypatch.setattr(clang, "FILE_LOCATIONS", [str(tmp_path)])
    clang.main()
    assert sorted(formatted) == sorted(sources)


def test_format_check_detects_tracked_unicode_path_even_outside_repo(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init")
    header = repo / "core" / "wejście 1.h"
    header.parent.mkdir()
    header.touch()
    other = repo / "other.h"
    other.touch()
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Tester", "-c", "user.email=t@example.org", "commit", "-m", "initial")
    # Use a no-op formatter, so this test runs without a system clang installation.
    (repo / "run_clang_format.py").touch()
    monkeypatch.setattr(check, "PROJECT_DIRECTORY", str(repo))
    monkeypatch.setattr(check, "SCRIPT_DIR", str(repo))
    monkeypatch.setattr(check, "FILE_LOCATIONS", [str(header.parent)])
    monkeypatch.chdir(tmp_path)
    other.write_text("changed outside format roots")
    check.main()
    assert "passed" in capsys.readouterr().out
    header.write_text("changed")
    with pytest.raises(SystemExit) as exc:
        check.main()
    assert exc.value.code == 1
    assert str(header.relative_to(repo)) in capsys.readouterr().out


@pytest.mark.parametrize("fail_at", [None, 0, 1])
def test_submodule_sync_exit_status_and_commands(tmp_path, monkeypatch, fail_at):
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(sync, "REPO_ROOT", str(tmp_path))
    commands = []

    def run(args, cwd, **kwargs):
        assert cwd == str(tmp_path)
        commands.append(args)
        return subprocess.CompletedProcess(args, int(len(commands) - 1 == fail_at))

    monkeypatch.setattr(sync.subprocess, "run", run)
    if fail_at is None:
        sync.main()
    else:
        with pytest.raises(SystemExit) as exc:
            sync.main()
        assert exc.value.code == 1
    expected = [
        ["git", "submodule", "sync"],
        ["git", "submodule", "update", "--init", "--recursive"],
    ]
    assert commands == expected[: 1 if fail_at == 0 else 2]


def test_pull_submodule_uses_child_repo_and_pinned_branch(tmp_path, monkeypatch):
    remote = tmp_path / "origin"
    repo = tmp_path / "checkout"
    remote.mkdir()
    repo.mkdir()
    for path in [repo, remote]:
        git(path, "init", "-b", "main")
        git(path, "config", "user.email", "t@example.org")
        git(path, "config", "user.name", "Tester")
    (remote / "version").write_text("1")
    git(remote, "add", ".")
    git(remote, "commit", "-m", "initial")
    # Git leaves an empty directory for an uninitialized submodule in fresh checkouts.
    name = "3rdparty/lib"
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-b", "main", str(remote), name)
    git(repo, "commit", "-am", "initial")
    git(repo, "submodule", "deinit", "-f", "--", name)
    git(repo, "config", "-f", ".gitmodules", "submodule.outside.path", "3rdparty-other/lib")
    parent_commit = git(repo, "rev-parse", "HEAD")
    (remote / "version").write_text("2")
    git(remote, "commit", "-am", "update")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setattr(pull, "REPO_ROOT", str(repo))
    assert pull.get_submodules() == [(name, os.path.normpath(name))]
    assert pull.update_submodule(name, name) == (True, "main", True, "Changes pulled")
    assert (repo / name / "version").read_text() == "2"
    assert git(repo, "rev-parse", "HEAD") == parent_commit
    assert pull.update_submodule(name, name) == (True, "main", False, "Already up to date")
    child = repo / name
    git(child, "config", "user.email", "t@example.org")
    git(child, "config", "user.name", "Tester")
    (child / "local-only").touch()
    git(child, "add", ".")
    git(child, "commit", "-m", "local changes")
    child_commit = git(child, "rev-parse", "HEAD")
    (remote / "version").write_text("3")
    git(remote, "commit", "-am", "another update")
    assert pull.update_submodule(name, name) == (False, "main", False, "Pull failed")
    assert git(child, "rev-parse", "HEAD") == child_commit
    git(repo, "config", "-f", ".gitmodules", "--unset", f"submodule.{name}.branch")
    assert pull.update_submodule(name, name) == (False, None, False, "No branch configured")


def test_pull_reports_malformed_gitmodules(tmp_path, monkeypatch, capsys):
    git(tmp_path, "init")
    third_party = tmp_path / "3rdparty"
    third_party.mkdir()
    monkeypatch.setattr(pull, "REPO_ROOT", str(tmp_path))
    monkeypatch.setattr(pull, "SUBMODULES_ROOT", str(third_party))
    pull.main()
    assert "No submodules" in capsys.readouterr().out
    (tmp_path / ".gitmodules").write_text("[broken")
    with pytest.raises(SystemExit) as exc:
        pull.main()
    assert exc.value.code != 0


def test_cache_script_only_removes_regenerable_files(tmp_path, capsys, monkeypatch):
    eligible = tmp_path / "has raw data" / "cache"
    unsafe = tmp_path / "missing raw data" / "cache"
    skipped = tmp_path / ".git" / "cache"
    mixed = tmp_path / "mixed" / "cache"
    for folder in (eligible, unsafe, skipped, mixed):
        folder.mkdir(parents=True)
        (folder / "points.cache").write_bytes(b"cache")
    for folder in (eligible, skipped, mixed):
        (folder.parent / "lidar01.laz").touch()
    (unsafe.parent / "lidar02.laz").mkdir()
    (unsafe.parent / "reference.laz").touch()
    (mixed / "metadata.cache").mkdir()
    (mixed / "metadata.cache" / "keep.cache").touch()
    output = tmp_path / ("clear.bat" if os.name == "nt" else "clear.sh")
    monkeypatch.setattr(sys, "argv", ["cache", str(tmp_path), "-o", str(output)])
    cache.main()
    assert "3 cache folders, 2 listed" in capsys.readouterr().out
    assert all((folder / "points.cache").exists() for folder in (eligible, unsafe, mixed, skipped))
    # A user can review the generated script and run it after new files have arrived.
    (eligible / "notes.txt").touch()
    if os.name == "nt":
        subprocess.run(["cmd", "/d", "/c", str(output)], check=True)
    else:
        subprocess.run(["bash", str(output)], check=True)
    assert (eligible / "notes.txt").exists()
    assert (mixed / "metadata.cache" / "keep.cache").exists()
    assert all((folder / "points.cache").exists() for folder in (unsafe, skipped))
    assert all(not (folder / "points.cache").exists() for folder in (eligible, mixed))


@pytest.mark.parametrize(
    ("size", "description"), [(0, "0.0B"), (1023, "1023.0B"), (1024, "1.0K"), (3 * 1024**3, "3.0G")]
)
def test_cache_size_units(size, description):
    assert cache.human_size(size) == description


def test_sync_accepts_linked_worktree(tmp_path, monkeypatch):
    git(tmp_path, "init")
    git(tmp_path, "-c", "user.name=Tester", "-c", "user.email=t@example.org", "commit", "--allow-empty", "-m", "root")
    linked = tmp_path / "linked"
    git(tmp_path, "worktree", "add", "--detach", str(linked))
    assert (linked / ".git").is_file()
    monkeypatch.setattr(sync, "REPO_ROOT", str(linked))
    sync.main()


@pytest.mark.parametrize(
    ("failure", "message"), [(("format", 7), "run_clang_format.py failed"), (("git", 8), "git status failed")]
)
def test_format_check_propagates_child_status(monkeypatch, capsys, failure, message):
    def run(command):
        mode = "git" if command[0] == "git" else "format"
        return subprocess.CompletedProcess(command, failure[1] if mode == failure[0] else 0, stdout="", stderr="reason")

    monkeypatch.setattr(check, "FILE_LOCATIONS", [])
    monkeypatch.setattr(check, "run", run)
    with pytest.raises(SystemExit) as exc:
        check.main()
    assert exc.value.code == failure[1]
    diagnostic = capsys.readouterr().out
    assert message in diagnostic and "reason" in diagnostic


def test_cache_script_preserves_literal_path_in_comments(tmp_path, monkeypatch):
    folder = tmp_path / ("survey & notes" if os.name == "nt" else "two\nlines")
    only_copy = folder / "cache" / "only.cache"
    only_copy.parent.mkdir(parents=True)
    only_copy.touch()
    output = tmp_path / ("clear.bat" if os.name == "nt" else "clear.sh")
    monkeypatch.setattr(sys, "argv", ["cache", str(folder), "-o", str(output)])
    cache.main()
    interpreter = ["cmd", "/d", "/c"] if os.name == "nt" else ["bash"]
    result = subprocess.run([*interpreter, str(output)], capture_output=True, check=False)
    assert result.returncode == 0
    assert not result.stderr
    assert only_copy.exists()
