"""Where platform-api's code sends HTTP itself, whatever the client is called there.

A client class counts by its own name, by one an import or an assignment gives it, and by the name
of a class made from it, in any module, called or only passed on. A type annotation sends nothing,
so it is left out, but a call inside one, such as `Depends(...)`, is read. A name built from text,
as `getattr(module, "Async" + "Client")` does, can't be seen here."""

import ast
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import platform_api

type Through = Literal["OutsideClient", "another client", "no client"]
"""no client: httpx's own functions and transports, or another HTTP library."""

CLIENTS: dict[str, Through] = {
    "OutsideClient": "OutsideClient",
    "AsyncClient": "another client",
    "Client": "another client",
}
HTTPX_SENDERS = {
    *("AsyncHTTPTransport", "HTTPTransport", "stream", "request"),
    *("get", "post", "put", "patch", "delete", "head", "options", "*"),
}
LIBRARIES = {"aiohttp", "httpcore", "requests", "urllib3", "urllib.request", "http.client"}


@dataclass(frozen=True)
class HttpUse:
    module: str
    function: str
    through: Through
    defines: bool
    """It is only the base of a class, whose own name counts wherever that is used."""


def platform_sources() -> dict[str, str]:
    root = Path(platform_api.__file__).parent
    return {file.relative_to(root).as_posix(): file.read_text() for file in root.rglob("*.py")}


def http_uses(sources: Mapping[str, str]) -> set[HttpUse]:
    trees = {module: ast.parse(source) for module, source in sources.items()}
    clients = _client_names(trees.values())
    found: set[HttpUse] = set()
    for module, tree in trees.items():
        imported = _imported_names(tree)
        for node, parent, function in _running_code(tree, tree, "module"):
            if (through := _through(node, parent, clients, imported)) is not None:
                defines = isinstance(parent, ast.ClassDef) and node in parent.bases
                found.add(HttpUse(module, function, through, defines))
    return found


def _through(
    node: ast.AST, parent: ast.AST, clients: Mapping[str, Through], imported: Mapping[str, str]
) -> Through | None:
    match node:
        case ast.Import() | ast.ImportFrom():
            origins = [origin for _, origin in _imports(node)]
            sends = any(_is_httpx_sender(origin) or _in_a_library(origin) for origin in origins)
        case ast.Name() | ast.Attribute() if (client := clients.get(_name(node))) is not None:
            return client
        case ast.Name():
            passed_on = not isinstance(parent, ast.Attribute)
            sends = passed_on and _origin(node, imported) == "httpx"
        case ast.Attribute(attr="handle_async_request" | "handle_request"):
            sends = True
        case ast.Attribute():
            origin = _origin(node, imported)
            sends = origin in LIBRARIES or _is_httpx_sender(origin)
        case _:
            sends = False
    return "no client" if sends else None


def _is_httpx_sender(origin: str) -> bool:
    return origin.startswith("httpx.") and origin.split(".")[-1] in HTTPX_SENDERS


def _in_a_library(origin: str) -> bool:
    return any(f"{origin}.".startswith(f"{library}.") for library in LIBRARIES)


def _client_names(trees: Iterable[ast.AST]) -> dict[str, Through]:
    """Every name a client class goes by, in any module."""
    renames = [pair for tree in trees for node in ast.walk(tree) for pair in _renames(node)]
    names = dict(CLIENTS)
    known = 0
    while known < len(names):
        known = len(names)
        for new, old in renames:
            if new and old in names:
                names.setdefault(new, names[old])
    return names


def _renames(node: ast.AST) -> list[tuple[str, str]]:
    """Each name the node gives, with the name it was made from."""
    match node:
        case ast.ImportFrom(names=names):
            return [(alias.asname or alias.name, alias.name) for alias in names]
        case ast.ClassDef(name=name, bases=bases):
            return [(name, _name(base)) for base in bases]
        case ast.Assign(targets=targets, value=value):
            return [(_name(target), _name(value)) for target in targets]
        case ast.AnnAssign(target=target, value=value) | ast.NamedExpr(target=target, value=value):
            return [(_name(target), _name(value))]
        case _:
            return []


def _name(node: ast.AST | None) -> str:
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
        case _:
            return ""


def _imports(node: ast.AST) -> list[tuple[str, str]]:
    """Each name an import gives, with the full name of what it stands for."""
    match node:
        case ast.Import(names=names):
            return [(alias.asname or alias.name, alias.name) for alias in names]
        case ast.ImportFrom(module=module, names=names, level=level):
            source = "." * level + (module or "")
            return [(alias.asname or alias.name, f"{source}.{alias.name}") for alias in names]
        case _:
            return []


def _imported_names(tree: ast.AST) -> dict[str, str]:
    found: dict[str, str] = {}
    for name, origin in (pair for node in ast.walk(tree) for pair in _imports(node)):
        first = name.split(".")[0]
        found[first] = origin if first == name else first
    return found


def _origin(node: ast.AST, imported: Mapping[str, str]) -> str:
    match node:
        case ast.Name(id=name):
            return imported.get(name, "")
        case ast.Attribute(value=value, attr=attr):
            return f"{_origin(value, imported)}.{attr}"
        case _:
            return ""


def _running_code(
    node: ast.AST, parent: ast.AST, function: str, *, in_a_type: bool = False
) -> Iterator[tuple[ast.AST, ast.AST, str]]:
    """Each node outside a type annotation, with its parent and the function it sits in."""
    if isinstance(node, ast.Call):
        in_a_type = False
    if not in_a_type:
        yield node, parent, function
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        function = node.name
    for field, value in ast.iter_fields(node):
        is_type = in_a_type or field in {"annotation", "returns"}
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, ast.AST):
                yield from _running_code(child, node, function, in_a_type=is_type)
