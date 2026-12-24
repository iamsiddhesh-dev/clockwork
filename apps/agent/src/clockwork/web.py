"""Reading a page at an address somebody else gave: a portfolio link typed at
setup, where a job posting says it is.

The address may be anything, and it is this server that asks, so what only
this server can reach must stay out of it: the machine itself, the network it
is on, a cloud's metadata service. A name is looked up here, refused if any of
its addresses is an inside one, and the connection goes to the address that
was looked at, since a second lookup could answer differently. Each redirect
is a new request and is checked again.

Nor may a page hold a worker or fill its memory: it is cut at `MAX_BYTES` and
given up on after `MAX_SECONDS`.

See docs/adr/0025-pages-others-name.md.
"""

import ipaddress
import socket
import time
from collections.abc import Iterator

import httpx

MAX_BYTES = 2_000_000
MAX_SECONDS = 20.0


def _addresses(host: str, port: int) -> list[str]:
    try:
        # As typed, an address can be written in ways only the resolver
        # undoes: 2130706433 and 0x7f.1 are both 127.0.0.1.
        found = {str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as exc:
        raise httpx.ConnectError(f"no address for {host}") from exc
    for address in found:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast:
            raise httpx.ConnectError(f"{host} is not on the public internet")
    # The older kind first: not every host this runs on has the newer.
    return sorted(found, key=lambda a: ":" in a)


class _Cut(httpx.SyncByteStream):
    def __init__(self, stream: httpx.SyncByteStream, until: float):
        self._stream, self._until = stream, until

    def __iter__(self) -> Iterator[bytes]:
        left = MAX_BYTES
        for chunk in self._stream:
            if time.monotonic() > self._until:
                raise httpx.ReadTimeout("the page took too long")
            yield chunk[:left]
            left -= len(chunk)
            if left <= 0:
                return

    def close(self) -> None:
        self._stream.close()


class PublicOnly(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport | None = None):
        self._inner = inner or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        until = time.monotonic() + MAX_SECONDS
        host = request.url.host
        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        refused: httpx.ConnectError | httpx.ConnectTimeout | None = None
        for address in _addresses(host, port):
            try:
                response = self._inner.handle_request(
                    httpx.Request(
                        request.method,
                        request.url.copy_with(host=address),
                        headers=request.headers,  # with the Host it was asked for
                        stream=request.stream,
                        # The certificate is checked against the name.
                        extensions={**request.extensions, "sni_hostname": host},
                    )
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                refused = exc
                continue
            assert isinstance(response.stream, httpx.SyncByteStream)
            response.stream = _Cut(response.stream, until)
            return response
        assert refused is not None
        raise refused

    def close(self) -> None:
        self._inner.close()


def text_of(response: httpx.Response) -> str:
    """The page as text, whatever charset it claims to be in."""
    try:
        return response.text
    except (LookupError, ValueError, TypeError, AssertionError):  # one that is not for text
        return response.content.decode("utf-8", errors="replace")
