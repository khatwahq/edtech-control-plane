"""The DNS records a client's domain needs, and what may be done to the records that exist. Pure: no network, no
database.

A record the panel did not create is changed only with a confirmation that names the record as it is now (``ref``), so
a confirmation given for something else never applies. Where putting the name right would need a delete, the panel
does nothing and says so (``manual``).
"""

from __future__ import annotations

import hashlib
import ipaddress

WEB = ("@", "www", "dashboard")
NAMES = (*WEB, "api")
ADDRESS_TYPES = ("A", "AAAA", "CNAME")  # the record types that decide where a name points
CREATE, UPDATE, KEEP, CONFIRM, MANUAL = "create", "update", "keep", "confirm", "manual"


def fqdn(name: str, domain: str) -> str:
    return domain if name == "@" else f"{name}.{domain}"


def marker(setup_id) -> str:
    """The comment on a record the panel creates."""
    return f"control-panel:{setup_id.hex}"


def _same(kind: str, one: str, other: str) -> bool:
    if kind == "CNAME":
        return one.lower().rstrip(".") == other.lower().rstrip(".")
    try:
        return ipaddress.ip_address(one) == ipaddress.ip_address(other)
    except ValueError:
        return False


def ref(record: dict) -> str:
    text = "|".join([record["id"], record["type"], record["content"], str(record["proxied"])])
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def plan_one(name: str, domain: str, address: str, existing: list[dict], written: dict, mark: str, proxy) -> dict:
    """``written``: record id -> (created_by_panel, type, content) from the panel's own rows. ``proxy``: the wanted
    proxied state, or None to leave it as it is (DNS only for a new record)."""
    host = fqdn(name, domain)
    version = ipaddress.ip_address(address).version
    wanted_type = "CNAME" if name == "www" else ("A" if version == 4 else "AAAA")
    wanted_content = domain if name == "www" else address
    item = {"name": host, "key": name, "type": wanted_type, "content": wanted_content, "record": None, "ref": "",
            "current": [], "owned": False, "proxied": bool(proxy)}  # fmt: skip
    found = [r for r in existing if r["type"] in ADDRESS_TYPES]
    item["current"] = [{k: r[k] for k in ("type", "content", "proxied")} for r in found]
    if not found:
        return {**item, "action": CREATE}
    if len(found) > 1:
        return {**item, "action": MANUAL}
    record = found[0]
    row = written.get(record["id"])
    created = (row is not None and row[0]) or record["comment"] == mark
    # "owned": the panel created it and nobody changed it since
    untouched = row is None or (row[1] == record["type"] and _same(record["type"], row[2], record["content"]))
    matches = record["type"] == wanted_type and _same(wanted_type, record["content"], wanted_content)
    if name == "www" and record["type"] in ("A", "AAAA") and _same(record["type"], record["content"], address):
        matches = True  # already at the server: nothing to rewrite
        item["type"], item["content"] = record["type"], record["content"]
    proxied = record["proxied"] if proxy is None else proxy
    item.update(record=record["id"], ref=ref(record), owned=created and untouched, proxied=proxied)
    if matches and proxied == record["proxied"]:
        return {**item, "action": KEEP}
    return {**item, "action": UPDATE if item["owned"] else CONFIRM}


def allowed(item: dict, confirmed: set[str]) -> bool:
    return item["action"] in (CREATE, UPDATE, KEEP) or (item["action"] == CONFIRM and item["ref"] in confirmed)


def cache_expression(domain: str) -> str:
    """Never cache: everything on the API host except Django's static and public media files, and everything on the web
    hosts except the hashed build assets (so no page a signed-in person opens is ever cached)."""
    public = ("/static/", "/media/courses/thumbnails/", "/media/courses/modules/",
              "/media/courses/lecture_thumbnails/", "/media/branding/")  # fmt: skip
    cached = " or ".join(f'starts_with(http.request.uri.path, "{path}")' for path in public)
    web = " ".join(f'"{fqdn(name, domain)}"' for name in WEB)
    return (
        f'(http.host eq "api.{domain}" and not ({cached})) or '
        f'(http.host in {{{web}}} and not starts_with(http.request.uri.path, "/assets/"))'
    )


def cache_rule(setup_id, domain: str) -> dict:
    return {
        "description": f"{marker(setup_id)}: never cache the API or signed-in pages",
        "expression": cache_expression(domain),
        "action": "set_cache_settings",
        "action_parameters": {"cache": False},
        "enabled": True,
    }
