"""Where the runtime's code sends HTTP itself, whatever the client is called there.

A client class counts by its own name, by one an import or an assignment gives it, and by the name
of a class made from it, in any module, called or only passed on. A type annotation sends nothing,
so it is left out. A name built from text, as `getattr(module, "Cli" + "ent")` does, can't be seen
here. LangChain's own model classes aren't clients: LangChain tells `CallsSeen` of each call."""

import ast
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

import agent_runtime

RECORDED = "OutsideClient"
CLIENTS = frozenset(
    {"Client", "AsyncClient", "Anthropic", "AsyncAnthropic", "OpenAI", "AsyncOpenAI"}
)
"""httpx's and httpx2's clients, and the AI providers' own, which LangChain doesn't see."""
SENDERS = {
    *("HTTPTransport", "AsyncHTTPTransport", "stream", "request"),
    *("get", "post", "put", "patch", "delete", "head", "options", "*"),
}
LIBRARIES = {"aiohttp", "httpcore", "requests", "urllib3", "urllib.request", "http.client"}


def runtime_sources() -> dict[str, str]:
    root = Path(agent_runtime.__file__).parent
    return {file.relative_to(root).as_posix(): file.read_text() for file in root.rglob("*.py")}


def unrecorded(sources: Mapping[str, str]) -> set[str]:
    """Each `module function` that sends HTTP through anything but the recorded client."""
    trees = {module: ast.parse(source) for module, source in sources.items()}
    clients = _names_of_clients(trees.values())
    return {
        f"{module} {function}"
        for module, tree in trees.items()
        for imported in [_imported_names(tree)]
        for node, parent, function in _running_code(tree, tree, "module")
        if _sends(node, parent, clients, imported)
    }


def _sends(node: ast.AST, parent: ast.AST, clients: set[str], imported: Mapping[str, str]) -> bool:
    match node:
        case ast.Import() | ast.ImportFrom():
            return any(_is_a_sender(origin) for _, origin in _imports(node))
        case ast.Name() | ast.Attribute() if _name(node) in clients:
            return True
        case ast.Name():
            # The module itself handed on, as `fetch(httpx)` does.
            handed_on = not isinstance(parent, ast.Attribute)
            return handed_on and _origin(node, imported) in {"httpx", "httpx2"}
        case ast.Attribute(attr="handle_request" | "handle_async_request"):
            return True
        case ast.Attribute():
            return _is_a_sender(_origin(node, imported))
        case _:
            return False


def _is_a_sender(origin: str) -> bool:
    library, _, name = origin.rpartition(".")
    return (library in {"httpx", "httpx2"} and name in SENDERS) or any(
        f"{origin}.".startswith(f"{known}.") for known in LIBRARIES
    )


def _names_of_clients(trees: Iterable[ast.AST]) -> set[str]:
    """Every name an unrecorded client goes by, in any module."""
    renames = [pair for tree in trees for node in ast.walk(tree) for pair in _renames(node)]
    names = set(CLIENTS)
    known = 0
    while known < len(names):
        known = len(names)
        names |= {new for new, old in renames if new and old in names}
    return names - {RECORDED}


def _renames(node: ast.AST) -> list[tuple[str, str]]:
    """Each name the node gives, with the name it was made from."""
    match node:
        case ast.ImportFrom(names=names):
            return [(alias.asname or alias.name, alias.name) for alias in names]
        case ast.ClassDef(name=name, bases=bases) if name != RECORDED:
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
    in_a_type = in_a_type and not isinstance(node, ast.Call)
    if not in_a_type:
        yield node, parent, function
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        function = node.name
    for field, value in ast.iter_fields(node):
        is_type = in_a_type or field in {"annotation", "returns"}
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, ast.AST):
                yield from _running_code(child, node, function, in_a_type=is_type)
