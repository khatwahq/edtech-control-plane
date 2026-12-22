"""For "this amount appears nowhere" checks: random ids, hashes and timestamps can contain any digits by chance."""

import re

_NOISE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"  # UUID
    r"|[0-9a-f]{32,}"  # hashes
    r"|\d{4}-\d\d-\d\dT[0-9:.+Z-]+"  # timestamps
)


def without_random_values(text: str) -> str:
    return _NOISE.sub("", text)
