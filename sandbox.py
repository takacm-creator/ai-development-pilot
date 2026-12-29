"""Rootless Docker runner for small Python pilot snapshots. No host mounts."""

import json
import re
import subprocess
import threading
import uuid
from pathlib import Path

DOCKER = ["docker", "--context", "rootless"]
SECONDS = 45
OUTPUT = 1_000_000
STOPPED = 124  # The candidate hung or flooded its output.
BOOT = """import json, pathlib, sys, os
files=json.load(sys.stdin)
for name,source in files.items():
    pathlib.Path(name).write_text(source,encoding='utf-8')
os.execv(sys.executable,[sys.executable,'-IB',*sys.argv[1:]])
"""
# The build compiles every file and checks the module. It never runs candidate code.
SCREEN = Path(__file__).with_name("screen.py").read_text(encoding="utf-8")


class RunnerError(RuntimeError):
    """The runner failed, so the result says nothing about the candidate."""


def command(role, image, name):
    if not re.fullmatch(r"python@sha256:[0-9a-f]{64}", image) or not re.fullmatch(
        "pilot-[a-z0-9]+", name
    ):
        raise ValueError("Expected pinned Python image and pilot name")
    if role not in ("architect", "developer", "build", "tests", "qa", "e2e", "review"):
        raise ValueError("Not a supported stage")
    task = (
        ["-c", SCREEN]
        if role == "build"
        else ["-m", "unittest", "discover", "-s", ".", "-v"]
    )
    return DOCKER + [
        "run",
        "-i",
        "--rm",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65534:65534",
        "--cpus=1",
        "--memory=256m",
        "--pids-limit=32",
        "--log-driver=none",
        "--ulimit=fsize=1048576:1048576",
        "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=32m,mode=1777",
        "--workdir=/tmp",
        image,
        "python",
        "-IB",
        "-c",
        BOOT,
        *task,
    ]


def run(role, image, files):
    if not files or not all(
        re.fullmatch("[a-z][a-z0-9_]*[.]py", n) and isinstance(s, str)
        for n, s in files.items()
    ):
        raise ValueError("Expected flat Python sources")
    payload = json.dumps(files).encode()
    if len(payload) > 500000:
        raise ValueError("Oversized snapshot")
    name = "pilot-" + uuid.uuid4().hex
    args = command(role, image, name)
    ready()
    code, output = attached(args, payload, name)
    if code in (125, 126, 127):
        raise RunnerError(f"Docker could not run the job: exit {code}")
    return subprocess.CompletedProcess(args, code, output)


def remove(name):
    try:
        subprocess.run(
            DOCKER + ["rm", "-f", name],
            timeout=10,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return True


def ready():
    """Refuse to work with anything but rootless Docker."""
    try:
        info = subprocess.check_output(
            DOCKER + ["info", "--format", "{{json .SecurityOptions}}"], timeout=10
        )
        rootless = "name=rootless" in json.loads(info)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
        raise RunnerError("Docker is not available") from error
    if not rootless:
        raise RunnerError("Rootless Docker required")


def attached(args, payload, name, seconds=None):
    """Run with a wall clock and an output cap. Always remove an unfinished job."""
    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    expired = threading.Event()

    def expire():
        expired.set()
        proc.kill()

    def feed():
        try:
            with proc.stdin:
                proc.stdin.write(payload)
        except OSError:
            pass  # The job ended early; its exit code tells the story.

    timer = threading.Timer(seconds or SECONDS, expire)
    feeder = threading.Thread(target=feed, daemon=True)
    finished = False
    try:
        timer.start()
        feeder.start()
        output = proc.stdout.read(OUTPUT + 1)
        if len(output) <= OUTPUT:
            code = proc.wait()
            finished = not expired.is_set()
    finally:
        timer.cancel()
        if not finished:
            proc.kill()
            removed = remove(name)
        proc.wait()
        if feeder.is_alive():
            feeder.join()
        proc.stdout.close()
    if finished:
        return code, output
    if not removed:
        raise RunnerError(f"Could not remove container {name}")
    reason = b"time limit" if expired.is_set() else b"output limit"
    return STOPPED, output[:OUTPUT] + b"\nStopped: " + reason + b"\n"
