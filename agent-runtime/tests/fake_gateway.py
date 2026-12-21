"""A fake OpenAI-compatible model gateway on a real local socket, for timing tests.

The runtime reaches it through its own HTTP model client, the address guard included, the way it
reaches the AI Singapore gateway (ADR 0048). It answers `POST /v1/chat/completions` with a tool
call in the shape the request asks for, and can fail the way a gateway can: wait before the
first byte, wait between the headers and the body, send the body in slow pieces, drop the
connection, or answer an error status. `refused_address` stands for a gateway that refuses the
connection and `unanswered_address` for one that never accepts it.

It counts every request it reads, so a test sees retries that no log shows. Nothing here reaches
the internet, and the key a test sends is never checked or kept."""

import json
import socket
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any, Literal

type FaultKind = Literal["ok", "first_byte", "body", "trickle", "drop", "status"]
LEAD = "lead"
"""The tool name `Seen` gives a request that offers several tools and forces none, as the AI-led
Planner's turn does."""
PIECES = 8
"""How many pieces a trickled body comes in."""


@dataclass(frozen=True)
class Fault:
    """What the gateway does with one request. `seconds` is the wait before the first byte, before
    the body, between pieces of the body, before dropping the connection or before the status."""

    kind: FaultKind = "ok"
    seconds: float = 0.0
    status: int = 0

    def __str__(self) -> str:
        match self.kind:
            case "ok":
                return "answers at once"
            case "first_byte":
                return f"first byte after {self.seconds:g} s"
            case "body":
                return f"headers at once, body after {self.seconds:g} s"
            case "trickle":
                return f"body in {PIECES} pieces, {self.seconds:g} s apart"
            case "drop":
                return f"drops the connection after {self.seconds:g} s"
            case "status":
                return f"{self.status} after {self.seconds:g} s"


OK = Fault()


@dataclass(frozen=True)
class Seen:
    number: int
    """1 for the first request the gateway read, and so on."""
    tool: str
    """The tool the request forces, or LEAD."""
    at: float
    """time.monotonic() when the request was read."""
    size: int
    """The request body's bytes."""


type Plan = Callable[[Seen], Fault]


def always(fault: Fault) -> Plan:
    return lambda _: fault


def first_then(first: Fault, rest: Fault) -> Plan:
    """`first` for the first request, `rest` for every later one."""
    return lambda seen: first if seen.number == 1 else rest


def by_tool(faults: Mapping[str, Fault], otherwise: Fault = OK) -> Plan:
    return lambda seen: faults.get(seen.tool, otherwise)


