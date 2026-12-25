"""An in-memory Cloudflare with the methods of ``cloudflare.api.Cloudflare``. Like the client, it cannot delete."""

from __future__ import annotations

import copy
import itertools

from cloudflare.api import ApiError

NAMESERVERS = ["ada.ns.example.test", "bob.ns.example.test"]


class FakeCloudflare:
    def __init__(self):
        self._n = itertools.count(1)
        self.zones = {}  # name -> zone
        self.dns = {}  # zone id -> list of records
        self.ssl = {}
        self.rulesets = {}
        self.writes = []
        self.token_word = "active"
        self.fail = {}  # method name -> ApiError code

    def __call__(self):
        return self

    def _id(self):
        return f"{next(self._n):032x}"

    def _may(self, name, *what):
        if name in self.fail:
            raise ApiError(self.fail[name], (1000,))
        if what:
            self.writes.append((name, *what))

    def add_zone(self, name, status="pending", ssl="full"):
        zone = {"id": self._id(), "status": status, "name_servers": NAMESERVERS}
        self.zones[name] = zone
        self.dns[zone["id"]] = []
        self.ssl[zone["id"]] = ssl
        return zone

    def activate(self, name):
        self.zones[name]["status"] = "active"

    def add_record(self, name, kind, host, content, proxied=False, comment=""):
        record = {"id": self._id(), "type": kind, "name": host, "content": content, "proxied": proxied,
                  "comment": comment}  # fmt: skip
        self.dns[self.zones[name]["id"]].append(record)
        return record

    def verify_token(self, account):
        self._may("verify_token")
        return self.token_word

    def any_zone(self, account):
        self._may("any_zone")
        return next((zone["id"] for zone in self.zones.values()), None)

    def read_dns(self, zone):
        self._may("read_dns")
        assert zone in self.dns

    def find_zone(self, name, account):
        self._may("find_zone")
        return copy.deepcopy(self.zones.get(name))

    def create_zone(self, name, account):
        self._may("create_zone", name)
        return copy.deepcopy(self.add_zone(name))

    def get_zone(self, zone):
        self._may("get_zone")
        return copy.deepcopy(next(z for z in self.zones.values() if z["id"] == zone))

    def records(self, zone, name):
        self._may("records")
        return copy.deepcopy([r for r in self.dns[zone] if r["name"] == name])

    def create_record(self, zone, body):
        self._may("create_record", body["name"], body["proxied"])
        record = {k: body[k] for k in ("type", "name", "content", "proxied", "comment")} | {"id": self._id()}
        self.dns[zone].append(record)
        return record["id"]

    def update_record(self, zone, record, body):
        row = next(r for r in self.dns[zone] if r["id"] == record)
        self._may("update_record", row["name"], body.get("proxied"))
        row.update(body)

    def ssl_mode(self, zone):
        return self.ssl[zone]

    def set_ssl_strict(self, zone):
        self._may("set_ssl_strict", zone)
        self.ssl[zone] = "strict"

    def cache_ruleset(self, zone):
        return copy.deepcopy(self.rulesets.get(zone))

    def create_cache_ruleset(self, zone, rule):
        self._may("create_cache_ruleset", zone)
        assert zone not in self.rulesets, "a PUT over an existing ruleset would replace its rules"
        self.rulesets[zone] = {"id": self._id(), "rules": [rule | {"id": self._id()}]}

    def add_rule(self, zone, ruleset, rule):
        self._may("add_rule", zone)
        self.rulesets[zone]["rules"].append(rule | {"id": self._id()})

    def update_rule(self, zone, ruleset, rule_id, body):
        self._may("update_rule", tuple(body))
        rules = self.rulesets[zone]["rules"]
        rule = next(r for r in rules if r["id"] == rule_id)
        if "position" in body:
            assert body["position"] == {"after": ""}
            rules.remove(rule)
            rules.append(rule)
        else:
            rule.update(body)
