"""The SSH client: the ONLY module of the panel that opens an SSH connection (ARCHITECTURE.md §4; the network and
import guards allow ``asyncssh`` here and nowhere else). Only ``remote.services`` calls it, with a command it built
from ``remote.actions``; nothing here builds or changes a command.

Every connection:

- **pins the host key** before authentication: the server's Ed25519 host key must have exactly the pinned SHA256
  fingerprint (``validate_host_public_key``), else ``HostKeyRefused`` with the fingerprint it presented. No
  ``known_hosts`` file and no SSH config file is read, no host certificate is trusted;
- authenticates with the one private key it is given, nothing else: no agent, no password, no keyboard-interactive,
  no GSSAPI, no host-based login, no default key files;
- runs one command in one session with **no pty, no agent or X11 forwarding, no port forwarding, no environment**;
- writes ``stdin`` (deploy.sh's P10 frame for a deploy or a dry-run, up to about 1.07 MB; the signed features file;
  or nothing) and closes it. asyncssh queues the whole input on the channel at once, sends it as the SSH window
  allows and reads the output meanwhile, so a large frame never deadlocks on output; when the remote ends before
  reading all of it (deploy.sh with no release key pinned reads one line at most), the rest is dropped and the exit
  status and output still count, even when the channel closed before the first byte was written (``_feed``;
  tests/remote/test_transport_frame.py, over a real in-process SSH server);
- returns the exit status and the output lines (bounded), or ``lost`` when the session ended without an exit status;
- for a deploy only, also shows each piece of stdout to ``on_output`` as it arrives (``remote.live_steps``). That is a
  look on the side: the output is collected and returned exactly as without it, and its errors are dropped.

Nothing here logs a command's stdin, the private key or the output.
"""

from __future__ import annotations

import asyncio
import time
import warnings
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from core.security import constant_time_equals

with warnings.catch_warnings():  # asyncssh still names DSA types, which cryptography marks deprecated
    warnings.simplefilter("ignore")
    import asyncssh

HOST_KEY_ALGORITHMS = ["ssh-ed25519"]  # the pin is the server's Ed25519 host key (ssh_host_ed25519_key.pub)
CONNECT_TIMEOUT = 20
MAX_LINES = 5000
MAX_LINE = 4000  # of one output line; ``client-config`` alone asks for more (remote.services)


class HostKeyRefused(Exception):
    """The server's host key is not the pinned one. Refused during the key exchange, before authentication."""

    def __init__(self, presented: str):
        super().__init__("host key refused")
        self.presented = presented


