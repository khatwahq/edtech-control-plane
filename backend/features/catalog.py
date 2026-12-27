"""The feature catalog, as the panel knows it (design/phase-3.md §3.5): a copy of the platform's catalog.

**Updated by a PR until P10** puts the catalog of each release in its signed ``release.json`` (§3.5, "until then, a
catalog table in the panel updated by a PR"). Copied from the platform repository's ``backend/core/features.py``
(``_FEATURES``) at commit ``e17a0fe27b6bc073d81aea26d74a1d38d25a083a`` (the last change to that file; platform
``main`` was at ``1e6a87925322126ba338fdfc254cbec52f4a997d`` when it was copied). When the platform adds, removes or
changes a key, a panel PR changes this table and the two commits above.

Each entry keeps the platform's fields:

- ``key``: the catalog key, as it appears in a features file's ``enabled`` list;
- ``label`` (the panel's short name) and ``description`` (the platform's text);
- ``requires``: the keys this one needs (a package that enables it without them is refused);
- ``released``: shipped and ready to sell; ``gated_since``: the first platform release whose code checks the key
  (empty while nothing reads it: the "released in" of the key);
- ``opt_in``: released, but only for a client someone chose it for (a paid extra). Nothing that means "every module"
  has it (``included``), as the platform's ``sign --all`` leaves it out;
- ``control``: a control switch, not a product feature (``suspended_mode``). It is never in a package or a custom set:
  ``suspended_mode`` follows ``Client.status`` only, through the suspension of §4 (§3.5);
- ``core``: a key that every package must include. The design keeps the core **outside** the catalog (§3.8 item 2:
  sign-in, accounts, the suspended pages, health, ``/api/features/`` are never behind a flag), so no key is core
  today; the rule is enforced for any key marked core later.

One field is the **panel's own**: ``group``, a key of ``GROUPS`` (with its English and Arabic label), under which the
package editor shows the feature. Every feature has one. It is for display only: it is never in a features file, a
package or a request, and moving a feature to another group changes no signed byte.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PLATFORM_SOURCE = "backend/core/features.py"
PLATFORM_COMMIT = "e17a0fe27b6bc073d81aea26d74a1d38d25a083a"
_KEY = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    label_ar: str


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    description: str
    requires: tuple[str, ...] = ()
    released: bool = False
    control: bool = False
    core: bool = False
    gated_since: str = ""
    opt_in: bool = False
    group: str = ""  # a key of GROUPS; ``problems`` refuses a feature without one


GROUPS: tuple[Group, ...] = (  # in the order the editor shows them
    Group("learning", "Learning", "التعليم"),
    Group("communication", "Communication", "التواصل"),
    Group("sales", "Sales", "المبيعات"),
    Group("follow_up", "Student follow-up", "متابعة الطلاب"),
    Group("control", "Platform control", "التحكم في المنصة"),
)

FEATURES: tuple[Feature, ...] = (
    Feature(
        "interactive_questions",
        "Interactive questions",
        "Questions that pause a lecture video until the student answers.",
        released=True,
        group="learning",
    ),
    Feature(
        "lecture_chapters",
        "Lecture chapters",
        "Chapter markers and a chapter list on lecture videos.",
        released=True,
        group="learning",
    ),
    Feature(
        "ai_speaking",
        "AI speaking review",
        "AI review of a student's recorded speaking answer.",
        requires=("exams",),
        released=True,
        gated_since="v1.4.0",  # the first platform release with AI speaking
        opt_in=True,  # a paid extra, chosen for each client
        group="learning",
    ),
    Feature(
        "vstream_video",
        "VStream video",
        "Videos hosted on VStream: upload from the studio, protected per-student playback.",
        requires=("lecture_studio",),
        group="learning",
    ),
    Feature(
        "payment_gateway",
        "Payment gateway",
        "Online card / wallet payment at checkout through a payment gateway.",
        requires=("online_sales",),
        group="sales",
    ),
    Feature(
        "suspended_mode",
        "Suspended mode",
        "The platform is suspended: students see a notice instead of their content.",
        control=True,
        group="control",
    ),
    Feature(
        "lecture_studio",
        "Lecture studio",
        "Lecture studio in the staff dashboard: upload with progress, processing status, preview, chapter and "
        "in-video question editors.",
        released=True,
        group="learning",
    ),
    Feature(
        "exams",
        "Exams and quizzes",
        "Exams and quizzes: assessments, question bank, topics, attempts, grading and exam results.",
        released=True,
        gated_since="v1.3.0",
        group="learning",
    ),
    Feature(
        "online_sales",
        "Online sales",
        "Online sales: cart, checkout, orders, payment proofs and the staff Orders page.",
        released=True,
        gated_since="v1.3.0",
        group="sales",
    ),
    Feature(
        "parent_portal",
        "Parent portal",
        "Parent portal: parent sign-in and the parent dashboard.",
        released=True,
        group="communication",
    ),
    Feature(
        "student_tracking",
        "Student tracking",
        "Student behaviour tracking: sessions and events, the staff Behaviour page.",
        released=True,
        gated_since="v1.3.0",
        group="follow_up",
    ),
    Feature(
        "student_notes",
        "Student notes",
        "Staff notes on students, note categories and the student's notes card.",
        released=True,
        group="follow_up",
    ),
    Feature(
        "reports",
        "Reports",
        "The staff Reports page; each report leaves out the data of modules that are off.",
        released=True,
        group="follow_up",
    ),
)


def problems(features: tuple[Feature, ...]) -> list[str]:
    """Why ``features`` is not a consistent catalog (empty when it is): keys well formed and unique, every requirement
    a known key that is not itself or a control switch, no cycle, a control switch neither released nor core nor with
    requirements, a released key needing only released keys, ``gated_since`` empty or ``vX.Y.Z``, a known ``group``."""
    found: list[str] = []
    catalog = {feature.key: feature for feature in features}
    groups = {group.key for group in GROUPS}
    if len(catalog) != len(features):
        found.append("duplicate keys")
    for feature in features:
        if not _KEY.match(feature.key):
            found.append(f"{feature.key!r}: not a lower_snake_case key")
        if not feature.label.strip() or not feature.description.strip():
            found.append(f"{feature.key}: needs a label and a description")
        if feature.group not in groups:
            found.append(f"{feature.key}: needs one of the known groups")
        if feature.gated_since and not _VERSION.match(feature.gated_since):
            found.append(f"{feature.key}: gated_since must be empty or vX.Y.Z")
        if feature.control and (feature.released or feature.core or feature.requires):
            found.append(f"{feature.key}: a control switch is never released, core, or dependent")
        if feature.opt_in and (not feature.released or feature.core):
            found.append(f"{feature.key}: only a released feature that is not core can be opt-in")
        for need in feature.requires:
            if need == feature.key:
                found.append(f"{feature.key}: requires itself")
            elif need not in catalog:
                found.append(f"{feature.key}: requires unknown {need!r}")
            elif catalog[need].control:
                found.append(f"{feature.key}: requires a control switch")
            elif feature.released and not catalog[need].released:
                found.append(f"{feature.key}: released but requires unreleased {need!r}")
            elif feature.released and not feature.opt_in and catalog[need].opt_in:
                found.append(f"{feature.key}: requires opt-in {need!r}, so it must be opt-in too")
            elif feature.core and not catalog[need].core:
                found.append(f"{feature.key}: core but requires {need!r}, which is not core")

    def visit(key: str, path: tuple[str, ...]) -> None:
        if key in path:
            found.append("cycle: " + " -> ".join((*path, key)))
            return
        for need in catalog[key].requires if key in catalog else ():
            visit(need, (*path, key))

    for feature in features:
        visit(feature.key, ())
    return found


def by_key() -> dict[str, Feature]:
    return {feature.key: feature for feature in FEATURES}


def ordered(keys) -> list[str]:
    """``keys`` in catalog order, without duplicates (unknown keys dropped: callers validate first)."""
    wanted = set(keys)
    return [feature.key for feature in FEATURES if feature.key in wanted]


def choosable() -> list[Feature]:
    """The keys a package or a custom set may name: released product features (never a control switch)."""
    return [feature for feature in FEATURES if feature.released and not feature.control]


def included() -> list[Feature]:
    """What "every released module" means: the choosable features without the opt-in ones. ``problems`` keeps each
    one's requirements in it."""
    return [feature for feature in choosable() if not feature.opt_in]


_problems = problems(FEATURES)
if _problems:  # fail at import: a broken copy never reaches a request
    raise ValueError("features catalog: " + "; ".join(_problems))
