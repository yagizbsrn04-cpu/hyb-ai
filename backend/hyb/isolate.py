"""Isolation for untrusted code and untrusted file parsing.

Two strengths:
* strict: bubblewrap namespaces (no network, private /tmp, read-only runtime, no host files) plus rlimits.
  Required for AI-generated code. There is no fallback.
* parser: bubblewrap when it works, otherwise a separate process with rlimits and a clean environment.
  Used for document parsers and ffmpeg, which run our code on untrusted data.
"""
import asyncio
import functools
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from .config import get_settings
from .errors import ToolError

log = structlog.get_logger()
SANDBOX_UID = 65534
MAX_OUTPUT = 2_000_000
PYTHON = os.path.abspath(sys.executable)


@dataclass
class Result:
    code: int
    out: bytes
    err: bytes
    timed_out: bool = False


def _bwrap_args(binds_ro: list[tuple[str, str]], binds_rw: list[tuple[str, str]]) -> list[str]:
    args = [shutil.which("bwrap") or "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--uid", str(SANDBOX_UID), "--gid", str(SANDBOX_UID), "--cap-drop", "ALL", "--hostname", "sandbox"]
    # Only the runtime is visible: no /home, /root, /etc secrets, /var or application data.
    for p in ("/usr", "/opt"):
        if Path(p).is_dir():
            args += ["--ro-bind", p, p]
    for p in ("/bin", "/sbin", "/lib", "/lib64"):
        if Path(p).is_symlink():
            args += ["--symlink", os.readlink(p), p]
        elif Path(p).is_dir():
            args += ["--ro-bind", p, p]
    for p in ("/etc/ld.so.cache", "/etc/alternatives", "/etc/fonts"):
        args += ["--ro-bind-try", p, p]
    args += ["--proc", "/proc", "--dev", "/dev", "--size", str(256 * 1024 * 1024), "--tmpfs", "/tmp",  # noqa: S108
             # Empty mount points, for hosts whose media tools add a sandbox of their own inside this one.
             "--dir", "/mnt", "--dir", "/run", "--dir", "/var"]
    for src, dst in binds_ro:
        args += ["--ro-bind", src, dst]
    for src, dst in binds_rw:
        args += ["--bind", src, dst]
    for k, v in _clean_env().items():
        args += ["--setenv", k, v]
    return args


def _clean_env() -> dict[str, str]:
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8", "MPLBACKEND": "Agg",  # noqa: S108
            "MPLCONFIGDIR": "/tmp", "OMP_THREAD_LIMIT": "2", "OPENBLAS_NUM_THREADS": "1"}  # noqa: S108


def _limits(seconds: int, memory_mb: int, nproc: int | None) -> None:
    mem = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if nproc:
        resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))


@functools.lru_cache
def strict_available() -> bool:
    """True when bubblewrap can really create the namespaces on this host."""
    if not shutil.which("bwrap"):
        return False
    try:
        r = subprocess.run([*_bwrap_args([], []), "/bin/sh", "-c", "exit 7"], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode != 7:
        log.warning("sandbox_unavailable", reason=r.stderr.decode(errors="replace")[:200])
    return r.returncode == 7


def _tasks_of(uid: int) -> int:
    """Threads currently owned by a uid. RLIMIT_NPROC counts all of them, not only the sandbox's."""
    total = 0
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if entry.stat().st_uid == uid:
                    total += len(os.listdir(entry / "task"))
            except OSError:
                continue
    return total


def _code_uid() -> int:
    # Root is exempt from RLIMIT_NPROC, so generated code always runs as an unprivileged host user.
    return SANDBOX_UID if os.getuid() == 0 else os.getuid()


@functools.lru_cache
def _code_sandbox_works() -> bool:
    if not strict_available():
        return False
    drop: dict[str, Any] = {"user": SANDBOX_UID, "group": SANDBOX_UID, "extra_groups": []} if os.getuid() == 0 else {}
    r = subprocess.run([*_bwrap_args(_runtime_binds(), []), PYTHON, "-I", "-c", "raise SystemExit(7)"],
                       capture_output=True, timeout=15, **drop)
    if r.returncode != 7:
        log.warning("code_sandbox_unavailable", reason=r.stderr.decode(errors="replace")[:200])
    return r.returncode == 7


def code_execution_enabled() -> bool:
    return get_settings().code_execution == "auto" and _code_sandbox_works()


async def _spawn(argv: list[str], *, seconds: int, memory_mb: int, env: dict[str, str] | None,
                 stdin: bytes | None, nproc: int | None = None, uid: int | None = None) -> Result:
    # Output goes to files so that a chatty process cannot fill our memory.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        drop: dict[str, Any] = {"user": uid, "group": uid, "extra_groups": []} if uid is not None and os.getuid() == 0 else {}
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, stdout=out, stderr=err,
            env=env, start_new_session=True,
            **drop,
            preexec_fn=functools.partial(_limits, seconds, memory_mb, nproc),
        )
        timed_out = False
        try:
            await asyncio.wait_for(proc.communicate(stdin), timeout=seconds + 5)
        except TimeoutError:
            timed_out = True
        finally:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.wait()
        if proc.returncode in (-signal.SIGXCPU, -signal.SIGKILL, 128 + signal.SIGXCPU, 128 + signal.SIGKILL):
            timed_out = True
        out.seek(0)
        err.seek(0)
        return Result(proc.returncode or 0, out.read(MAX_OUTPUT), err.read(20_000), timed_out)


