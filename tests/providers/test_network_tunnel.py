"""Offline checks for bounded SSH proxy handshakes."""
import unittest
from unittest.mock import Mock, patch

from fruitfly_agent.network.policy import Route
from fruitfly_agent.network.tunnel import socket_factory


class TunnelTests(unittest.TestCase):
    def test_connect_read_leaves_remote_banner_for_ssh(self):
        proxy = Mock()
        incoming = iter(bytes((byte,)) for byte in b'HTTP/1.1 200 OK\r\n\r\nSSH-2.0-server\r\n')
        proxy.recv.side_effect = lambda size: next(incoming)
        with patch('socket.create_connection', return_value=proxy) as connect:
            dial = socket_factory(Route('proxy', 'http://127.0.0.1:7897'))
            self.assertIs(dial('ssh.example', 22, 2), proxy)
        connect.assert_called_once_with(('127.0.0.1', 7897), timeout=2)
        proxy.sendall.assert_called_once_with(b'CONNECT ssh.example:22 HTTP/1.1\r\nHost: ssh.example:22\r\n\r\n')
        self.assertEqual(next(incoming), b'S')
        proxy.close.assert_not_called()

    def test_rejected_proxy_closes_socket_without_direct_retry(self):
        proxy = Mock()
        incoming = iter(bytes((byte,)) for byte in b'HTTP/1.1 407 Rejected\r\n\r\n')
        proxy.recv.side_effect = lambda size: next(incoming)
        with patch('socket.create_connection', return_value=proxy) as connect:
            dial = socket_factory(Route('proxy', 'http://127.0.0.1:7897'))
            with self.assertRaisesRegex(OSError, 'rejected'):
                dial('ssh.example', 22, 2)
        connect.assert_called_once()
        proxy.close.assert_called_once()

    def test_socks_reads_fragmented_reply_and_preserves_payload(self):
        proxy = Mock()
        incoming = bytearray(b'\x05\x00\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x16SSH')

        def recv(size):
            first = bytes(incoming[:min(size, 1)])
            del incoming[:len(first)]
            return first

        proxy.recv.side_effect = recv
        with patch('socket.create_connection', return_value=proxy):
            dial = socket_factory(Route('proxy', 'socks5://127.0.0.1:7897'))
            self.assertIs(dial('ssh.example', 22, 2), proxy)
        self.assertEqual(incoming, b'SSH')
        self.assertEqual(proxy.sendall.call_args_list[1].args[0],
                         b'\x05\x01\x00\x03\x0bssh.example\x00\x16')
