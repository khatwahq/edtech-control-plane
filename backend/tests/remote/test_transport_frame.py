"""The transport with deploy.sh's P10 frame (platform docs/DEPLOY_SCRIPT.md "Stdin"; the platform's note (c), INBOX_CP
"Platform → CP 19:20"): the real ``remote.transport.run`` and the real asyncssh client against an asyncssh SSH server
started in this process on 127.0.0.1 (a random port; no other host, no container). The remote "deploy.sh" stand-ins:

- reads every byte and reports how many and their sha256 (a server with the release key pinned reads the whole frame);
- reads ONE line and exits (a server with no key pinned: deploy.sh reads the token line at most), so the rest of the
  frame meets a closed channel;
- exits without reading anything (a dry-run on such a server);
- writes 2 MiB of output before it reads anything (no deadlock between the output and a large stdin).

The frame is the largest one deploy.sh accepts (release.json 1 MiB, the signature 16 KiB: about 1.07 MB)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import warnings

import pytest

from remote import services, transport

with warnings.catch_warnings():  # asyncssh still names DSA types, which cryptography marks deprecated
    warnings.simplefilter("ignore")
    import asyncssh

REAL_RUN = transport.run  # taken before the autouse fixture of conftest replaces it with a recorder
USER = "edtech-ops"
TOKEN = b"Test-Only-Registry-Pw-0123456789"


async def _read_all(process) -> bytes:
    chunks = []
    while True:
        chunk = await process.stdin.read(65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


async def _handle(process) -> None:
    mode = process.command.split()[-1]
    if mode == "all":
        data = await _read_all(process)
        process.stdout.write(json.dumps({"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}).encode())
        process.stdout.write(b"\n")
    elif mode == "line":
        line = await process.stdin.readline()
        process.stdout.write(json.dumps({"status": "not_pinned", "token_bytes": len(line.rstrip(b"\n"))}).encode())
        process.stdout.write(b"\n")
    elif mode == "noisy":
        for _ in range(2048):
            process.stdout.write(b"x" * 1023 + b"\n")
        data = await _read_all(process)
        process.stdout.write(json.dumps({"bytes": len(data)}).encode() + b"\n")
    else:  # "none": exits at once, stdin never read
        process.stdout.write(b'{"status":"dry-run"}\n')
    process.exit(0)


class Server:
    """An asyncssh server on its own event loop, in a thread, on 127.0.0.1."""

    def __init__(self):
        self.host_key = asyncssh.generate_private_key("ssh-ed25519")
        self.client_key = asyncssh.generate_private_key("ssh-ed25519")
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.port = 0

    def _serve(self):
        asyncio.set_event_loop(self.loop)

        async def start():
            authorized = asyncssh.import_authorized_keys(self.client_key.export_public_key().decode())
            self.acceptor = await asyncssh.create_server(
                asyncssh.SSHServer,
                "127.0.0.1",
                0,
                server_host_keys=[self.host_key],
                authorized_client_keys=authorized,
                process_factory=_handle,
                encoding=None,
            )
            self.port = self.acceptor.sockets[0].getsockname()[1]
            self.ready.set()

        self.loop.run_until_complete(start())
        self.loop.run_forever()

    def __enter__(self):
        self.thread.start()
        assert self.ready.wait(20)
        return self

    def __exit__(self, *exc):
        async def stop():
            self.acceptor.close()
            await self.acceptor.wait_closed()

        asyncio.run_coroutine_threadsafe(stop(), self.loop).result(20)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(20)

    def run(self, mode: str, stdin: bytes, **watch) -> transport.Outcome:
        return REAL_RUN(
            address="127.0.0.1",
            port=self.port,
            username=USER,
            private_key=self.client_key.export_private_key(),
            pinned=self.host_key.get_fingerprint("sha256"),
            command=f"deploy v1.4.0 {mode}",
            stdin=stdin,
            timeout=60,
            **watch,
        )


@pytest.fixture(scope="module")
def server():
    with Server() as running:
        yield running


def largest_frame() -> bytes:
    release_json = b"{" + b"\xd9\x85" * ((services.MAX_RELEASE_JSON - 3) // 2) + b"}\n"
    release_json += b" " * (services.MAX_RELEASE_JSON - len(release_json))
    signature = b"-----BEGIN SSH SIGNATURE-----\n" + b"A" * (services.MAX_SIG - 59) + b"\n-----END SSH SIGNATURE-----\n"
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert (len(release_json), len(signature)) == (services.MAX_RELEASE_JSON, services.MAX_SIG)
    return services._frame(TOKEN, release_json, signature)


def test_the_largest_frame_reaches_a_server_that_reads_it_all_byte_for_byte_then_eof(server):
    frame = largest_frame()
    assert 1_060_000 < len(frame) < 1_070_000
    result = server.run("all", frame)
    assert (result.exit_status, result.lost) == (0, False)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert json.loads(result.lines[-1]) == {"bytes": len(frame), "sha256": hashlib.sha256(frame).hexdigest()}


def test_a_server_that_reads_one_line_and_exits_is_a_normal_result(server):
    """No key pinned: deploy.sh reads the token line at most; the rest of the frame meets a closed channel, which is
    harmless: the exit status and the JSON result line are what count (never ``lost``)."""
    result = server.run("line", largest_frame())
    assert (result.exit_status, result.lost) == (0, False)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert json.loads(result.lines[-1]) == {"status": "not_pinned", "token_bytes": len(TOKEN)}


def test_a_server_that_reads_nothing_is_a_normal_result_even_when_it_ends_before_the_first_write(server):
    """The remote may exit and close the channel before the client writes a byte (a race: about one run in ten here
    before ``transport._feed``; CI saw it as ``lost``). Every run must still give the exit status and the output."""
    frame = largest_frame()
    for _ in range(40):
        result = server.run("none", frame)
        assert (result.exit_status, result.lost) == (0, False) and result.lines == ['{"status":"dry-run"}']


def test_a_large_output_before_any_read_does_not_deadlock_the_frame(server):
    frame = largest_frame()
    result = server.run("noisy", frame)
    assert (result.exit_status, result.lost) == (0, False)
    assert json.loads(result.lines[-1]) == {"bytes": len(frame)}


def test_the_vector_frame_crosses_the_channel_unchanged(server, vector):
    frame = services._frame(vector["token.txt"], vector["release.json"], vector["release.json.sig"])
    result = server.run("all", frame)
    # guard: not-a-secret: a test compares public test values (signatures, digests, sentinel tokens)
    assert json.loads(result.lines[-1])["sha256"] == hashlib.sha256(vector["frame.bin"]).hexdigest()


def test_a_watcher_sees_the_whole_output_and_changes_nothing(server):
    """``on_output`` (remote.live_steps): the same bytes, in order, while the outcome stays the one without it."""
    pieces = []
    plain, watched = server.run("noisy", b"abc"), server.run("noisy", b"abc", on_output=pieces.append)
    assert len(pieces) > 1 and b"".join(pieces).decode().splitlines() == watched.lines
    assert (watched.exit_status, watched.lost, watched.lines) == (plain.exit_status, plain.lost, plain.lines)


def test_a_watcher_that_fails_changes_nothing(server):
    calls = []

    def broken(data):
        calls.append(1)
        raise RuntimeError("boom")

    result = server.run("all", b"abc", on_output=broken)
    assert calls and (result.exit_status, result.lost) == (0, False)
    assert json.loads(result.lines[-1])["bytes"] == 3