async def run_media(argv: list[str], *, inputs: list[Path], workdir: Path | None = None,
                    seconds: int = 900, memory_mb: int = 4096) -> Result:
    """Run ffmpeg, ffprobe, tesseract or espeak on untrusted media. Paths keep their host names."""
    if strict_available():
        ro = [(str(p), str(p)) for p in inputs]
        rw = [(str(workdir), str(workdir))] if workdir else []
        if workdir:
            os.chmod(workdir, 0o777)  # noqa: S103 - private temporary directory, written by the sandbox user
        exe = shutil.which(argv[0])
        if not exe:
            raise ToolError(f"{argv[0]} is not installed on the server.", code="missing_dependency")
        return await _spawn([*_bwrap_args(ro, rw), exe, *argv[1:]], seconds=seconds, memory_mb=memory_mb,
                            env=None, stdin=None)
    if not shutil.which(argv[0]):
        raise ToolError(f"{argv[0]} is not installed on the server.", code="missing_dependency")
    return await _spawn(argv, seconds=seconds, memory_mb=memory_mb, env=_clean_env(), stdin=None)


def _python_binds() -> list[tuple[str, str]]:
    """Expose the interpreter, site-packages and this package when they live outside /usr and /opt."""
    paths = {os.path.abspath(sys.prefix), os.path.abspath(sys.base_prefix), str(Path(__file__).resolve().parent)}
    return [(p, p) for p in sorted(paths) if not p.startswith(("/usr", "/opt"))]


def _runtime_binds() -> list[tuple[str, str]]:
    package = str(Path(__file__).resolve().parent)
    return [b for b in _python_binds() if b[0] != package]


async def run_worker(func: str, args: dict[str, Any], *, files: list[Path], workdir: Path | None = None,
                     seconds: int = 300, memory_mb: int = 3072) -> Any:
    """Run a function from hyb.processing.isolated in a separate process and return its JSON result."""
    pkg_parent = str(Path(__file__).resolve().parent.parent)
    boot = f"import sys; sys.path.append({pkg_parent!r}); from hyb.processing.isolated import main; main()"
    cmd = [PYTHON, "-I", "-c", boot, func]
    payload = json.dumps(args).encode()
    if strict_available():
        ro = _python_binds() + [(str(f), str(f)) for f in files]
        rw = [(str(workdir), str(workdir))] if workdir else []
        if workdir:
            os.chmod(workdir, 0o777)  # noqa: S103
        res = await _spawn([*_bwrap_args(ro, rw), *cmd], seconds=seconds, memory_mb=memory_mb, env=None, stdin=payload)
    else:
        res = await _spawn(cmd, seconds=seconds, memory_mb=memory_mb, env=_clean_env(), stdin=payload)
    if res.timed_out:
        raise ToolError("Processing took too long and was stopped.", code="timeout")
    try:
        data = json.loads(res.out)
    except ValueError:
        log.warning("isolated_failed", func=func, code=res.code, stderr=res.err.decode(errors="replace")[-500:])
        raise ToolError("The file could not be processed. It may be damaged or need too much memory.",
                        code="processing_failed") from None
    if "error" in data:
        raise ToolError(data["error"], code="processing_failed")
    return data["ok"]


async def run_code(code: str, workdir: Path) -> Result:
    """Run AI-generated Python. Fails closed when the strict sandbox is unavailable."""
    if not code_execution_enabled():
        raise ToolError("Code execution is off because the secure sandbox is not available on this server.",
                        code="sandbox_unavailable")
    s = get_settings()
    script = workdir / "__main__.py"
    script.write_text(code, encoding="utf-8")
    os.chmod(workdir, 0o777)  # noqa: S103
    uid = _code_uid()
    argv = [*_bwrap_args(_runtime_binds(), [(str(workdir), "/work")]), "--chdir", "/work", PYTHON, "-I", "-c",
            "import sys, runpy; sys.path.insert(0, '/work'); runpy.run_path('/work/__main__.py', run_name='__main__')"]
    return await _spawn(argv, seconds=s.sandbox_seconds, memory_mb=s.sandbox_memory_mb, env=None, stdin=None,
                        nproc=_tasks_of(uid) + 48, uid=uid)
