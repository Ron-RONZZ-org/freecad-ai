"""Workspace confinement for model-supplied code.

The MCP server can be reached over the network, so the code executed through
``execute_code``, ``execute_code_headless`` and ``run_macro`` is confined to
the workspace named by ``FREECAD_MCP_WORKSPACE_DIR``:

* the MCP server's registry does not offer those tools at all when no
  workspace is configured (:func:`apply_server_policy`);
* while confined code runs, a ``sys.addaudithook`` policy allows file writes
  only inside the workspace and refuses process spawning, sockets and ctypes
  (:func:`confine`);
* the headless children (the sandbox pre-check and ``execute_code_headless``)
  install the same policy via :func:`confine_from_env`, imported by their
  harnesses (see :func:`child_guard_import`).

The audit hook is in-process policy, not a kernel security boundary: code with
native-memory access could bypass it. On a host running the hardened unit
(``ProtectSystem=strict``, ``ReadWritePaths``, ``InaccessiblePaths``,
``NoNewPrivileges``) the kernel enforces the same rule. Both layers are meant
to be used together; see the README "Workspace confinement" section.
"""
from __future__ import annotations

import contextlib
import logging
import os
import sys
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

ENV_VAR = "FREECAD_MCP_WORKSPACE_DIR"
EXEC_TOOLS = ("execute_code", "execute_code_headless", "run_macro")

# The package parent directory, for the child processes' harnesses (they do
# not import freecad_ai themselves).
PKG_PARENT = str(Path(__file__).resolve().parents[2])

_local = threading.local()        # .stack: list of policy tuples (parent process)
_default_policy = None            # whole-process policy set by activate_from_env()
_hook_installed = False

_WRITE_OPEN_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_WRITE_MODE_CHARS = frozenset("wax+")

# Audit events that would let confined code act outside its filesystem view.
_BLOCKED_EVENTS = frozenset({
    "os.system",
    "os.exec",
    "os.spawn",
    "os.fork",
    "os.forkpty",
    "os.posix_spawn",
    "os.posix_spawnp",
    "os.kill",
    "os.killpg",
    "subprocess.Popen",
    "socket.connect",
    "socket.bind",
    "socket.sendto",
    "socket.sendmsg",
    "ctypes.dlopen",
    "ctypes.dlsym",
})

# Audit events whose path arguments must stay inside the workspace.
_PATH_EVENTS = frozenset({
    "os.remove",
    "os.rmdir",
    "os.mkdir",
    "os.rename",
    "os.replace",
    "os.link",
    "os.symlink",
    "os.chmod",
    "os.chown",
    "os.truncate",
    "os.utime",
})


class ConfinementError(PermissionError):
    """Confined code attempted an action outside the workspace."""


def workspace_root() -> Path | None:
    """The configured workspace, or ``None`` when the env var is unset.

    Raises ValueError when the variable is set to a missing path or a file:
    a misconfigured server must not fall back to unconfined execution.
    """
    raw = (os.environ.get(ENV_VAR) or "").strip()
    if not raw:
        return None
    try:
        resolved = Path(raw).expanduser().resolve(strict=True)
    except FileNotFoundError as error:
        raise ValueError(
            f"{ENV_VAR} points to a missing directory: {raw!r}") from error
    if not resolved.is_dir():
        raise ValueError(f"{ENV_VAR} is not a directory: {raw!r}")
    return resolved


def apply_server_policy(registry):
    """Drop the code-execution tools from an MCP server registry.

    A registry that exposes the tools without a configured workspace would
    serve arbitrary Python to anything that can reach the socket. With the
    variable set the tools stay registered and :func:`confine` applies at
    execution time. Returns the registry for chaining.
    """
    if workspace_root() is not None:
        logger.info("MCP code-execution tools confined to workspace %s",
                    workspace_root())
        return registry
    unregister = getattr(registry, "unregister", None)
    for name in EXEC_TOOLS:
        if callable(unregister):
            unregister(name)
        elif isinstance(getattr(registry, "_tools", None), dict):
            registry._tools.pop(name, None)
        else:
            logger.warning(
                "MCP registry %s cannot withhold %s: no unregister method",
                type(registry).__name__, name)
    logger.info(
        "MCP server: %s omitted because %s is not set "
        "(workspace confinement required for code-execution tools)",
        ", ".join(EXEC_TOOLS), ENV_VAR)
    return registry


# ── audit hook ──────────────────────────────────────────────────────────────

def _fspath(value):
    if isinstance(value, (str, bytes, os.PathLike)):
        return os.fspath(value)
    return None


