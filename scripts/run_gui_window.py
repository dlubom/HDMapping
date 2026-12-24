"""Drive one isolated X11 window on a private Xvfb display and diagnose lost progress."""

import argparse
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import time

from PIL import Image
from Xlib import X, XK, display, protocol
from Xlib.ext import res, xtest

from run_gui_sanitizers import evaluate, sample, sanitizer_options


IDLE = 1.5
TITLE = "Window control"


def owner(server, window):
    ids = server.res_query_client_ids([{"client": window.id, "mask": res.LocalClientPIDMask}]).ids
    return ids[0].value[0] if ids else None


def screenshot(root, path):
    size = root.get_geometry()
    raw = root.get_image(0, 0, size.width, size.height, X.ZPixmap, 0xFFFFFFFF)
    Image.frombytes("RGB", (size.width, size.height), raw.data, "raw", "BGRX").save(path)


def stacks(pid, directory):
    proc = Path("/proc") / str(pid)
    tids = sorted(int(p.name) for p in (proc / "task").iterdir())
    (directory / "status").write_bytes((proc / "status").read_bytes())
    for tid in tids:
        (directory / f"stat-{tid}").write_bytes((proc / "task" / str(tid) / "stat").read_bytes())
    with (directory / "stacks.txt").open("xb") as log:
        subprocess.run(
            [
                "gdb",
                "-nx",
                "-batch",
                "-iex",
                "set debuginfod enabled off",
                "-p",
                str(pid),
                "-ex",
                "thread apply all bt",
                "-ex",
                "detach",
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=15,
            check=True,
        )
    trace = (directory / "stacks.txt").read_text()
    frames = re.findall(r"^Thread \d+ .*?\(LWP (\d+)\).*?:\n#0 ", trace, re.M)
    if sorted(map(int, frames)) != tids or "gui_window_probe.cpp:" not in trace:
        raise RuntimeError("incomplete thread dump")
    return tids


def capture(server, child, directory, record, measure):
    for number in (1, 2):
        path = directory / f"snapshot-{number}"
        path.mkdir()
        measure()
        focus = server.get_input_focus().focus
        record("snapshot", number=number, focus=getattr(focus, "id", focus))
        screenshot(server.screen().root, path / "screen.png")
        tids = stacks(child.pid, path)
        record("detached", number=number, tids=tids)
        if number == 1:
            time.sleep(0.6)


def drive(server, child, directory, mode, record, measure):
    root = server.screen().root
    raw = directory / "logs" / "stdout"
    seen = []
    failures = []

    def observe():
        measure()
        lines = raw.read_text().splitlines(keepends=True)
        for line in lines[len(seen) :]:
            if line.endswith("\n"):
                seen.append(line.rstrip())
                record("observed", line=seen[-1])
        if child.poll() is not None:
            raise RuntimeError("unexpected exit")

    def wait_for(line):
        deadline = time.monotonic() + 5
        while line not in seen:
            observe()
            if time.monotonic() > deadline:
                raise TimeoutError(line)
            time.sleep(0.025)

    # A same-title window belonging to the driver must never receive the test input.
    other = root.create_window(10, 10, 100, 100, 0, X.CopyFromParent)
    other.set_wm_name(TITLE)
    other.map()
    deadline = time.monotonic() + 5
    while True:
        observe()
        windows = [
            w
            for w in root.query_tree().children
            if w.get_attributes().map_state == X.IsViewable and w.get_wm_name() == TITLE
        ]
        targets = [w for w in windows if owner(server, w) == child.pid]
        if len(targets) == 1 and other in windows:
            break
        if time.monotonic() > deadline:
            raise TimeoutError("no unique mapped process window")
        time.sleep(0.025)
    window = targets[0]
    geometry = window.get_geometry()
    record(
        "matched",
        xid=window.id,
        pid=owner(server, window),
        width=geometry.width,
        height=geometry.height,
        decoy=other.id,
        decoy_pid=owner(server, other),
    )
    wait_for(f"exposed {window.id}")
    window.set_input_focus(X.RevertToParent, X.CurrentTime)
    server.sync()
    wait_for("focus in")

    def focused():
        focus = server.get_input_focus().focus
        if focus != window or owner(server, window) != child.pid:
            record("focus lost", actual=getattr(focus, "id", focus), expected=window.id)
            return False
        return True

    def ping():
        if not focused():
            raise RuntimeError("refusing key without focus")
        key = server.keysym_to_keycode(XK.XK_p)
        xtest.fake_input(server, X.KeyPress, key)
        xtest.fake_input(server, X.KeyRelease, key)
        server.sync()
        record("XTest P", focus=window.id, keycode=key)

    if not focused():
        raise RuntimeError("failed to acquire initial focus")
    if mode == "focus":
        other.set_input_focus(X.RevertToParent, X.CurrentTime)
        server.sync()
    if not focused():
        failures.append("FOCUS_LOST")
        screenshot(root, directory / "focus.png")
        window.set_input_focus(X.RevertToParent, X.CurrentTime)
        server.sync()
        if not focused():
            raise RuntimeError("failed to restore focus")
        record("refocused", xid=window.id)
    ping()
    wait_for("pong 1")
    point = root.translate_coords(window, 80, 45)
    xtest.fake_input(server, X.MotionNotify, x=point.x, y=point.y)
    server.sync()
    if not focused() or root.query_pointer().child != window:
        raise RuntimeError("refusing click outside target")
    xtest.fake_input(server, X.ButtonPress, 1)
    xtest.fake_input(server, X.ButtonRelease, 1)
    server.sync()
    record("XTest click", focus=window.id, x=point.x, y=point.y)
    wait_for("started")
    ping()
    start = last = time.monotonic()
    step = 0
    while True:
        observe()
        if not focused():
            raise RuntimeError("focus lost during operation")
        now = time.monotonic()
        progress = [line for line in seen if line.startswith("progress ")]
        if len(progress) > step:
            if len(progress) > 10 or progress != [f"progress {i + 1}" for i in range(len(progress))]:
                raise RuntimeError("invalid progress sequence")
            step = len(progress)
            last = now
        if "done" in seen and "pong 2" in seen:
            record("completed", seconds=now - start, steps=step)
            if step != 10 or now - start <= IDLE:
                failures.append("INVALID_PROGRESS")
            break
        if now - last >= IDLE:
            reason = "NO_RESPONSE" if "pong 2" not in seen else "NO_PROGRESS"
            failures.append(reason)
            record(reason, seconds=now - start, idle=now - last, steps=step)
            capture(server, child, directory, record, measure)
            observe()
            record("before release", focused=focused(), replies=seen.count("pong 2"))
            child.stdin.close()
            wait_for("done")
            wait_for("pong 2")
            break
        time.sleep(0.05)

    delete = server.intern_atom("WM_DELETE_WINDOW")
    if delete not in window.get_wm_protocols():
        raise RuntimeError("window does not advertise normal close")
    record("WM_DELETE_WINDOW", xid=window.id)
    window.send_event(
        protocol.event.ClientMessage(
            window=window, client_type=server.intern_atom("WM_PROTOCOLS"), data=(32, [delete, X.CurrentTime, 0, 0, 0])
        )
    )
    server.sync()
    child.wait(timeout=10)
    if not raw.read_text().endswith("closed\n") or window in root.query_tree().children:
        failures.append("CLOSE_UNCONFIRMED")
    else:
        record("closed", xid=window.id)
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("probe", type=Path)
    parser.add_argument("mode", choices=["slow", "stall", "focus"])
    args = parser.parse_args()
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    logs = directory / "logs"
    logs.mkdir()
    options = sanitizer_options(logs / "sanitizer")
    command = [str(args.probe.resolve()), "stall" if args.mode == "stall" else "slow"]
    server = display.Display()
    start = time.monotonic()
    with (
        (logs / "stdout").open("xb") as out,
        (logs / "stderr").open("xb") as err,
        (directory / "events.jsonl").open("x", buffering=1) as events,
        (directory / "resources.csv").open("x", buffering=1) as resources,
    ):
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err, env={**os.environ, **options})
        writer = csv.writer(resources)
        writer.writerow(["seconds", "rss_kib", "threads", "fds"])

        def record(event, **details):
            print(json.dumps(dict(t=time.monotonic() - start, event=event, **details)), file=events)

        def measure():
            values = sample(child.pid)
            if values:
                writer.writerow([time.monotonic() - start, *values])

        record("spawn", pid=child.pid, display=os.environ["DISPLAY"], idle_limit=IDLE)
        try:
            failures = drive(server, child, directory, args.mode, record, measure)
        except Exception as error:
            failures = [f"DRIVER: {error!r}"]
            record("driver error", message=str(error))
            if (
                isinstance(error, (TimeoutError, subprocess.TimeoutExpired))
                and child.poll() is None
                and not (directory / "snapshot-1").exists()
            ):
                try:
                    capture(server, child, directory, record, measure)
                except Exception as capture_error:
                    record("capture failed", message=str(capture_error))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
                record("killed")
            child.stdin.close()
            server.close()
        record("exit", code=child.returncode)
    sanitizer = evaluate(logs, child.pid, child.returncode)
    result = dict(
        command=command,
        mode=args.mode,
        options=options,
        pid=child.pid,
        returncode=child.returncode,
        seconds=time.monotonic() - start,
        sanitizer=sanitizer,
        failures=failures,
        status="FAIL" if failures or sanitizer["status"] != "PASS" else "PASS",
    )
    (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
