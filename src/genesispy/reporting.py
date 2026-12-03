"""Genesis2py reporting helpers and error hierarchy.

Ported from Genesis2/PythonLibs/Genesis2/ErrorHandlers.py and the
``error`` / ``warning`` helpers from Manager.pm.

The :func:`info`, :func:`warning`, and :func:`error` helpers write
cyan / yellow / red severity tags to stderr. Each write colors its tag
only when the current ``sys.stderr`` is a terminal, ``NO_COLOR`` is not
set and colorama can be imported. No stream is replaced. Every message
is also teed through :func:`_log` to the path set via
:func:`set_log_file`, without color.
"""

from __future__ import annotations

import atexit
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

try:
    import colorama
    from colorama import Fore, Style

    _RED = Fore.RED
    _YELLOW = Fore.YELLOW
    _CYAN = Fore.CYAN
    _RESET = Style.RESET_ALL
except ImportError:
    colorama = None
    _RED = _YELLOW = _CYAN = _RESET = ""


def fix_console() -> None:
    """Let the Windows console show color codes. Does nothing elsewhere or without colorama."""
    fix = getattr(colorama, "just_fix_windows_console", None)
    if fix is not None:
        fix()


def _tag(code: str, name: str) -> str:
    """``name:``, wrapped in ``code`` and a reset when the current stderr may show color."""
    if not code or "NO_COLOR" in os.environ:
        return f"{name}:"
    try:
        tty = sys.stderr.isatty()
    except (AttributeError, ValueError):
        tty = False
    return f"{code}{name}:{_RESET}" if tty else f"{name}:"


_LOG_FH = None
_LOG_PATH: Optional[str] = None
_ATEXIT_REGISTERED = False


def _close_log_at_exit() -> None:
    global _LOG_FH
    if _LOG_FH is not None:
        try:
            _LOG_FH.flush()
            _LOG_FH.close()
        except Exception:  # noqa: BLE001 -- shutdown: a failing log must not mask the run
            pass
        _LOG_FH = None


def set_log_file(path: Optional[str]) -> None:
    """Tee error/warning messages to ``path`` (in addition to stderr).

    Pass ``None`` to disable. A regular file already at ``path`` is removed, so the log never
    holds an earlier run's messages. The file is created on the first message, so a clean run
    leaves no log. An atexit hook flushes the active log on shutdown.
    """
    global _LOG_FH, _LOG_PATH, _ATEXIT_REGISTERED
    if _LOG_FH is not None:
        try:
            _LOG_FH.close()
        except Exception:  # noqa: BLE001 -- the tee is best-effort; stderr still has the text
            pass
        _LOG_FH = None
    _LOG_PATH = path
    if path and Path(path).is_file():
        try:
            Path(path).unlink()
        except OSError:
            pass
    if path and not _ATEXIT_REGISTERED:
        atexit.register(_close_log_at_exit)
        _ATEXIT_REGISTERED = True


def _log(msg: str) -> None:
    global _LOG_FH, _LOG_PATH
    if _LOG_FH is None and _LOG_PATH:
        try:
            _LOG_FH = open(_LOG_PATH, "w", encoding="utf-8")
        except Exception:  # noqa: BLE001 -- unopenable log: stderr still has the text
            # Disable the tee silently; error()/warning() already wrote stderr.
            _LOG_PATH = None
            return
    if _LOG_FH is not None:
        try:
            _LOG_FH.write(msg)
            _LOG_FH.flush()
        except Exception:  # noqa: BLE001 -- the tee is best-effort
            pass


class GenesisPyError(Exception):
    """Base class for genesispy exceptions.

    Optionally carries a ``location`` (e.g. file:line) appended to the
    message at format time. Subclasses set a stable ``code`` class
    attribute so tests can assert on identity rather than prose.
    """

    code: str = "genesispy_error"

    def __init__(self, msg: str = "", location: Optional[str] = None) -> None:
        self.msg = msg
        self.location = location
        super().__init__(self._format())

    def _format(self) -> str:
        if self.location:
            return f"{self.msg} (at {self.location})"
        return self.msg

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self._format()


class ParseError(GenesisPyError):
    """Raised for source/template parsing errors."""

    code = "parse_error"


class ConfigError(GenesisPyError):
    """Raised for configuration handling errors."""

    code = "config_error"


class ParameterError(GenesisPyError):
    """Raised for invalid module parameters."""

    code = "parameter_error"


class ElaborationError(GenesisPyError):
    """Raised for errors during hierarchy elaboration."""

    code = "elaboration_error"


class UnusedError(GenesisPyError):
    """Raised when a --strict-unused kind has unused items; exit status 3.

    Carries one note (``__notes__``) per strict unused item.
    ``items`` holds every reported ``(level, msg)`` in report order, level
    ``"error"`` or ``"warning"``.
    """

    code = "unused"
    items: Sequence[tuple[str, str]] = ()


def error(
    msg: str, *, fatal: bool = True, cls: type = GenesisPyError
) -> None:
    """Raise ``cls(msg)`` and print nothing, or with ``fatal=False`` print and return.

    The top level that catches a fatal error prints it with ``fatal=False``.
    Pass a subclass (``ParseError``, ``ConfigError`` ...) to preserve ``e.code``
    discrimination at the call site.
    """
    if fatal:
        raise cls(msg)
    sys.stderr.write(f"{_tag(_RED, 'error')} {msg}\n")
    sys.stderr.flush()
    _log(f"error: {msg}\n")


def warning(msg: str) -> None:
    """Report a warning to stderr; the ``warning:`` tag is yellow."""
    sys.stderr.write(f"{_tag(_YELLOW, 'warning')} {msg}\n")
    sys.stderr.flush()
    _log(f"warning: {msg}\n")


def write_traceback(text: str) -> None:
    """Write ``text`` unchanged to stderr and to the log."""
    sys.stderr.write(text)
    sys.stderr.flush()
    _log(text)


def info(msg: str) -> None:
    """Report an informational message to stderr; the ``info:`` tag is cyan."""
    sys.stderr.write(f"{_tag(_CYAN, 'info')} {msg}\n")
    sys.stderr.flush()
    _log(f"info: {msg}\n")
