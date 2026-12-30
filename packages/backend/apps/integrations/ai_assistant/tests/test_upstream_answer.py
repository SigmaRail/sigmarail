"""An answer from the MCP server always ends (#1254).

The MCP server answers some requests with an event stream that it holds open and feeds keep-alive
lines. The view that read such an answer never returned, and its thread kept its database connection.
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from apps.integrations.ai_assistant import views

KEEP_ALIVE_EVERY = 0.05
# The stand-in gives up by itself, so a client with no bound fails the test rather than hanging it.
STREAM_HELD_OPEN = 3.0

# Nothing here reads the database; the mark is for the fixtures every backend test runs with.
pytestmark = pytest.mark.django_db


class _HeldOpenStream(BaseHTTPRequestHandler):
    """Answers 200 at once, then one keep-alive line every 50 ms and never the end of the body."""

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if self.path == '/finished':
            body = b'{"jsonrpc":"2.0","id":1,"result":{}}'
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        closes = time.monotonic() + STREAM_HELD_OPEN
        try:
            while time.monotonic() < closes and not self.server.stopped.is_set():
                self.wfile.write(b': keep-alive\n\n')
                self.wfile.flush()
                time.sleep(KEEP_ALIVE_EVERY)
        except OSError:
            pass
        self.server.left_by_client = time.monotonic() < closes

    def log_message(self, *args):
        pass


@pytest.fixture
def mcp_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), _HeldOpenStream)
    server.daemon_threads = True
    server.stopped = threading.Event()
    server.left_by_client = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.stopped.set()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _url(server, path):
    return f'http://127.0.0.1:{server.server_address[1]}{path}'


def test_a_stream_the_mcp_server_holds_open_is_given_up_at_the_bound(mcp_server, monkeypatch):
    monkeypatch.setattr(views, 'UPSTREAM_ANSWER_SECONDS', 0.3)
    started = time.monotonic()
    with views.upstream_client() as client:
        with pytest.raises(httpx.ReadTimeout) as given_up:
            client.post(_url(mcp_server, '/mcp'), json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call'})
        took = time.monotonic() - started
    assert str(given_up.value) == 'The MCP server did not finish its answer in time'
    # At the bound or one keep-alive after it, and long before the stream would have closed.
    assert 0.3 <= took < 1.0
    # The connection to the MCP server is closed too, so its side of the stream ends.
    for _ in range(40):
        if mcp_server.left_by_client is not None:
            break
        time.sleep(0.05)
    assert mcp_server.left_by_client is True


def test_an_answer_that_ends_is_read_whole(mcp_server):
    with views.upstream_client() as client:
        response = client.post(_url(mcp_server, '/finished'), json={'jsonrpc': '2.0', 'id': 1, 'method': 'ping'})
    assert response.status_code == 200
    assert response.content == b'{"jsonrpc":"2.0","id":1,"result":{}}'
    assert response.json() == {'jsonrpc': '2.0', 'id': 1, 'result': {}}
