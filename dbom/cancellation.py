
"""Shared cancellation mechanism for DBOM startup operations."""

import threading


class StartupCancelled(Exception):
    """Raised when DBOM startup is interrupted."""


_cancel_event = threading.Event()


def request_cancel():
    """Request cancellation of the current startup operation."""
    _cancel_event.set()


def is_cancelled():
    """Return whether cancellation has been requested."""
    return _cancel_event.is_set()


def raise_if_cancelled():
    """Raise StartupCancelled if cancellation has been requested."""
    if is_cancelled():
        raise StartupCancelled("DBOM startup was cancelled.")


def wait_or_cancel(timeout):
    """
    Wait for the specified interval.

    Returns True if cancellation was requested, False if the interval elapsed.
    """
    return _cancel_event.wait(timeout)


def reset_cancellation():
    """Reset cancellation state before a new startup run."""
    _cancel_event.clear()