@dataclass
class FakeGateway:
    """`answers` maps a tool name to the arguments the gateway calls it with. A request that
    offers several tools gets a call of `lead`, one of `answers`' names."""

    answers: Mapping[str, Mapping[str, Any]]
    plan: Plan = field(default=always(OK))
    lead: str | None = None
    seen: list[Seen] = field(default_factory=list[Seen])
    _socket: socket.socket | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def base_url(self) -> str:
        assert self._socket is not None
        return f"http://127.0.0.1:{self._socket.getsockname()[1]}/v1"

    def __enter__(self) -> FakeGateway:
        self._socket = socket.create_server(("127.0.0.1", 0), backlog=64)
        self._socket.settimeout(0.2)
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._socket is not None:
            self._socket.close()

    def tools(self) -> list[str]:
        with self._lock:
            return [s.tool for s in self.seen]

    def _accept(self) -> None:
        assert self._socket is not None
        while not self._stop.is_set():
            try:
                connection, _ = self._socket.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection: socket.socket) -> None:
        with connection:
            reader = connection.makefile("rb")
            while not self._stop.is_set():
                read = _read_request(reader)
                if read is None:
                    return
                body = read
                with self._lock:
                    seen = Seen(len(self.seen) + 1, _tool_of(body), time.monotonic(), len(body))
                    self.seen.append(seen)
                try:
                    if not self._answer(connection, seen, json.loads(body)):
                        return
                except OSError:
                    # The client gave up, as a runtime past its timeout does.
                    return

    def _answer(self, connection: socket.socket, seen: Seen, body: dict[str, Any]) -> bool:
        """Answers one request, and says whether the connection stays open."""
        fault = self.plan(seen)
        if fault.kind == "drop":
            self._stop.wait(fault.seconds)
            connection.shutdown(socket.SHUT_RDWR)
            return False
        if fault.kind == "status":
            self._stop.wait(fault.seconds)
            connection.sendall(_response(fault.status, _error(fault.status)))
            return True
        name = self.lead if seen.tool == LEAD else seen.tool
        arguments = self.answers.get(name or "", {})
        reply = _response(200, _completion(name or "none", arguments, str(body.get("model"))))
        head, _, rest = reply.partition(b"\r\n\r\n")
        head += b"\r\n\r\n"
        match fault.kind:
            case "first_byte":
                self._stop.wait(fault.seconds)
                connection.sendall(reply)
            case "body":
                connection.sendall(head)
                self._stop.wait(fault.seconds)
                connection.sendall(rest)
            case "trickle":
                connection.sendall(head)
                size = -(-len(rest) // PIECES)
                for start in range(0, len(rest), size):
                    self._stop.wait(fault.seconds)
                    connection.sendall(rest[start : start + size])
            case _:
                connection.sendall(reply)
        return True


def _read_request(reader: Any) -> bytes | None:
    """The body of the next request on the connection, or None once the client closed it."""
    length = 0
    line = reader.readline()
    if not line:
        return None
    while True:
        line = reader.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        name, _, value = line.decode("latin-1").partition(":")
        if name.strip().lower() == "content-length":
            length = int(value.strip())
    return reader.read(length)


def _tool_of(body: bytes) -> str:
    asked: dict[str, Any] = json.loads(body)
    choice = asked.get("tool_choice")
    if isinstance(choice, dict):
        return str(choice.get("function", {}).get("name"))
    return LEAD if asked.get("tools") else "text"


def _completion(name: str, arguments: Mapping[str, Any], model: str) -> dict[str, Any]:
    said = json.dumps(arguments)
    return {
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_fake",
                            "type": "function",
                            "function": {"name": name, "arguments": said},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": len(said) // 4, "total_tokens": 1},
    }


ERRORS: Mapping[int, tuple[str, str]] = {
    429: ("rate_limit_error", "Too many requests. Slow down."),
    500: ("api_error", "Internal server error."),
    502: ("api_error", "Bad gateway."),
    503: ("overloaded_error", "Overloaded."),
    504: ("api_error", "The upstream model did not answer in time."),
}


def _error(status: int) -> dict[str, Any]:
    kind, message = ERRORS.get(status, ("invalid_request_error", "Refused."))
    return {"error": {"type": kind, "message": message, "code": str(status)}}


def _response(status: int, body: Mapping[str, Any]) -> bytes:
    content = json.dumps(body).encode()
    head = (
        f"HTTP/1.1 {status} {'OK' if status == 200 else 'Error'}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(content)}\r\n"
        "Connection: keep-alive\r\n\r\n"
    )
    return head.encode() + content


@contextmanager
def refused_address() -> Generator[str]:
    """An address where nothing listens, so each connection is refused at once."""
    with socket.create_server(("127.0.0.1", 0)) as spare:
        port = spare.getsockname()[1]
    yield f"http://127.0.0.1:{port}/v1"


@contextmanager
def unanswered_address() -> Generator[str]:
    """An address that never accepts a connection: its queue is full, so Linux drops each new
    connection's first packet and the client waits out its connect timeout."""
    with socket.socket() as listening:
        listening.bind(("127.0.0.1", 0))
        listening.listen(0)
        port = listening.getsockname()[1]
        fillers: list[socket.socket] = []
        try:
            for _ in range(3):
                filler = socket.socket()
                filler.setblocking(False)
                with suppress(BlockingIOError):
                    filler.connect(("127.0.0.1", port))
                fillers.append(filler)
            time.sleep(0.2)
            yield f"http://127.0.0.1:{port}/v1"
        finally:
            for filler in fillers:
                filler.close()