class ConnectFailed(Exception):
    """No session: ``unreachable``, ``timeout``, ``auth_refused`` or ``bad_key``. Never carries the library's text."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Outcome:
    exit_status: int | None  # None: the session ended without one (lost)
    lines: list[str] = field(default_factory=list)  # stdout, one entry per line, bounded
    lost: bool = False
    duration_ms: int = 0


class _PinnedClient(asyncssh.SSHClient):
    def __init__(self, pinned: str):
        self.pinned = pinned
        self.presented = ""

    def validate_host_public_key(self, host, addr, port, key) -> bool:
        self.presented = key.get_fingerprint("sha256")
        return bool(self.pinned) and constant_time_equals(self.presented, self.pinned)


HEAD_LINES = 1000  # of a longer output: its first lines, then one marker line, then its LAST lines


def _lines(data: bytes | None, max_line: int = MAX_LINE) -> list[str]:
    """At most ``MAX_LINES`` lines of ``max_line`` characters. A longer output keeps its head AND its end: a tool's
    result line is its last line, and it must survive however much the tool printed before it."""
    text = (data or b"").decode("utf-8", errors="replace")
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        tail = MAX_LINES - HEAD_LINES - 1
        cut = len(lines) - HEAD_LINES - tail
        lines = [*lines[:HEAD_LINES], f"[{cut} lines cut by the panel]", *lines[-tail:]]
    return [line[:max_line] for line in lines]


def _options(client: _PinnedClient, username: str, key) -> dict:
    return {
        "username": username,
        "client_factory": lambda: client,
        "known_hosts": ([], [], []),  # trust nothing by default: validate_host_public_key decides (and is not None)
        "server_host_key_algs": HOST_KEY_ALGORITHMS,
        "config": [],  # no ~/.ssh/config
        "client_keys": [key],
        "agent_path": None,
        "agent_forwarding": False,
        "x11_forwarding": False,
        "password": None,
        "password_auth": False,
        "kbdint_auth": False,
        "gss_auth": False,
        "gss_kex": False,
        "host_based_auth": False,
        "public_key_auth": True,
        "connect_timeout": CONNECT_TIMEOUT,
        "login_timeout": CONNECT_TIMEOUT,
        "keepalive_interval": 30,
    }


def _key(private_key: bytes):
    try:
        return asyncssh.import_private_key(private_key)
    except Exception:  # never let the library's message (or the key) travel further
        raise ConnectFailed("bad_key") from None


async def _connect(address, port, username, key, pinned):
    client = _PinnedClient(pinned)
    try:
        return await asyncssh.connect(address, port, **_options(client, username, key))
    except asyncssh.HostKeyNotVerifiable:
        raise HostKeyRefused(client.presented) from None
    except asyncssh.PermissionDenied:
        raise ConnectFailed("auth_refused") from None
    except TimeoutError:
        raise ConnectFailed("timeout") from None
    except (OSError, asyncssh.Error):
        if client.presented and not constant_time_equals(client.presented, pinned or "-"):
            raise HostKeyRefused(client.presented) from None
        raise ConnectFailed("unreachable") from None


def _feed(process, stdin: bytes) -> None:
    """Queues ``stdin`` on the channel and closes it (EOF). asyncssh sends it as the window allows while the output is
    read. A remote that already ended (deploy.sh with no release key pinned may exit before reading the frame) has
    closed the channel: writing then raises BrokenPipeError, which is harmless here; its exit status and output are
    still the result (``asyncssh``'s own ``input=`` would lose them)."""
    try:
        if stdin:
            process.stdin.write(stdin)
        process.stdin.write_eof()
    except (BrokenPipeError, ConnectionResetError):
        pass


def _watch(process, on_output: Callable[[bytes], None]) -> None:
    """Shows ``on_output`` each piece of stdout after asyncssh has taken it into its own buffer, which ``process.wait``
    returns as ever. It must not wait for anything: it runs in the connection's event loop."""
    received = process.data_received

    def watched(data, datatype):
        received(data, datatype)
        if datatype is None:  # stdout; stderr has a type
            with suppress(Exception):
                on_output(data)

    process.data_received = watched


async def _run(
    address, port, username, key, pinned, command, stdin, timeout, on_output=None, max_line=MAX_LINE
) -> Outcome:
    started = time.monotonic()
    conn = await _connect(address, port, username, key, pinned)
    try:
        async with conn:
            process = await conn.create_process(command, request_pty=False, encoding=None, env={})
            if on_output is not None:
                with suppress(Exception):  # before stdin: deploy.sh reads its first line before it prints a step
                    _watch(process, on_output)
            _feed(process, stdin)
            result = await process.wait(check=False, timeout=timeout)
    except (asyncssh.Error, OSError, TimeoutError):
        return Outcome(None, [], True, int((time.monotonic() - started) * 1000))
    status = result.exit_status
    lost = status is None or status < 0  # -1: ended by a signal or without a status
    return Outcome(
        None if lost else status, _lines(result.stdout, max_line), lost, int((time.monotonic() - started) * 1000)
    )


def run(
    *, address: str, port: int, username: str, private_key: bytes, pinned: str, command: str, stdin: bytes, timeout,
    on_output: Callable[[bytes], None] | None = None, max_line: int = MAX_LINE,
) -> Outcome:  # fmt: skip
    """Runs ``command`` (built by remote.actions) once over one connection. Raises ``HostKeyRefused`` or
    ``ConnectFailed`` when no session opened; a session that breaks off is ``Outcome(lost=True)``."""
    key = _key(private_key)
    return asyncio.run(_run(address, port, username, key, pinned, command, stdin, timeout, on_output, max_line))


async def _login(address, port, username, key, pinned) -> bool:
    try:
        conn = await _connect(address, port, username, key, pinned)
    except ConnectFailed as exc:
        if exc.reason == "auth_refused":
            return True
        raise
    conn.close()
    await conn.wait_closed()
    return False


def login_refused(*, address: str, port: int, username: str, private_key: bytes, pinned: str) -> bool:
    """True when the pinned server refuses a login with this key (after ``harden`` or ``close`` removed the bootstrap
    key line). Opens no session and runs nothing: authentication only."""
    return asyncio.run(_login(address, port, username, _key(private_key), pinned))


async def _scan(address, port) -> str:
    client = _PinnedClient("")  # nothing is pinned: the key exchange stops at the host key, before any login
    options = {**_options(client, "root", None), "client_keys": [], "public_key_auth": False}
    try:
        conn = await asyncssh.connect(address, port, **options)
    except asyncssh.HostKeyNotVerifiable:
        if client.presented:
            return client.presented
        raise ConnectFailed("unreachable") from None
    except TimeoutError:
        raise ConnectFailed("timeout") from None
    except (OSError, asyncssh.Error):
        if client.presented:
            return client.presented
        raise ConnectFailed("unreachable") from None
    conn.close()  # never reached: an empty pin accepts no key
    await conn.wait_closed()
    raise ConnectFailed("unreachable")


def scan_host_key(*, address: str, port: int) -> str:
    """The SHA256 fingerprint of the Ed25519 host key the server presents (GAP 4, the first contact of "prepare a new
    server"). Nothing is pinned, so the key exchange is refused at the host key: no authentication is tried, no key is
    sent and nothing runs. ``ConnectFailed`` when no host key was presented."""
    return asyncio.run(_scan(address, port))
