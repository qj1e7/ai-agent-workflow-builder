"""Finds each place in platform-api's code that names one of a set of functions or classes.

The safety lists use it (test_live_change_paths.py, invariants/test_no_real_keys_in_sandbox.py).
A call is not the only way to use a function: it can be taken into another name, passed on, or
looked up by its name in text. So every mention counts, and one that isn't a call says so."""

import ast
import builtins
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import platform_api

ROOT: Final = Path(platform_api.__file__).parent

BY_TEXT: Final = frozenset(
    {
        "getattr",
        "getattr_static",
        "getmembers",
        "attrgetter",
        "methodcaller",
        "vars",
        "globals",
        "locals",
        "eval",
        "exec",
        "import_module",
        "__import__",
        "__getattribute__",
        "__dict__",
    }
)
"""What finds a function by its name in text."""

type Parsed = tuple[str, ast.Module]


@dataclass(frozen=True)
class Mention:
    module: str
    inside: str
    name: str
    receiver: str | None
    """The last name of what it is read from, or None for a bare name."""
    text: str
    called: bool
    passes_on: bool
    """A call made only from what the function around it was given: that function is the maker
    under another name."""
    in_method: bool

    @property
    def place(self) -> tuple[str, str, str]:
        return self.module, self.inside, self.text if self.called else f"{self.text}, not called"


def modules() -> Iterator[Parsed]:
    for path in sorted(ROOT.rglob("*.py")):
        yield path.relative_to(ROOT).as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def mentions(
    parsed: Parsed, attributes: Collection[str] = (), bare: Collection[str] = ()
) -> list[Mention]:
    """Each use of an attribute in `attributes`, whatever it is read from, and of a bare name in
    `bare`. `getattr` with the name written out is a use of that name. A type annotation and an
    import under the same name use nothing, so they are left out."""
    module, tree = parsed
    found: list[Mention] = []

    def visit(
        node: ast.AST,
        inside: tuple[str, ...],
        scope: ast.AST,
        in_method: bool,
        call: ast.Call | None,
    ) -> None:
        def add(name: str, receiver: ast.expr | None = None) -> None:
            last = None if receiver is None else ast.unparse(receiver).split(".")[-1]
            passes_on = call is not None and _only_its_own(call, scope)
            where = ".".join(inside)
            text = ast.unparse(node)
            called = call is not None
            found.append(Mention(module, where, name, last, text, called, passes_on, in_method))

        skipped = {"annotation", "returns"}
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                inside = (*inside, node.name)
                in_method = isinstance(scope, ast.ClassDef)
                scope = node
            case ast.Attribute(value=value, attr=name, ctx=ast.Load()) if name in attributes:
                add(name, value)
            case ast.Name(id=name, ctx=ast.Load()) if name in bare:
                add(name)
            case ast.Name(id=name, ctx=ast.Load()) if name in attributes:
                if isinstance(scope, ast.ClassDef):
                    add(name)
            case ast.Call(
                func=ast.Name(id="getattr"), args=[value, ast.Constant(value=str(name)), *_]
            ):
                skipped.add("func")
                if name in attributes or name in bare:
                    call = None
                    add(name, value)
            case ast.ImportFrom(names=names):
                for alias in names:
                    renamed = alias.asname is not None and alias.asname != alias.name
                    if alias.name == "*" or (renamed and alias.name in {*attributes, *bare}):
                        add(alias.name)
            case _:
                pass
        for field, value in ast.iter_fields(node):
            if field in skipped:
                continue
            calling = node if isinstance(node, ast.Call) and field == "func" else None
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    visit(child, inside, scope, in_method, calling)

    visit(tree, (), tree, False, None)
    return found


def _only_its_own(call: ast.Call, scope: ast.AST) -> bool:
    if not isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef):
        return False
    given = {arg.arg for arg in ast.walk(scope.args) if isinstance(arg, ast.arg)}
    used = {
        name.id
        for value in [*call.args, *(keyword.value for keyword in call.keywords)]
        for name in ast.walk(value)
        if isinstance(name, ast.Name)
    }
    return bool(used) and used <= given | set(dir(builtins))


def hidden_wrappers(
    code: list[Parsed],
    makers: list[Mention],
    attributes: Collection[str],
    bare: Collection[str],
) -> set[str]:
    """Each function that only passes what it was given to a maker, that the scan of `attributes`
    and `bare` doesn't see by its own name, and that something other than its own object uses. Its
    callers make what the maker makes, unseen. A method is seen when its name is in `attributes`,
    and a plain function, which is called by its bare name, only when it is in `bare`. Only its
    own module can reach one whose name starts with an underscore, which pyright holds
    everywhere."""
    found: set[str] = set()
    for maker in makers:
        name = maker.inside.split(".")[-1]
        if not maker.passes_on or name in (attributes if maker.in_method else bare):
            continue
        near = [p for p in code if p[0] == maker.module or not name.startswith("_")]
        if any(use.receiver != "self" for p in near for use in mentions(p, {name}, {name})):
            found.add(f"{maker.module}:{maker.inside}")
    return found