def _inside(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _resolve(candidate) -> Path:
    text = candidate.decode(errors="surrogateescape") if isinstance(candidate, bytes) else candidate
    return Path(os.path.realpath(os.path.abspath(text)))


def _is_write_open(mode, flags) -> bool:
    if isinstance(mode, str) and any(ch in _WRITE_MODE_CHARS for ch in mode):
        return True
    if isinstance(flags, int) and flags & _WRITE_OPEN_FLAGS:
        return True
    return False


def _audit_hook(event, args):
    stack = getattr(_local, "stack", None)
    policy = stack[-1] if stack else _default_policy
    if policy is None:
        return
    roots, owner = policy
    if owner is not None and threading.get_ident() != owner:
        return

    if event == "open" and args:
        path = _fspath(args[0])
        if path is None:
            return
        mode = args[1] if len(args) > 1 else None
        flags = args[2] if len(args) > 2 else None
        if not _is_write_open(mode, flags):
            return
        target = _resolve(path)
        if not _inside(target, roots):
            raise ConfinementError(
                f"Confinement: writing {str(target)!r} is outside the "
                f"workspace {roots[0]}. Confined code may only write under "
                f"{roots[0]}.")
        return

    if event in _PATH_EVENTS:
        # Every path-like argument of a mutating call must stay in the
        # workspace: os.rename(src, dst) must have both ends inside.
        for value in args:
            path = _fspath(value)
            if path is None:
                continue
            target = _resolve(path)
            if not _inside(target, roots):
                raise ConfinementError(
                    f"Confinement: {event} on {str(target)!r} is outside the "
                    f"workspace {roots[0]}. Confined code may only modify "
                    f"files under {roots[0]}.")
        return

    if event in _BLOCKED_EVENTS:
        target = ""
        if args:
            first = args[0]
            if isinstance(first, (str, bytes, os.PathLike)):
                target = " " + repr(os.fspath(first))
        raise ConfinementError(
            f"Confinement: {event}{target} is not allowed for confined code "
            f"(workspace {roots[0]}): process spawning, network access and "
            f"ctypes are blocked.")


def _install_hook() -> None:
    global _hook_installed
    if _hook_installed:
        return
    sys.addaudithook(_audit_hook)
    _hook_installed = True


@contextlib.contextmanager
def confine():
    """Confine the current thread's file writes to the workspace, if set.

    A no-op when ``FREECAD_MCP_WORKSPACE_DIR`` is unset. While active the
    current directory is the workspace (relative paths resolve inside it).
    """
    workspace = workspace_root()
    if workspace is None:
        yield
        return
    _install_hook()
    stack = getattr(_local, "stack", None)
    if stack is None:
        stack = []
        _local.stack = stack
    previous_cwd = os.getcwd()
    stack.append(((workspace,), threading.get_ident()))
    try:
        os.chdir(workspace)
        yield
    finally:
        stack.pop()
        try:
            os.chdir(previous_cwd)
        except OSError:
            pass


# ── child processes (sandbox pre-check and execute_code_headless) ───────────

@contextlib.contextmanager
def confine_from_env():
    """Whole-process confinement around a block, for a dedicated child.

    Used by the child harnesses around the user-code exec only: the harness
    still has to write its result file afterwards. The policy applies to every
    thread while the block runs, so a thread started by the user code cannot
    step out of it.
    """
    workspace = workspace_root()
    if workspace is None:
        yield
        return
    global _default_policy
    _install_hook()
    previous = _default_policy
    previous_cwd = os.getcwd()
    _default_policy = ((workspace,), None)
    try:
        os.chdir(workspace)
        yield
    finally:
        try:
            os.chdir(previous_cwd)
        except OSError:
            pass
        _default_policy = previous


def child_guard_import() -> str:
    """Source the child harnesses run to get a ``_fcai_confine`` factory.

    When a workspace is configured the child imports
    :func:`confine_from_env`; without one it gets ``nullcontext``.
    """
    if (os.environ.get(ENV_VAR) or "").strip():
        return (
            "import sys as _fcai_sys\n"
            f"if {PKG_PARENT!r} not in _fcai_sys.path:\n"
            f"    _fcai_sys.path.insert(0, {PKG_PARENT!r})\n"
            "from freecad_ai.core.confinement import confine_from_env "
            "as _fcai_confine\n"
        )
    return "import contextlib as _fcai_ctl\n_fcai_confine = _fcai_ctl.nullcontext\n"
