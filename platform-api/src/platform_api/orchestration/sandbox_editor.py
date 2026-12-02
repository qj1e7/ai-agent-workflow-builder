"""The one port to the sandbox n8n's editor on a laptop (ADR 0058, decision 3).

The sandbox n8n sits on internal networks only, and Docker publishes no port from an internal
network. So deploy/compose.simulation-editor.yaml runs this beside it, on the sandbox's network and
on one network of its own, whose port Docker publishes on 127.0.0.1 alone. It listens only at its
address on that network of its own, so nothing in the sandbox can open it, and it passes bytes to
and from the one address it was given, n8n's editor, and nowhere else. It reads no setting, holds
no key and reads nothing it passes on.

    python -I -m platform_api.orchestration.sandbox_editor \
        --listen sandbox-editor:5678 --to n8n:5678
"""

import argparse
import asyncio
import contextlib
import logging
import socket
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

MAX_CONNECTIONS: Final = 64
"""A browser opens a few at a time. More waiting at once is something else, and is closed."""
IDLE_SECONDS: Final = 600.0
"""A connection quiet this long in both directions is closed. n8n's editor keeps its push
connection alive well inside it."""
CONNECT_SECONDS: Final = 10.0
CHUNK: Final = 65536

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Address:
    host: str
    port: int


def address(text: str) -> Address:
    host, sep, port = text.rpartition(":")
    if not sep or not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise argparse.ArgumentTypeError(f"{text!r} is not host:port")
    return Address(host, int(port))


class Forward:
    """Each connection to `listen` is joined to a new connection to `target`."""

    def __init__(
        self,
        target: Address,
        *,
        limit: int = MAX_CONNECTIONS,
        idle: float = IDLE_SECONDS,
    ) -> None:
        self._target = target
        self._limit = limit
        self._idle = idle
        self._open = 0

    async def serve(self, listen: Address) -> asyncio.Server:
        """Listens at the listen host's own address, never on every address."""
        host = socket.gethostbyname(listen.host)
        return await asyncio.start_server(self.handle, host, listen.port)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._open >= self._limit:
            log.warning("closed a connection: %d already open", self._open)
            await _close(writer)
            return
        self._open += 1
        try:
            try:
                upstream = await asyncio.wait_for(
                    asyncio.open_connection(self._target.host, self._target.port),
                    CONNECT_SECONDS,
                )
            except (OSError, TimeoutError) as error:
                log.warning("the editor did not answer: %s", type(error).__name__)
                return
            up_reader, up_writer = upstream
            try:
                await asyncio.gather(self._pipe(reader, up_writer), self._pipe(up_reader, writer))
            finally:
                await _close(up_writer)
        finally:
            self._open -= 1
            await _close(writer)

    async def _pipe(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Copies one direction until it ends, then ends it on the other side too, so the other
        direction can still finish its answer."""
        try:
            while data := await asyncio.wait_for(reader.read(CHUNK), self._idle):
                writer.write(data)
                await writer.drain()
        except OSError, TimeoutError:
            writer.close()
            return
        with contextlib.suppress(OSError):
            if writer.can_write_eof():
                writer.write_eof()
            else:
                writer.close()


async def _close(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()


async def _run(listen: Address, target: Address) -> None:
    server = await Forward(target).serve(listen)
    where = ", ".join(str(s.getsockname()) for s in server.sockets)
    log.info("passing %s to %s:%d", where, target.host, target.port)
    async with server:
        await server.serve_forever()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -I -m platform_api.orchestration.sandbox_editor",
        description="Passes one port to the sandbox n8n's editor, and nothing else.",
    )
    parser.add_argument("--listen", type=address, required=True, help="host:port to listen at")
    parser.add_argument("--to", type=address, required=True, help="n8n's editor, host:port")
    args = parser.parse_args(argv)
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run(args.listen, args.to))
    return 0


if __name__ == "__main__":
    sys.exit(main())
