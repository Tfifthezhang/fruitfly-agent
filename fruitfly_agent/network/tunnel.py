"""Bounded TCP tunneling for a host-configured SSH connection."""
from collections.abc import Callable
import socket
import ssl
import time
from urllib.parse import urlsplit

from .policy import Route


def socket_factory(route: Route) -> Callable[[str, int, float], socket.socket] | None:
    if route.mode == 'direct':
        return None
    if route.mode == 'environment':
        raise ValueError('SSH requires direct routing or an explicit proxy')
    if route.username_env is not None:
        raise ValueError('Authenticated proxies are unavailable for SSH')
    if route.proxy_url is None:
        raise ValueError('SSH proxy route has no address')
    proxy = urlsplit(route.proxy_url)
    proxy_host, proxy_port = proxy.hostname, proxy.port
    if proxy_host is None or proxy_port is None:
        raise ValueError('SSH proxy requires a host and port')

    def connect(host: str, port: int, timeout: float) -> socket.socket:
        if not host or any(not char.isascii() or not (char.isalnum() or char in '.-:') for char in host):
            raise ValueError('Invalid SSH destination')
        authority = f'[{host}]:{port}' if ':' in host else f'{host}:{port}'
        deadline = time.monotonic() + timeout
        sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
        try:
            sock.settimeout(max(0.001, deadline - time.monotonic()))
            if proxy.scheme == 'https':
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=proxy_host)
            if proxy.scheme == 'socks5':
                _socks_connect(sock, host, port, deadline)
                sock.settimeout(timeout)
                return sock
            sock.sendall(f'CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n'.encode('ascii'))
            headers = bytearray()
            while not headers.endswith(b'\r\n\r\n'):
                if len(headers) >= 16384 or time.monotonic() >= deadline:
                    raise OSError('SSH proxy response exceeded its header or time limit')
                sock.settimeout(max(0.001, deadline - time.monotonic()))
                chunk = sock.recv(1)
                if not chunk:
                    raise OSError('SSH proxy closed the connection')
                headers.extend(chunk)
            status = bytes(headers).split(b'\r\n', 1)[0].split()
            if len(status) < 2 or status[0] not in {b'HTTP/1.0', b'HTTP/1.1'} or status[1] != b'200':
                raise OSError('SSH proxy rejected the tunnel')
            sock.settimeout(timeout)
            return sock
        except BaseException:
            sock.close()
            raise

    return connect

def _socks_connect(sock: socket.socket, host: str, port: int, deadline: float) -> None:
    import ipaddress

    def read(count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('SSH proxy handshake timed out')
            sock.settimeout(remaining)
            chunk = sock.recv(count - len(data))
            if not chunk:
                raise OSError('SSH proxy closed the connection')
            data.extend(chunk)
        return bytes(data)

    sock.sendall(b'\x05\x01\x00')
    if read(2) != b'\x05\x00':
        raise OSError('SSH SOCKS5 proxy did not accept unauthenticated access')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        name = host.encode('ascii')
        if len(name) > 255:
            raise ValueError('SSH destination name is too long')
        target = bytes((3, len(name))) + name
    else:
        target = bytes((1 if address.version == 4 else 4,)) + address.packed
    sock.sendall(b'\x05\x01\x00' + target + port.to_bytes(2, 'big'))
    response = read(4)
    if response[:3] != b'\x05\x00\x00' or response[3] not in (1, 3, 4):
        raise OSError('SSH SOCKS5 proxy rejected the tunnel')
    address_size = read(1)[0] if response[3] == 3 else (4 if response[3] == 1 else 16)
    read(address_size + 2)
