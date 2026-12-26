"""Hands-on testing inside a locked-down container. Never falls back to the host."""
import os
import re
import shutil
import subprocess
import time
import uuid

from .source import rmtree


class SandboxUnavailable(Exception):
    pass


def runtime():
    """Name of a working container runtime, or None."""
    for name in ("docker", "podman"):
        if shutil.which(name):
            try:
                if subprocess.run([name, "info"], capture_output=True, timeout=15).returncode == 0:
                    return name
            except (OSError, subprocess.SubprocessError):
                continue
    return None


def command_line(engine, name, workdir, image, script, network, memory, cpus, user):
    """Container arguments: no capabilities, no privilege gain, bounded resources, no host environment."""
    return [engine, "run", "--rm", "--name", name, "--network", "bridge" if network else "none",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "512",
            "--memory", memory, "--memory-swap", memory, "--cpus", cpus, "--user", user,
            "--read-only", "--tmpfs", "/tmp:rw,exec,size=1g", "-e", "HOME=/work/.home", "-e", "CI=1",
            "-v", "%s:/work:rw" % workdir, "-w", "/work", image, "sh", "-c", script]


def _execute(engine, argv, name, timeout):
    started = time.monotonic()
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL)
        code, output = done.returncode, done.stdout + "\n" + done.stderr
    except subprocess.TimeoutExpired as exc:
        subprocess.run([engine, "kill", name], capture_output=True)
        partial = exc.stdout or b""
        code = 124
        output = (partial.decode("utf-8", "replace") if isinstance(partial, bytes) else partial) + "\n[timed out]"
    return code, output.strip(), round(time.monotonic() - started, 1)


def test(config, checkout, commit, image, setup, run, expect=""):
    """Copy the checkout, run `setup` with network, then `run` with none. Returns the record."""
    engine = runtime()
    if not engine:
        raise SandboxUnavailable("no running Docker or Podman was found, so nothing was executed")
    if not re.match(r"^[a-z0-9][\w./:@-]*$", image):
        raise ValueError("invalid image name")
    if expect:
        re.compile(expect)
    # The runtime pulls the image up front so the pull does not eat into the test's time limit.
    pull = subprocess.run([engine, "pull", "--quiet", image], capture_output=True, text=True, timeout=900)
    if pull.returncode:
        raise SandboxUnavailable("could not pull %s: %s" % (image, pull.stderr.strip()[-200:]))
    tag = "gemhound-" + uuid.uuid4().hex[:8]
    work = config.cache_dir / "sandbox" / tag
    shutil.copytree(checkout, work, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    (work / ".home").mkdir(exist_ok=True)
    user = "%d:%d" % (os.getuid(), os.getgid()) if hasattr(os, "getuid") and os.getuid() else "1000:1000"
    if hasattr(os, "getuid") and os.getuid() == 0:
        subprocess.run(["chown", "-R", user, str(work)], capture_output=True)
    limits = (config["sandbox_memory"], config["sandbox_cpus"], user)
    record = {"engine": engine, "image": image, "commit": commit, "setup": setup, "run": run, "expect": expect}
    try:
        if setup:
            argv = command_line(engine, tag, work, image, setup, True, *limits)
            code, output, seconds = _execute(engine, argv, tag, config["sandbox_timeout"])
            record["setup_result"] = {"exit": code, "seconds": seconds, "tail": output[-1500:]}
            if code:
                record["passed"], record["stage"] = False, "setup"
                return record
        argv = command_line(engine, tag, work, image, run, False, *limits)
        code, output, seconds = _execute(engine, argv, tag, config["sandbox_timeout"])
        matched = bool(re.search(expect, output)) if expect else None
        record["run_result"] = {"exit": code, "seconds": seconds, "matched": matched, "tail": output[-2500:]}
        record["passed"], record["stage"] = code == 0 and matched is not False, "run"
        return record
    finally:
        try:
            rmtree(work)
        except OSError:
            pass
