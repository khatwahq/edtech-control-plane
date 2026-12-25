"""Finds every alert kind the backend can raise, for the guard on ``notifications.categories`` (test_alert_kinds.py).

It starts at the places a kind goes in (**sinks**): the first argument of ``notifications.services.open_alert``
or ``tell``, an ``alert_kind=`` of an outbox row, an ``"alert_kind"`` key, an ``Alert`` row written directly. The
expression there is traced back to strings: a constant of any module, a branch, a local name, a loop over constants,
one place of a tuple.
A kind that is a parameter makes every caller of that function a sink too. What cannot be traced is **reported**, never
skipped, so a kind built in a way this does not understand fails the guard instead of escaping it.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from dataclasses import dataclass, field
from pathlib import Path

from monitoring import rules

from . import scanners

# An attribute of a row or an object, not a module's constant: what it can hold.
STORED = "alert_kind"  # an outbox row's column: whatever was written there passed a sink
WRITES = ("Alert.objects.create", "Alert")  # a row written past ``open_alert`` (the development seed)
FROM_OBJECTS = {"rule.kind": frozenset(rules.KINDS)}  # monitoring's rules, one kind each


@dataclass(frozen=True)
class Sink:
    function: str  # "<module>.<name>"
    parameter: str
    place: int | None = None  # the parameter is a tuple with the kind at this place


@dataclass
class Module:
    name: str
    path: Path
    tree: ast.Module
    namespace: dict
    parents: dict = field(default_factory=dict)

    def __post_init__(self):
        self.parents = {child: node for node in ast.walk(self.tree) for child in ast.iter_child_nodes(node)}

    def function_of(self, node):
        while (node := self.parents.get(node)) is not None:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                return node
        return None


def _parameters(function) -> list[str]:
    args = function.args
    return [arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)]


class Finder:
    def __init__(self, modules: list[Module]):
        self.modules = modules
        self.kinds: dict[str, str] = {}  # kind: where it was found first
        self.unresolved: list[str] = []
        self.sinks = [Sink("notifications.services.open_alert", "kind"), Sink("notifications.services.tell", "kind")]

    def run(self) -> Finder:
        for module in self.modules:
            for node in ast.walk(module.tree):
                if isinstance(node, ast.keyword) and node.arg == STORED:
                    self.trace(module, node.value, None)
                elif isinstance(node, ast.Call) and ast.unparse(node.func) in WRITES:
                    for word in (word for word in node.keywords if word.arg == "kind"):
                        self.trace(module, word.value, None)
                elif isinstance(node, ast.Dict):
                    for key, value in zip(node.keys, node.values, strict=True):
                        if isinstance(key, ast.Constant) and key.value == STORED:
                            self.trace(module, value, None)
        for sink in self.sinks:  # grows while it runs
            for module in self.modules:
                for call in (node for node in ast.walk(module.tree) if isinstance(node, ast.Call)):
                    if self.callee(module, call) == sink.function:
                        self.argument(module, call, sink)
        return self

    def callee(self, module: Module, call: ast.Call) -> str | None:
        target = self.lookup(module, call.func)
        target = inspect.unwrap(target) if callable(target) else None
        return f"{target.__module__}.{target.__qualname__}" if inspect.isfunction(target) else None

    def lookup(self, module: Module, node):
        """The object a dotted name means at module level, or None."""
        if isinstance(node, ast.Name):
            return module.namespace.get(node.id)
        if isinstance(node, ast.Attribute):
            return getattr(self.lookup(module, node.value), node.attr, None)
        return None

    def argument(self, module: Module, call: ast.Call, sink: Sink) -> None:
        name, _, function = sink.function.rpartition(".")
        names = list(inspect.signature(getattr(importlib.import_module(name), function)).parameters)
        position = names.index(sink.parameter)
        given = next((word.value for word in call.keywords if word.arg == sink.parameter), None)
        if given is None and position < len(call.args):
            given = call.args[position]
        if given is not None and not isinstance(given, ast.Starred):
            self.trace(module, given, sink.place)
        elif isinstance(given, ast.Starred) or any(word.arg is None for word in call.keywords):
            self.report(module, call, "the arguments are unpacked")
        # else: the parameter's default, no kind

    def report(self, module: Module, node, why: str) -> None:
        self.unresolved.append(f"{module.name}:{node.lineno}: {why}: {ast.unparse(node)[:80]}")

    def found(self, module: Module, node, value, place: int | None) -> None:
        if place is not None and isinstance(value, tuple) and place < len(value):
            value = value[place]
        elif place is not None and value:
            return self.report(module, node, "not a tuple")
        if value in (None, ""):
            return None
        if not isinstance(value, str):
            return self.report(module, node, "not a string")
        self.kinds.setdefault(str(value), f"{module.name}:{node.lineno}")
        return None

    def trace(self, module: Module, node, place: int | None, seen: frozenset = frozenset()) -> None:
        """Records every string ``node`` (its item ``place``, when it is a tuple) can be."""
        if isinstance(node, ast.Constant):
            self.found(module, node, node.value, place)
        elif isinstance(node, ast.IfExp):
            self.trace(module, node.body, place, seen)
            self.trace(module, node.orelse, place, seen)
        elif isinstance(node, ast.BoolOp):
            for value in node.values:
                self.trace(module, value, place, seen)
        elif isinstance(node, ast.Tuple) and place is not None and place < len(node.elts):
            self.trace(module, node.elts[place], None, seen)
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and place is None:
            self.trace(module, node.value, node.slice.value, seen)
        elif isinstance(node, ast.Name):
            self.name(module, node, place, seen)
        elif isinstance(node, ast.Attribute):
            value = self.lookup(module, node)
            if isinstance(value, str | tuple):
                self.found(module, node, value, place)
            elif ast.unparse(node) in FROM_OBJECTS:
                for kind in FROM_OBJECTS[ast.unparse(node)]:
                    self.found(module, node, kind, place)
            elif node.attr != STORED:
                self.report(module, node, "cannot be traced to a constant")
        else:
            self.report(module, node, "cannot be traced to a constant")

    def name(self, module: Module, node: ast.Name, place: int | None, seen: frozenset) -> None:
        function = module.function_of(node)
        key = (id(function), node.id, place)
        if key in seen:
            return
        seen = seen | {key}
        values = list(self.assigned(function, node.id, place)) if function is not None else []
        for value, at in values:
            self.trace(module, value, at, seen)
        if function is not None and node.id in _parameters(function):
            sink = Sink(f"{module.name}.{function.name}", node.id, place)
            if module.function_of(function) is not None or isinstance(module.parents[function], ast.ClassDef):
                self.report(module, node, "a parameter of a nested function or a method")
            elif sink not in self.sinks:
                self.sinks.append(sink)
        elif not values:
            if node.id in module.namespace:
                self.found(module, node, module.namespace[node.id], place)
            else:
                self.report(module, node, "cannot be traced to a constant")

    @staticmethod
    def assigned(function, name: str, place: int | None):
        """The expressions assigned to a local ``name``, each with the place of it that is meant."""
        for node in ast.walk(function):
            if isinstance(node, ast.Assign):
                pairs = [(target, node.value) for target in node.targets]
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple | ast.List):
                pairs = [(node.target, item) for item in node.iter.elts]
            else:
                continue
            for target, value in pairs:
                if isinstance(target, ast.Name) and target.id == name:
                    yield value, place
                elif isinstance(target, ast.Tuple):
                    for index, item in enumerate(target.elts):
                        if isinstance(item, ast.Name) and item.id == name:
                            yield value, index


def module_of(source: str, name: str, path: Path, namespace: dict | None = None) -> Module:
    namespace = vars(importlib.import_module(name)) if namespace is None else namespace
    return Module(name, path, ast.parse(source, filename=str(path)), namespace)


def raised() -> Finder:
    """Every kind of every app, and what could not be traced."""
    modules = []
    for path in scanners.app_python_files():
        name = ".".join(path.relative_to(scanners.BACKEND_ROOT).with_suffix("").parts).removesuffix(".__init__")
        modules.append(module_of(path.read_text(encoding="utf-8"), name, path))
    return Finder(modules).run()
