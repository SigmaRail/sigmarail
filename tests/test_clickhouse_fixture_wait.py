"""The test ClickHouse fixture waits for the host port, not only the healthcheck (#478)."""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import wait_for_clickhouse_http


class _Answers(BaseHTTPRequestHandler):
    calls = 0

    def do_GET(self):  # noqa: N802
        type(self).calls += 1
        if type(self).calls < 3:
            # Like Docker's proxy while only the 127.0.0.1 init server runs:
            # accept the connection, then close it without a response.
            self.close_connection = True
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        body = b"1\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_waits_through_dropped_connections_until_select_1_answers():
    _Answers.calls = 0
    server = HTTPServer(("127.0.0.1", 0), _Answers)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        wait_for_clickhouse_http(server.server_address[1], timeout=10, interval=0.01)
    finally:
        server.shutdown()
        server.server_close()
    assert _Answers.calls == 3


def test_gives_up_with_a_clear_error_when_nothing_answers():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(TimeoutError, match=f"port {port} did not answer SELECT 1"):
        wait_for_clickhouse_http(port, timeout=0.2, interval=0.05)
