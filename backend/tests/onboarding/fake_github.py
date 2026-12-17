"""A FAKE GitHub for the brand-edit bot (W-2): the platform repository in memory, with the same methods as
``releases.github.PlatformRepo``. No test reaches the network; every name, sha and value is made up.

Commits are trees (path -> (mode, blob sha)); ``refs`` hold the branches; a pull request has a head branch and sha;
statuses and check runs are per sha, newest first. ``writes`` records every write the bot made, in order, so a test
can say "nothing was pushed". ``merge`` behaves as GitHub's: refused (409) unless ``sha`` is the PR's current head.
"""

from __future__ import annotations

import hashlib
import json

from onboarding import brand_edit

REPO = "example-owner/example-platform"
ACTIONS = {"login": "github-actions[bot]", "type": "Bot"}
SOMEONE = {"login": "someone-with-write-access", "type": "User"}


def _sha(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()


class FakeGitHubError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class FakeGitHub:
    def __init__(self):
        self.name = REPO
        self.blobs: dict[str, bytes] = {}
        self.commits: dict[str, dict] = {}
        self.refs: dict[str, str] = {}
        self.pulls: dict[int, dict] = {}
        self.statuses_by_sha: dict[str, list[dict]] = {}
        self.runs_by_sha: dict[str, list[dict]] = {}
        self.writes: list[tuple] = []
        self.calls: list[str] = []
        self.squash, self.merge_commit = True, False
        self.next_pr = 41
        self.fail: dict[str, str] = {}  # method name -> error code it raises
        self.on_merge = None  # a hook run before a merge is decided (to move the PR's head, say)

    # building the repository -----------------------------------------------------------------------------------

    def add_blob(self, data: bytes) -> str:
        sha = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
        self.blobs[sha] = data
        return sha

    def commit(self, files: dict[str, bytes | None], parent: str | None = None) -> str:
        tree = dict(self.commits[parent]["tree"]) if parent else {}
        for path, data in files.items():
            if data is None:
                tree.pop(path, None)
            else:
                tree[path] = ("100644", self.add_blob(data))
        sha = _sha("commit", sorted(tree.items()), parent)
        self.commits[sha] = {"tree": tree, "parents": [parent] if parent else []}
        return sha

    def advance_main(self, files: dict[str, bytes | None]) -> str:
        self.refs["main"] = self.commit(files, self.refs["main"])
        return self.refs["main"]

    def post_status(self, sha: str, state: str, description: str, creator=ACTIONS, context=brand_edit.GUARD_CONTEXT):
        status = {"context": context, "state": state, "description": description, "creator": dict(creator)}
        self.statuses_by_sha.setdefault(sha, []).insert(0, status)

    def guard_passes(self, number: int, base: str | None = None, creator=ACTIONS) -> None:
        """The platform's guard on PR ``number``: success, the EDIT wording, the PR's base sha12."""
        pull = self.pulls[number]
        base = base or pull["base_sha"]
        description = f"enforced: edit of one generated client folder, as generated; pr #{number} base {base[:12]}"
        self.post_status(pull["head"]["sha"], "success", description, creator)

    def latest_pull(self) -> dict:
        return self.pulls[max(self.pulls)]

    # the PlatformRepo interface ------------------------------------------------------------------------------------

    def _call(self, name: str):
        self.calls.append(name)
        if name in self.fail:
            raise FakeGitHubError(self.fail[name])

    def main_tip(self) -> str:
        self._call("main_tip")
        return self.refs["main"]

    def commit_tree(self, sha: str) -> str:
        self._call("commit_tree")
        return _sha("tree", sorted(self.commits[sha]["tree"].items()))

    def _tree_of(self, tree_sha: str) -> dict:
        for commit in self.commits.values():
            if _sha("tree", sorted(commit["tree"].items())) == tree_sha:
                return commit["tree"]
        raise KeyError(tree_sha)

    def folder(self, commit: str, slug: str):
        self._call("folder")
        prefix = f"clients/{slug}/"
        files = {p[len(prefix) :]: meta for p, meta in self.commits[commit]["tree"].items() if p.startswith(prefix)}
        if not files:
            return None, {}
        return _sha("folder", sorted(files.items())), files

    def blob(self, sha: str) -> bytes:
        self._call("blob")
        return self.blobs[sha]

    def create_blob(self, data: bytes) -> str:
        self._call("create_blob")
        self.writes.append(("blob",))
        return self.add_blob(data)

    def create_tree(self, base_tree: str, entries: dict[str, str | None]) -> str:
        self._call("create_tree")
        tree = dict(self._tree_of(base_tree))
        for path, sha in entries.items():
            if sha is None:
                tree.pop(path, None)
            else:
                tree[path] = ("100644", sha)
        self.writes.append(("tree", sorted(entries)))
        sha = _sha("tree", sorted(tree.items()))
        self._pending_tree = (sha, tree)
        return sha

    def create_commit(self, message: str, tree: str, parent: str) -> str:
        self._call("create_commit")
        _, files = self._pending_tree
        sha = _sha("commit", sorted(files.items()), parent, message)
        self.commits[sha] = {"tree": files, "parents": [parent], "message": message}
        self.writes.append(("commit", parent))
        return sha

    def create_branch(self, name: str, sha: str) -> None:
        self._call("create_branch")
        if name in self.refs:
            raise FakeGitHubError("branch_exists")
        self.refs[name] = sha
        self.writes.append(("branch", name))

    def open_pull(self, branch: str, title: str, body: str):
        lost = self.fail.get("open_pull_after")  # GitHub made the PR, but the answer never arrived
        self._call("open_pull")
        number = self.next_pr
        self.next_pr += 1
        head = self.refs[branch]
        self.pulls[number] = {
            "number": number,
            "state": "open",
            "merged": False,
            "merge_commit_sha": None,
            "title": title,
            "body": body,
            "base_sha": self.refs["main"],
            "head": {"ref": branch, "sha": head, "repo": {"full_name": REPO}},
        }
        self.writes.append(("pull", number))
        if lost:
            raise FakeGitHubError(lost)
        return number, f"https://github.com/{REPO}/pull/{number}"

    def pull(self, number: int) -> dict:
        self._call("pull")
        return json.loads(json.dumps(self.pulls[number]))

    def pull_files(self, number: int) -> list[dict]:
        self._call("pull_files")
        pull = self.pulls[number]
        head = self.commits[pull["head"]["sha"]]
        parent = self.commits[head["parents"][0]]
        out = []
        for path in sorted(set(head["tree"]) | set(parent["tree"])):
            old, new = parent["tree"].get(path), head["tree"].get(path)
            if old != new:
                status = "added" if old is None else "removed" if new is None else "modified"
                out.append({"filename": path, "status": status})
        return out

    def pull_commits(self, number: int) -> list[dict]:
        self._call("pull_commits")
        sha = self.pulls[number]["head"]["sha"]
        return [{"sha": sha, "parents": [{"sha": p} for p in self.commits[sha]["parents"]]}]

    def statuses(self, sha: str) -> list[dict]:
        self._call("statuses")
        return [dict(s) for s in self.statuses_by_sha.get(sha, [])]

    def check_runs(self, sha: str) -> list[dict]:
        self._call("check_runs")
        return [dict(r) for r in self.runs_by_sha.get(sha, [])]

    def merge_method(self):
        self._call("merge_method")
        return "squash" if self.squash else "merge" if self.merge_commit else None

    def merge(self, number: int, sha: str, method: str):
        self._call("merge")
        if self.on_merge:
            self.on_merge(self)
        pull = self.pulls[number]
        self.writes.append(("merge", number, sha, method))
        if method == "rebase" or pull["state"] != "open" or pull["head"]["sha"] != sha:
            return False, None  # 409: "Head branch was modified" (or 405)
        merged = self.commit({}, self.refs["main"])
        self.commits[merged]["tree"] = dict(self.commits[sha]["tree"])
        self.refs["main"] = merged
        pull.update(state="closed", merged=True, merge_commit_sha=merged)
        return True, merged

    def open_pulls_for(self, branch: str) -> list[int]:
        self._call("open_pulls_for")
        return [n for n, p in sorted(self.pulls.items()) if p["state"] == "open" and p["head"]["ref"] == branch]

    def close_pull(self, number: int) -> None:
        self._call("close_pull")
        self.pulls[number]["state"] = "closed"
        self.writes.append(("close", number))
