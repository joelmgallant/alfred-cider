import json
import re
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cider_client import (
    HTTP,
    OFFLINE,
    SCOPE,
    TIMEOUT,
    UNAUTHORIZED,
    CiderClient,
    CiderError,
    catalog_search_path,
    classify_http_error,
    library_search_path,
)

CIDER_ALLOWED_QUERY = re.compile(r"[A-Za-z0-9/_.~$=&%,:+*\[\]-]*")


class StubHandler(BaseHTTPRequestHandler):
    status = 200
    body = b"{}"
    delay_seconds = 0.0
    received = []

    def _respond(self):
        length = int(self.headers.get("Content-Length") or 0)
        StubHandler.received.append(
            {
                "method": self.command,
                "path": self.path,
                "apptoken": self.headers.get("apptoken"),
                "content_type": self.headers.get("Content-Type"),
                "body": self.rfile.read(length),
            }
        )
        time.sleep(StubHandler.delay_seconds)
        try:
            self.send_response(StubHandler.status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(StubHandler.body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    do_GET = _respond
    do_POST = _respond

    def log_message(self, *args):
        pass


def unused_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class PathBuilderTests(unittest.TestCase):
    def test_library_path_percent_encodes_the_term(self):
        self.assertEqual(
            library_search_path("don't stop", 8),
            "/api/v2/amapi/raw/v1/me/library/search"
            "?term=don%27t%20stop&types=library-songs&limit=8",
        )

    def test_library_query_only_uses_characters_cider_accepts(self):
        path = library_search_path("AC/DC & Björk's #1?", 8)
        query = path.split("?", 1)[1]
        self.assertIsNotNone(CIDER_ALLOWED_QUERY.fullmatch(query))

    def test_catalog_path(self):
        self.assertEqual(
            catalog_search_path("never gonna", 15),
            "/api/v2/amapi/search?term=never%20gonna&types=songs&limit=15",
        )


class ClassifyHttpErrorTests(unittest.TestCase):
    def test_unauthorized_token(self):
        error = classify_http_error(403, '{"error":"UNAUTHORIZED_APP_TOKEN"}')
        self.assertEqual(error.kind, UNAUTHORIZED)

    def test_insufficient_scope_keeps_cider_message(self):
        body = '{"error":{"code":"INSUFFICIENT_SCOPE","message":"Required scope: playback"}}'
        error = classify_http_error(403, body)
        self.assertEqual((error.kind, error.message), (SCOPE, "Required scope: playback"))

    def test_other_structured_error_uses_message(self):
        body = '{"error":{"code":"AMAPI_ERROR","message":"Apple Music request failed"}}'
        error = classify_http_error(502, body)
        self.assertEqual((error.kind, error.message), (HTTP, "Apple Music request failed"))

    def test_structured_error_without_message_falls_back_to_code(self):
        error = classify_http_error(500, '{"error":{"code":"AMAPI_ERROR"}}')
        self.assertEqual((error.kind, error.message), (HTTP, "AMAPI_ERROR"))

    def test_non_json_body(self):
        error = classify_http_error(500, "<html>oops</html>")
        self.assertEqual((error.kind, error.message), (HTTP, "Cider returned HTTP 500"))


class CiderClientTests(unittest.TestCase):
    def setUp(self):
        StubHandler.status = 200
        StubHandler.body = b'{"data": {"results": {}}}'
        StubHandler.delay_seconds = 0.0
        StubHandler.received = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.client = CiderClient("secret-token", base_url=base_url, timeout=0.5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_search_sends_token_and_returns_parsed_json(self):
        response = self.client.search_catalog("never gonna", 15)
        self.assertEqual(response, {"data": {"results": {}}})
        request = StubHandler.received[0]
        self.assertEqual(request["method"], "GET")
        self.assertEqual(request["apptoken"], "secret-token")
        self.assertEqual(request["path"], catalog_search_path("never gonna", 15))

    def test_search_library_hits_raw_passthrough(self):
        self.client.search_library("rick", 8)
        self.assertEqual(StubHandler.received[0]["path"], library_search_path("rick", 8))

    def test_playback_posts_type_and_id_as_json(self):
        StubHandler.body = b'{"status":"ok"}'
        self.client.playback("next", "songs", "1000000001")
        request = StubHandler.received[0]
        self.assertEqual(request["method"], "POST")
        self.assertEqual(request["path"], "/api/v1/playback/play-next")
        self.assertEqual(request["content_type"], "application/json")
        self.assertEqual(json.loads(request["body"]), {"type": "songs", "id": "1000000001"})

    def test_playback_action_paths(self):
        StubHandler.body = b'{"status":"ok"}'
        self.client.playback("play", "songs", "1")
        self.client.playback("later", "songs", "1")
        paths = [request["path"] for request in StubHandler.received]
        self.assertEqual(paths, ["/api/v1/playback/play-item", "/api/v1/playback/play-later"])

    def test_403_raises_unauthorized(self):
        StubHandler.status = 403
        StubHandler.body = b'{"error":"UNAUTHORIZED_APP_TOKEN"}'
        with self.assertRaises(CiderError) as caught:
            self.client.search_catalog("x", 1)
        self.assertEqual(caught.exception.kind, UNAUTHORIZED)

    def test_slow_response_raises_timeout(self):
        StubHandler.delay_seconds = 1.5
        with self.assertRaises(CiderError) as caught:
            self.client.search_catalog("x", 1)
        self.assertEqual(caught.exception.kind, TIMEOUT)

    def test_non_json_success_raises_http(self):
        StubHandler.body = b"not json"
        with self.assertRaises(CiderError) as caught:
            self.client.search_catalog("x", 1)
        self.assertEqual(caught.exception.kind, HTTP)

    def test_nothing_listening_raises_offline(self):
        client = CiderClient("t", base_url=f"http://127.0.0.1:{unused_port()}", timeout=0.5)
        with self.assertRaises(CiderError) as caught:
            client.search_catalog("x", 1)
        self.assertEqual(caught.exception.kind, OFFLINE)


if __name__ == "__main__":
    unittest.main()
