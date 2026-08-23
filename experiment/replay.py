"""Offline replay guard: measured B/F runs and repeats read only the
bundle while networking is banned at the socket level."""

from __future__ import annotations

import socket
from contextlib import contextmanager


class NetworkBanned(RuntimeError):
    pass


_REAL_SOCKET = socket.socket
_REAL_CREATE_CONNECTION = socket.create_connection
_REAL_GETADDRINFO = socket.getaddrinfo


def _banned(*_args, **_kwargs):
    raise NetworkBanned("network access is banned during offline replay")


@contextmanager
def network_ban():
    """Ban all new sockets (TCP/UDP/DNS) inside the context."""
    socket.socket = _banned          # type: ignore[assignment]
    socket.create_connection = _banned  # type: ignore[assignment]
    socket.getaddrinfo = _banned     # type: ignore[assignment]
    try:
        yield
    finally:
        socket.socket = _REAL_SOCKET
        socket.create_connection = _REAL_CREATE_CONNECTION
        socket.getaddrinfo = _REAL_GETADDRINFO
