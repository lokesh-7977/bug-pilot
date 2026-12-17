"""The only way out for the tested browser.

Request routing does not see redirect hops, and a name can resolve to another address between a
check and its use. So Chromium sends every connection to this SOCKS5 proxy, which resolves the
name, decides on the resulting address, and connects to that same address.
"""
import asyncio
import base64
import hashlib
import ipaddress
import socket
import ssl
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from bugpilot_core.config import Settings
from bugpilot_core.security import (
    DOCKER_HOST,
    LOOPBACK_HOSTS,
    PolicyError,
    SiteNotFound,
    bare_host,
    origin,
    own_service,
    service_urls,
)

CONNECT_SECONDS = 8
REFUSED, UNREACHABLE, GRANTED = 2, 4, 0
Address = ipaddress.IPv4Address | ipaddress.IPv6Address


@dataclass(frozen=True)
class Certificate:
    key: str
    starts: datetime
    ends: datetime


def _address(value: str) -> Address:
    found = ipaddress.ip_address(value.split("%")[0])
    mapped = found.ipv4_mapped if isinstance(found, ipaddress.IPv6Address) else None
    return mapped or found


async def _lookup(host: str, port: int) -> list[Address]:
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    return list(dict.fromkeys(_address(str(item[4][0])) for item in found))


async def resolve(host: str, port: int) -> list[Address]:
    """Inside a container, localhost also means the computer that runs the container."""
    if host not in LOOPBACK_HOSTS:
        return await _lookup(host, port)
    return [_address("127.0.0.1"), _address("::1"), *await _lookup(DOCKER_HOST, port)]


class Gate:
    """Let the browser reach the tested site and public addresses, and nothing else.

    A page may use the private network only to reach the host being tested, and only when that
    host was already private at the start. BugPilot's own database, queue and vector store are
    always refused, and so are link-local addresses, where cloud machines keep credentials.
    """

    def __init__(self, url: str, settings: Settings):
        parsed = urlsplit(origin(url))
        self.host, self.port = parsed.hostname or "", parsed.port or 80
        self.settings = settings
        self.private = False
        self.services: set[Address] = set()
        self.address = ""
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        for service in service_urls(self.settings):
            host = urlsplit(service).hostname or ""
            if host not in LOOPBACK_HOSTS:
                self.services.update(await _lookup(host, 0))
        found = await resolve(self.host, self.port)
        if not found:
            raise SiteNotFound("No site was found at this address")
        self.private = not any(address.is_global for address in found)
        if not any(self._allowed(self.host, self.port, address) for address in found):
            raise PolicyError("BugPilot may not open this address")
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.address = f"socks5://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        for writer in list(self._writers):
            writer.close()

    def _same_host(self, host: str) -> bool:
        if self.host in LOOPBACK_HOSTS:
            return host in LOOPBACK_HOSTS
        return bare_host(host) == bare_host(self.host)

    def _allowed(self, host: str, port: int, address: Address) -> bool:
        if address.is_link_local or address.is_multicast or address.is_unspecified:
            return False
        if address in self.services or own_service(host, port, self.settings):
            return False
        return address.is_global or (self.private and self._same_host(host))

    async def _connect(
        self, host: str, port: int,
    ) -> tuple[int, asyncio.StreamReader | None, asyncio.StreamWriter | None]:
        allowed = [address for address in await resolve(host, port)
                   if self._allowed(host, port, address)]
        for address in allowed:
            try:
                async with asyncio.timeout(CONNECT_SECONDS):
                    reader, writer = await asyncio.open_connection(str(address), port)
                return GRANTED, reader, writer
            except (OSError, TimeoutError):
                continue
        return (UNREACHABLE if allowed else REFUSED), None, None

    async def certificate(self) -> Certificate | None:
        """Read the tested site's certificate without judging it. Chromium does the judging."""
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        addresses = [address for address in await resolve(self.host, self.port)
                     if self._allowed(self.host, self.port, address)]
        for attempt, address in enumerate(addresses * 3):
            # Servers may drop connections that follow each other quickly.
            await asyncio.sleep(0.5 if attempt else 0)
            with suppress(OSError, TimeoutError, ValueError):
                async with asyncio.timeout(CONNECT_SECONDS):
                    _, writer = await asyncio.open_connection(
                        str(address), self.port, ssl=context, server_hostname=self.host,
                    )
                encoded = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
                writer.close()
                found = x509.load_der_x509_certificate(encoded)
                key = found.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
                return Certificate(
                    base64.b64encode(hashlib.sha256(key).digest()).decode(),
                    found.not_valid_before_utc, found.not_valid_after_utc,
                )
        return None

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        upstream: asyncio.StreamWriter | None = None
        try:
            host, port = await self._handshake(reader, writer)
            reply, remote, upstream = await self._connect(host, port)
            writer.write(bytes([5, reply, 0, 1]) + bytes(6))
            await writer.drain()
            if remote and upstream:
                self._writers.add(upstream)
                await asyncio.gather(_pipe(reader, upstream), _pipe(remote, writer))
        except (OSError, ValueError, asyncio.IncompleteReadError):
            pass
        finally:
            for item in (writer, upstream):
                if item:
                    self._writers.discard(item)
                    with suppress(OSError):
                        item.close()

    @staticmethod
    async def _handshake(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
    ) -> tuple[str, int]:
        version, methods = await reader.readexactly(2)
        await reader.readexactly(methods)
        if version != 5:
            raise ValueError("Not a SOCKS5 client")
        writer.write(b"\x05\x00")
        _, command, _, kind = await reader.readexactly(4)
        if command != 1:
            raise ValueError("Only outgoing connections are supported")
        if kind == 3:
            host = (await reader.readexactly((await reader.readexactly(1))[0])).decode("ascii")
        else:
            host = str(ipaddress.ip_address(await reader.readexactly(4 if kind == 1 else 16)))
        return host.lower().rstrip("."), int.from_bytes(await reader.readexactly(2))


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with suppress(OSError):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    with suppress(OSError):
        writer.close()
