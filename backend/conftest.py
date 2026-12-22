"""``--shard I/N``: CI runs the suite as N parallel jobs (.github/workflows/ci.yml, ``backend-tests``).

A test's shard is a checksum of its own name (file, class, function), so every collected test is in exactly one
shard and a new file or directory needs no list. Parameters are left out of the name: an id that differed between
two jobs could otherwise put a case in no shard. Here, at the rootdir, so it covers every ``testpaths`` entry.
"""

import zlib

import pytest


def shard_of(nodeid: str, count: int) -> int:
    """1..count, the same in every process (``hash()`` is not)."""
    return zlib.crc32(nodeid.split("[", 1)[0].encode()) % count + 1


def pytest_addoption(parser):
    parser.addoption("--shard", metavar="I/N", help="run only shard I of N")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    value = config.getoption("--shard")
    if value is None:
        return
    index, _, count = value.partition("/")
    if not (index.isdigit() and count.isdigit() and 1 <= int(index) <= int(count)):
        raise pytest.UsageError(f"--shard must be I/N with 1 <= I <= N, not {value!r}")
    mine, others = [], []
    for item in items:
        (mine if shard_of(item.nodeid, int(count)) == int(index) else others).append(item)
    config.hook.pytest_deselected(items=others)
    items[:] = mine
