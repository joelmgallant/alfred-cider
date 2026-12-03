# Alfred Cider Song Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Update each task's **Status** line as you go. Delete this file when every task is Done.

**Goal:** An Alfred 5 workflow: type `cider <query>` to see library songs then Apple Music catalog songs, and press Enter / ⌘ / ⌥ to play now / play next / queue last in Cider.

**Architecture:** Three small Python modules. `cider_client.py` handles HTTP to Cider's local RPC server. `results.py` holds pure functions that turn responses into Alfred Script Filter JSON. `cider.py` is the CLI entry point that Alfred calls. A hand-written `info.plist` wires a Script Filter to one Run Script action (routed by an `action` variable) and a notification.

**Tech Stack:** Python 3.9 standard library only (`urllib`, `json`, `concurrent.futures`, `http.server` and `unittest` for tests). Alfred 5. Cider 4.0.25 RPC on `127.0.0.1:10767`.

**Spec:** `docs/superpowers/specs/2026-12-03-alfred-cider-design.md`

> **Build note (2026-12-03):** the code blocks for `src/cider.py` and the three test modules were synced to the code as built. Changes from the original plan: `search` checks query length before the token (so `search a` shows "Keep typing…" with no token, as Task 3 Step 5 expects); `play|next|later` turn unexpected exceptions into an "Unexpected error: …" notification line; four tests were added (52 in total, not 48).

## Global Constraints

- Interpreter: `/usr/bin/python3` (3.9.6). No `match`, no `X | Y` type unions, no third-party packages.
- Cider base URL: `http://127.0.0.1:10767`. Auth header: `apptoken`. HTTP timeout: 3 seconds.
- Catalog search: `GET /api/v2/amapi/search?term=…&types=songs&limit=…`
- Library search: `GET /api/v2/amapi/raw/v1/me/library/search?term=…&types=library-songs&limit=…`. The term must be encoded with `urllib.parse.quote(term, safe="")`.
- Playback: `POST /api/v1/playback/play-item|play-next|play-later` with body `{"type": …, "id": …}`. Ids must not contain `'` or `"`.
- Limits: 8 library songs, 15 catalog songs, minimum query length 2.
- Bundle id: `dev.joelgallant.alfred-cider`. Alfred variables: `cider_token`, `keyword` (default `cider`), and per-item `action`, `song_name`.
- `prefs.plist` (where Alfred stores the token) must never be committed.
- Run tests with `make test`, which runs `PYTHONPATH=src /usr/bin/python3 -m unittest discover -s tests -v`.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never use `--no-verify` and never amend.

## File Map

| File | Responsibility |
|---|---|
| `src/cider_client.py` | `CiderError`, error kinds, URL builders, `classify_http_error`, `CiderClient` (HTTP only) |
| `src/results.py` | Pure: extract songs, dedupe, build song and message items, `search_payload` |
| `src/cider.py` | CLI routing: `search`, `play|next|later`, `launch`, `configure` |
| `tests/test_cider_client.py` | URL builders, error classification, client against a local stub server |
| `tests/test_results.py` | Merge, dedupe, limits, item shapes, error items |
| `tests/test_cider.py` | CLI routing with a fake client |
| `tests/fixtures/*.json` | Response fixtures in Cider's v2 envelope |
| `info.plist` | Alfred workflow definition |
| `Makefile` | `test`, `lint`, `build`, `link`, `unlink` |
| `README.md` | Setup: token, link, usage |

---

### Task 1: Cider HTTP client

**Goal:** A tested HTTP client that sends the token, builds both search URLs correctly, and turns every failure into a `CiderError` with a kind.
**Success Criteria:** All `tests/test_cider_client.py` tests pass on `/usr/bin/python3`.
**Tests:** `tests/test_cider_client.py`
**Status:** Done

**Files:**
- Create: `Makefile`
- Create: `src/cider_client.py`
- Test: `tests/test_cider_client.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - Kind constants `OFFLINE = "offline"`, `TIMEOUT = "timeout"`, `UNAUTHORIZED = "unauthorized"`, `SCOPE = "scope"`, `HTTP = "http"`
  - `class CiderError(Exception)` with attributes `.kind: str` and `.message: str`
  - `library_search_path(term: str, limit: int) -> str`
  - `catalog_search_path(term: str, limit: int) -> str`
  - `classify_http_error(status: int, body_text: str) -> CiderError`
  - `class CiderClient(token: str, base_url: str = BASE_URL, timeout: float = TIMEOUT_SECONDS)` with methods `search_library(term, limit) -> dict`, `search_catalog(term, limit) -> dict`, `playback(action: str, media_type: str, media_id: str) -> dict`, where `action` is one of `"play"`, `"next"`, `"later"`. Each method raises `CiderError`.

- [ ] **Step 1: Create the Makefile test target**

`Makefile` (recipe lines are indented with a TAB):
```make
PYTHON := /usr/bin/python3

.PHONY: test

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v
```

- [ ] **Step 2: Write the failing tests**

`tests/test_cider_client.py`:
```python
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
```

- [ ] **Step 3: Run the tests and confirm they fail**

Run: `make test`
Expected: FAIL with `ModuleNotFoundError: No module named 'cider_client'`

- [ ] **Step 4: Implement `src/cider_client.py`**

```python
"""HTTP client for Cider's local RPC server."""
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "http://127.0.0.1:10767"
TIMEOUT_SECONDS = 3.0

OFFLINE = "offline"
TIMEOUT = "timeout"
UNAUTHORIZED = "unauthorized"
SCOPE = "scope"
HTTP = "http"

OFFLINE_MESSAGE = "Cider isn't running"
TIMEOUT_MESSAGE = "Cider took too long to respond"

PLAYBACK_PATHS = {
    "play": "/api/v1/playback/play-item",
    "next": "/api/v1/playback/play-next",
    "later": "/api/v1/playback/play-later",
}


class CiderError(Exception):
    """A failed Cider request. `kind` is one of the module-level kind constants."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


def library_search_path(term, limit):
    # Cider's raw passthrough rejects unencoded spaces and quotes, so encode everything.
    encoded_term = urllib.parse.quote(term, safe="")
    return (
        "/api/v2/amapi/raw/v1/me/library/search"
        f"?term={encoded_term}&types=library-songs&limit={limit}"
    )


def catalog_search_path(term, limit):
    query = urllib.parse.urlencode(
        {"term": term, "types": "songs", "limit": limit},
        quote_via=urllib.parse.quote,
    )
    return f"/api/v2/amapi/search?{query}"


def classify_http_error(status, body_text):
    """Map a Cider HTTP error response to a CiderError."""
    try:
        error = json.loads(body_text).get("error")
    except (ValueError, AttributeError):
        error = None
    if error == "UNAUTHORIZED_APP_TOKEN":
        return CiderError(UNAUTHORIZED, "Cider rejected the app token")
    if isinstance(error, dict):
        message = error.get("message") or error.get("code") or f"Cider returned HTTP {status}"
        if error.get("code") == "INSUFFICIENT_SCOPE":
            return CiderError(SCOPE, message)
        return CiderError(HTTP, message)
    return CiderError(HTTP, f"Cider returned HTTP {status}")


class CiderClient:
    def __init__(self, token, base_url=BASE_URL, timeout=TIMEOUT_SECONDS):
        self._token = token
        self._base_url = base_url
        self._timeout = timeout

    def search_library(self, term, limit):
        return self._request("GET", library_search_path(term, limit))

    def search_catalog(self, term, limit):
        return self._request("GET", catalog_search_path(term, limit))

    def playback(self, action, media_type, media_id):
        body = {"type": media_type, "id": media_id}
        return self._request("POST", PLAYBACK_PATHS[action], body)

    def _request(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self._base_url + path, data=data, method=method)
        request.add_header("apptoken", self._token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            body_text = error.read().decode("utf-8", "replace")
            raise classify_http_error(error.code, body_text) from None
        except socket.timeout:
            raise CiderError(TIMEOUT, TIMEOUT_MESSAGE) from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, socket.timeout):
                raise CiderError(TIMEOUT, TIMEOUT_MESSAGE) from None
            raise CiderError(OFFLINE, OFFLINE_MESSAGE) from None
        except ConnectionError:
            raise CiderError(OFFLINE, OFFLINE_MESSAGE) from None
        try:
            return json.loads(raw)
        except ValueError:
            raise CiderError(HTTP, "Cider sent a response that isn't JSON") from None
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `make test`
Expected: `Ran 15 tests` … `OK`

- [ ] **Step 6: Commit**

```bash
git add Makefile src/cider_client.py tests/test_cider_client.py
git commit -m "Add Cider RPC HTTP client with error classification

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Result building (pure)

**Goal:** Pure functions that turn library and catalog responses (or errors) into the Alfred `{"items": [...]}` payload: library first, deduped, limited, with an error row for each failure state.
**Success Criteria:** All `tests/test_results.py` tests pass. `results.py` performs no I/O.
**Tests:** `tests/test_results.py`
**Status:** Done

**Files:**
- Create: `src/results.py`
- Create: `tests/fixtures/library_search.json`
- Create: `tests/fixtures/catalog_search.json`
- Test: `tests/test_results.py`

**Interfaces:**
- Consumes (from Task 1): `CiderError` with `.kind` and `.message`; constants `OFFLINE`, `TIMEOUT`, `UNAUTHORIZED`, `SCOPE`, `HTTP` from `cider_client`.
- Produces:
  - Constants `LIBRARY_LIMIT = 8`, `CATALOG_LIMIT = 15`, `MIN_QUERY_LENGTH = 2`
  - `extract_songs(response: dict | None, result_key: str) -> list[dict]`
  - `encode_arg(media_type: str, media_id: str) -> str`, which returns `"type:id"`
  - `decode_arg(arg: str) -> tuple[str, str]`, which raises `ValueError`
  - `song_items(library_songs: list, catalog_songs: list) -> list[dict]`
  - `message_item(title: str, subtitle: str = "") -> dict`
  - `keep_typing_item() -> dict`, `token_item() -> dict`, `no_results_item(query: str) -> dict`, `error_item(error: CiderError) -> dict`
  - `search_payload(query: str, library_outcome: tuple, catalog_outcome: tuple) -> dict`. Each outcome is `(response_or_None, CiderError_or_None)`.

- [ ] **Step 1: Write the fixtures**

`tests/fixtures/library_search.json`:
```json
{
  "data": {
    "results": {
      "library-songs": {
        "href": "/v1/me/library/search?term=never&types=library-songs&limit=8",
        "data": [
          {
            "id": "i.libsong001",
            "type": "library-songs",
            "href": "/v1/me/library/songs/i.libsong001",
            "attributes": {
              "name": "Never Gonna Give You Up",
              "artistName": "Rick Astley",
              "albumName": "Whenever You Need Somebody",
              "playParams": {
                "id": "i.libsong001",
                "kind": "song",
                "isLibrary": true,
                "reporting": true,
                "catalogId": "1000000001"
              }
            }
          },
          {
            "id": "i.upload002",
            "type": "library-songs",
            "href": "/v1/me/library/songs/i.upload002",
            "attributes": {
              "name": "Never Ending Demo",
              "artistName": "Demo Artist",
              "playParams": {
                "id": "i.upload002",
                "kind": "song",
                "isLibrary": true,
                "reporting": false
              }
            }
          }
        ]
      }
    },
    "meta": {"results": {"order": ["library-songs"], "rawOrder": ["library-songs"]}}
  }
}
```

`tests/fixtures/catalog_search.json`:
```json
{
  "data": {
    "results": {
      "songs": {
        "href": "/v1/catalog/ca/search?term=never&types=songs&limit=15",
        "data": [
          {
            "id": "1000000001",
            "type": "songs",
            "href": "/v1/catalog/ca/songs/1000000001",
            "attributes": {
              "name": "Never Gonna Give You Up",
              "artistName": "Rick Astley",
              "albumName": "Whenever You Need Somebody",
              "playParams": {"id": "1000000001", "kind": "song"}
            }
          },
          {
            "id": "1000000002",
            "type": "songs",
            "href": "/v1/catalog/ca/songs/1000000002",
            "attributes": {
              "name": "Never Enough",
              "artistName": "Loren Allred",
              "albumName": "The Greatest Showman",
              "playParams": {"id": "1000000002", "kind": "song"}
            }
          },
          {
            "id": "1000000003",
            "type": "songs",
            "href": "/v1/catalog/ca/songs/1000000003",
            "attributes": {
              "name": "Never Again",
              "artistName": "Solo Artist",
              "playParams": {"id": "1000000003", "kind": "song"}
            }
          }
        ]
      }
    },
    "meta": {"results": {"order": ["songs"], "rawOrder": ["songs"]}}
  }
}
```

- [ ] **Step 2: Write the failing tests**

`tests/test_results.py`:
```python
import json
import unittest
from pathlib import Path

import results
from cider_client import HTTP, OFFLINE, SCOPE, TIMEOUT, UNAUTHORIZED, CiderError

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text())


def make_song(media_type, media_id, name="Song", artist="Artist", album="Album"):
    return {
        "id": media_id,
        "type": media_type,
        "attributes": {"name": name, "artistName": artist, "albumName": album},
    }


class ExtractSongsTests(unittest.TestCase):
    def test_library_fixture(self):
        songs = results.extract_songs(load_fixture("library_search.json"), "library-songs")
        self.assertEqual([song["id"] for song in songs], ["i.libsong001", "i.upload002"])

    def test_catalog_fixture(self):
        songs = results.extract_songs(load_fixture("catalog_search.json"), "songs")
        self.assertEqual(len(songs), 3)

    def test_empty_and_missing_shapes_return_empty_list(self):
        for response in (None, {}, {"data": None}, {"data": {"results": {}}}):
            self.assertEqual(results.extract_songs(response, "songs"), [])


class ArgTests(unittest.TestCase):
    def test_round_trip(self):
        arg = results.encode_arg("library-songs", "i.abc")
        self.assertEqual(arg, "library-songs:i.abc")
        self.assertEqual(results.decode_arg(arg), ("library-songs", "i.abc"))

    def test_rejects_malformed_args(self):
        for bad in ("", "songs", ":123", "songs:", "songs:1'2", 'songs:1"2'):
            with self.assertRaises(ValueError, msg=bad):
                results.decode_arg(bad)


class SongItemsTests(unittest.TestCase):
    def setUp(self):
        self.library = results.extract_songs(load_fixture("library_search.json"), "library-songs")
        self.catalog = results.extract_songs(load_fixture("catalog_search.json"), "songs")

    def test_library_first_and_catalog_duplicate_removed(self):
        items = results.song_items(self.library, self.catalog)
        self.assertEqual(
            [item["arg"] for item in items],
            ["library-songs:i.libsong001", "library-songs:i.upload002", "songs:1000000002", "songs:1000000003"],
        )

    def test_library_item_shape(self):
        item = results.song_items(self.library, [])[0]
        self.assertEqual(item["title"], "Never Gonna Give You Up")
        self.assertEqual(item["subtitle"], "♥ Library · Rick Astley — Whenever You Need Somebody")
        self.assertEqual(item["uid"], "library-songs:i.libsong001")
        self.assertTrue(item["valid"])
        self.assertEqual(item["variables"], {"action": "play", "song_name": "Never Gonna Give You Up"})
        self.assertEqual(item["mods"]["cmd"]["subtitle"], "Play next")
        self.assertEqual(item["mods"]["cmd"]["variables"]["action"], "next")
        self.assertEqual(item["mods"]["alt"]["subtitle"], "Add to end of queue")
        self.assertEqual(item["mods"]["alt"]["variables"]["action"], "later")
        self.assertEqual(item["mods"]["alt"]["arg"], "library-songs:i.libsong001")

    def test_missing_album_is_omitted_from_subtitle(self):
        library_item = results.song_items(self.library, [])[1]
        catalog_item = results.song_items([], self.catalog)[2]
        self.assertEqual(library_item["subtitle"], "♥ Library · Demo Artist")
        self.assertEqual(catalog_item["subtitle"], "Solo Artist")

    def test_limits(self):
        library = [make_song("library-songs", f"i.{n}") for n in range(12)]
        catalog = [make_song("songs", str(n)) for n in range(30)]
        items = results.song_items(library, catalog)
        library_count = sum(1 for item in items if item["arg"].startswith("library-songs:"))
        self.assertEqual((library_count, len(items) - library_count), (8, 15))

    def test_songs_without_id_or_type_are_skipped(self):
        broken = [{"attributes": {"name": "No id"}}, {"id": "5", "attributes": {}}]
        self.assertEqual(results.song_items([], broken), [])


class ErrorItemTests(unittest.TestCase):
    def test_offline_launches_cider(self):
        item = results.error_item(CiderError(OFFLINE, "Cider isn't running"))
        self.assertEqual(item["title"], "Cider isn't running")
        self.assertEqual(item["variables"]["action"], "launch")
        self.assertTrue(item["valid"])

    def test_unauthorized_opens_configuration(self):
        item = results.error_item(CiderError(UNAUTHORIZED, "Cider rejected the app token"))
        self.assertEqual(item["variables"]["action"], "configure")

    def test_scope_names_the_missing_scope(self):
        item = results.error_item(CiderError(SCOPE, "Required scope: playback"))
        self.assertEqual(item["title"], "Token lacks permission: Required scope: playback")
        self.assertFalse(item["valid"])

    def test_timeout_and_generic(self):
        self.assertEqual(results.error_item(CiderError(TIMEOUT, "slow"))["title"], "Cider took too long to respond")
        generic = results.error_item(CiderError(HTTP, "Apple Music request failed"))
        self.assertEqual((generic["title"], generic["subtitle"]), ("Cider request failed", "Apple Music request failed"))


class SearchPayloadTests(unittest.TestCase):
    def setUp(self):
        self.library_ok = (load_fixture("library_search.json"), None)
        self.catalog_ok = (load_fixture("catalog_search.json"), None)

    def test_both_succeed(self):
        payload = results.search_payload("never", self.library_ok, self.catalog_ok)
        self.assertEqual(len(payload["items"]), 4)

    def test_catalog_failure_keeps_library_and_appends_warning(self):
        failed = (None, CiderError(TIMEOUT, "Cider took too long to respond"))
        items = results.search_payload("never", self.library_ok, failed)["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(items[-1]["title"], "⚠ Catalog search failed")
        self.assertEqual(items[-1]["subtitle"], "Cider took too long to respond")
        self.assertFalse(items[-1]["valid"])

    def test_library_failure_keeps_catalog_and_appends_warning(self):
        failed = (None, CiderError(HTTP, "Apple Music request failed"))
        items = results.search_payload("never", failed, self.catalog_ok)["items"]
        self.assertEqual(len(items), 4)
        self.assertEqual(items[-1]["title"], "⚠ Library search failed")
        self.assertEqual(items[-1]["subtitle"], "Apple Music request failed")

    def test_both_fail_shows_single_error(self):
        offline = (None, CiderError(OFFLINE, "Cider isn't running"))
        items = results.search_payload("never", offline, offline)["items"]
        self.assertEqual([item["title"] for item in items], ["Cider isn't running"])

    def test_no_results(self):
        empty = ({"data": {"results": {}}}, None)
        items = results.search_payload("zzzz", empty, empty)["items"]
        self.assertEqual([item["title"] for item in items], ["No songs found for 'zzzz'"])


class FixedItemTests(unittest.TestCase):
    def test_keep_typing_is_not_actionable(self):
        self.assertFalse(results.keep_typing_item()["valid"])

    def test_token_item_opens_configuration(self):
        item = results.token_item()
        self.assertEqual(item["title"], "Set your Cider app token")
        self.assertEqual(item["variables"]["action"], "configure")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run the tests and confirm they fail**

Run: `make test`
Expected: FAIL with `ModuleNotFoundError: No module named 'results'` (the Task 1 tests still pass)

- [ ] **Step 4: Implement `src/results.py`**

```python
"""Pure functions that turn Cider search responses into Alfred Script Filter JSON."""
from cider_client import OFFLINE, SCOPE, TIMEOUT, UNAUTHORIZED

LIBRARY_LIMIT = 8
CATALOG_LIMIT = 15
MIN_QUERY_LENGTH = 2
LIBRARY_RESULT_KEY = "library-songs"
CATALOG_RESULT_KEY = "songs"
FORBIDDEN_ID_CHARACTERS = ("'", '"')
MODIFIER_ACTIONS = {
    "cmd": ("next", "Play next"),
    "alt": ("later", "Add to end of queue"),
}


def extract_songs(response, result_key):
    """Return the song resources under data.results[result_key].data, or []."""
    data = (response or {}).get("data") or {}
    result = (data.get("results") or {}).get(result_key) or {}
    return result.get("data") or []


def encode_arg(media_type, media_id):
    return f"{media_type}:{media_id}"


def decode_arg(arg):
    media_type, separator, media_id = arg.partition(":")
    if not (separator and media_type and media_id):
        raise ValueError(f"expected <type>:<id>, got {arg!r}")
    if any(character in arg for character in FORBIDDEN_ID_CHARACTERS):
        raise ValueError("ids may not contain quotes")
    return media_type, media_id


def _catalog_ids_in_library(library_songs):
    play_params = (song.get("attributes", {}).get("playParams", {}) for song in library_songs)
    return {params.get("catalogId") for params in play_params} - {None}


def _dedupe_catalog(library_songs, catalog_songs):
    owned_ids = _catalog_ids_in_library(library_songs)
    return [song for song in catalog_songs if song.get("id") not in owned_ids]


def _song_item(song, from_library):
    attributes = song.get("attributes", {})
    name = attributes.get("name", "Unknown song")
    details = " — ".join(
        part for part in (attributes.get("artistName"), attributes.get("albumName")) if part
    )
    labels = ["♥ Library", details] if from_library else [details]
    arg = encode_arg(song["type"], song["id"])
    mods = {
        modifier: {
            "subtitle": subtitle,
            "arg": arg,
            "valid": True,
            "variables": {"action": action, "song_name": name},
        }
        for modifier, (action, subtitle) in MODIFIER_ACTIONS.items()
    }
    return {
        "uid": arg,
        "title": name,
        "subtitle": " · ".join(label for label in labels if label),
        "arg": arg,
        "valid": True,
        "variables": {"action": "play", "song_name": name},
        "mods": mods,
    }


def _playable(songs):
    return [song for song in songs if song.get("id") and song.get("type")]


def song_items(library_songs, catalog_songs):
    library = _playable(library_songs)[:LIBRARY_LIMIT]
    catalog = _dedupe_catalog(library, _playable(catalog_songs))[:CATALOG_LIMIT]
    return [_song_item(song, True) for song in library] + [
        _song_item(song, False) for song in catalog
    ]


def message_item(title, subtitle=""):
    return {"title": title, "subtitle": subtitle, "valid": False}


def _action_item(title, subtitle, action):
    return {
        "title": title,
        "subtitle": subtitle,
        "arg": action,
        "valid": True,
        "variables": {"action": action, "song_name": ""},
    }


def keep_typing_item():
    return message_item("Keep typing…", f"Type at least {MIN_QUERY_LENGTH} characters to search")


def no_results_item(query):
    return message_item(f"No songs found for '{query}'", "Try a different search")


def token_item():
    return _action_item(
        "Set your Cider app token",
        "Enter opens this workflow in Alfred Preferences → Configure Workflow",
        "configure",
    )


def error_item(error):
    if error.kind == UNAUTHORIZED:
        return token_item()
    if error.kind == OFFLINE:
        return _action_item("Cider isn't running", "Press Enter to launch Cider", "launch")
    if error.kind == SCOPE:
        return message_item(
            f"Token lacks permission: {error.message}",
            "Edit the token in Cider → Settings → Connectivity",
        )
    if error.kind == TIMEOUT:
        return message_item("Cider took too long to respond", "Try again in a moment")
    return message_item("Cider request failed", error.message)


def _partial_failure_item(source, error):
    return message_item(f"⚠ {source} search failed", error.message)


def search_payload(query, library_outcome, catalog_outcome):
    """Build the Alfred payload. Each outcome is (response, error) with one of them None."""
    library_response, library_error = library_outcome
    catalog_response, catalog_error = catalog_outcome
    if library_error and catalog_error:
        return {"items": [error_item(library_error)]}
    items = song_items(
        extract_songs(library_response, LIBRARY_RESULT_KEY),
        extract_songs(catalog_response, CATALOG_RESULT_KEY),
    )
    if library_error:
        items.append(_partial_failure_item("Library", library_error))
    if catalog_error:
        items.append(_partial_failure_item("Catalog", catalog_error))
    return {"items": items or [no_results_item(query)]}
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `make test`
Expected: `Ran 35 tests` … `OK`

- [ ] **Step 6: Commit**

```bash
git add src/results.py tests/test_results.py tests/fixtures
git commit -m "Add pure result building for library and catalog search

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: CLI entry point

**Goal:** `cider.py` routes Alfred's calls: `search` prints Script Filter JSON, `play|next|later` queue a song and print a notification line, and `launch`/`configure` handle the error-row actions.
**Success Criteria:** All `tests/test_cider.py` tests pass. A manual `PYTHONPATH=src /usr/bin/python3 src/cider.py search a` prints the keep-typing JSON.
**Tests:** `tests/test_cider.py`
**Status:** Done

**Files:**
- Create: `src/cider.py`
- Test: `tests/test_cider.py`

**Interfaces:**
- Consumes (Task 1): `CiderClient`, `CiderError`, kind constants. (Task 2): `results.MIN_QUERY_LENGTH`, `LIBRARY_LIMIT`, `CATALOG_LIMIT`, `keep_typing_item`, `token_item`, `message_item`, `decode_arg`, `search_payload`.
- Produces: `main(argv: list[str], env: Mapping[str, str], make_client=CiderClient, run=subprocess.run, out=None) -> int`. The exit codes are 0 for ok, 1 for a Cider or token failure, and 2 for bad usage or a bad arg.

- [ ] **Step 1: Write the failing tests**

`tests/test_cider.py`:
```python
import io
import json
import unittest
from pathlib import Path

import cider
from cider_client import OFFLINE, CiderError

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN_ENV = {"cider_token": "secret-token"}


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text())


class FakeClient:
    def __init__(self, library=None, catalog=None, playback_error=None):
        self.library = library
        self.catalog = catalog
        self.playback_error = playback_error
        self.calls = []

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def search_library(self, term, limit):
        self.calls.append(("search_library", term, limit))
        return self._answer(self.library)

    def search_catalog(self, term, limit):
        self.calls.append(("search_catalog", term, limit))
        return self._answer(self.catalog)

    def playback(self, action, media_type, media_id):
        self.calls.append(("playback", action, media_type, media_id))
        if self.playback_error:
            raise self.playback_error
        return {"status": "ok"}


def run_main(argv, env, client=None, run=None):
    out = io.StringIO()
    tokens_seen = []

    def make_client(token):
        tokens_seen.append(token)
        return client

    code = cider.main(["cider.py"] + argv, env, make_client=make_client, run=run, out=out)
    return code, out.getvalue(), tokens_seen


class SearchCommandTests(unittest.TestCase):
    def test_short_query_asks_to_keep_typing_without_calling_cider(self):
        client = FakeClient()
        code, output, _ = run_main(["search", " a "], TOKEN_ENV, client)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)["items"][0]["title"], "Keep typing…")
        self.assertEqual(client.calls, [])

    def test_short_query_without_token_still_asks_to_keep_typing(self):
        code, output, tokens_seen = run_main(["search", "a"], {}, FakeClient())
        self.assertEqual(json.loads(output)["items"][0]["title"], "Keep typing…")
        self.assertEqual(tokens_seen, [])

    def test_missing_token_shows_token_item(self):
        code, output, tokens_seen = run_main(["search", "never"], {}, FakeClient())
        self.assertEqual(json.loads(output)["items"][0]["title"], "Set your Cider app token")
        self.assertEqual(tokens_seen, [])

    def test_searches_both_sources_and_merges(self):
        client = FakeClient(load_fixture("library_search.json"), load_fixture("catalog_search.json"))
        code, output, tokens_seen = run_main(["search", "never"], TOKEN_ENV, client)
        items = json.loads(output)["items"]
        self.assertEqual(len(items), 4)
        self.assertEqual(tokens_seen, ["secret-token"])
        self.assertIn(("search_library", "never", 8), client.calls)
        self.assertIn(("search_catalog", "never", 15), client.calls)

    def test_both_offline_shows_launch_item(self):
        offline = CiderError(OFFLINE, "Cider isn't running")
        code, output, _ = run_main(["search", "never"], TOKEN_ENV, FakeClient(offline, offline))
        self.assertEqual(json.loads(output)["items"][0]["variables"]["action"], "launch")

    def test_unexpected_exception_becomes_an_item(self):
        client = FakeClient(RuntimeError("boom"), RuntimeError("boom"))
        code, output, _ = run_main(["search", "never"], TOKEN_ENV, client)
        item = json.loads(output)["items"][0]
        self.assertEqual((code, item["title"], item["subtitle"]), (0, "Unexpected error", "boom"))


class ActionCommandTests(unittest.TestCase):
    def test_play_queues_and_confirms(self):
        client = FakeClient()
        env = dict(TOKEN_ENV, song_name="Never Enough")
        code, output, _ = run_main(["play", "songs:1000000002"], env, client)
        self.assertEqual((code, output), (0, "▶ Playing Never Enough"))
        self.assertEqual(client.calls, [("playback", "play", "songs", "1000000002")])

    def test_next_and_later_confirmations(self):
        env = dict(TOKEN_ENV, song_name="X")
        self.assertEqual(run_main(["next", "songs:1"], env, FakeClient())[1], "⏭ Up next: X")
        self.assertEqual(run_main(["later", "songs:1"], env, FakeClient())[1], "➕ Queued: X")

    def test_bad_arg_exits_2(self):
        code, output, _ = run_main(["play", "garbage"], TOKEN_ENV, FakeClient())
        self.assertEqual(code, 2)
        self.assertTrue(output.startswith("Invalid selection"))

    def test_cider_failure_exits_1_with_message(self):
        client = FakeClient(playback_error=CiderError(OFFLINE, "Cider isn't running"))
        code, output, _ = run_main(["play", "songs:1"], TOKEN_ENV, client)
        self.assertEqual((code, output), (1, "Cider isn't running"))

    def test_unexpected_playback_exception_exits_1_with_message(self):
        unexpected_errors = (
            UnicodeEncodeError("latin-1", "’", 0, 1, "bad token"),
            RuntimeError("boom"),
        )
        for unexpected_error in unexpected_errors:
            client = FakeClient(playback_error=unexpected_error)
            code, output, _ = run_main(["play", "songs:1"], TOKEN_ENV, client)
            self.assertEqual(code, 1, msg=repr(unexpected_error))
            self.assertTrue(output.startswith("Unexpected error: "), msg=output)

    def test_missing_token_exits_1(self):
        code, output, _ = run_main(["play", "songs:1"], {}, FakeClient())
        self.assertEqual(code, 1)
        self.assertIn("token", output)


class UtilityCommandTests(unittest.TestCase):
    def setUp(self):
        self.commands = []

    def fake_run(self, command, check):
        self.commands.append(command)

    def test_launch_opens_cider(self):
        code, _, _ = run_main(["launch", "launch"], {}, run=self.fake_run)
        self.assertEqual((code, self.commands), (0, [["open", "-a", "Cider"]]))

    def test_configure_reveals_workflow_by_bundle_id(self):
        env = {"alfred_workflow_bundleid": "dev.example.test"}
        run_main(["configure"], env, run=self.fake_run)
        command = self.commands[0]
        self.assertEqual(command[:2], ["osascript", "-e"])
        self.assertIn('reveal workflow "dev.example.test"', command[2])

    def test_unknown_command_exits_2(self):
        self.assertEqual(run_main(["dance"], {})[0], 2)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `make test`
Expected: FAIL with `ModuleNotFoundError: No module named 'cider'`

- [ ] **Step 3: Implement `src/cider.py`**

```python
#!/usr/bin/env python3
"""Alfred entry point for the Cider workflow.

Usage:
  cider.py search <query>               Script Filter: print Alfred JSON
  cider.py play|next|later <type>:<id>  Queue a song, print a notification line
  cider.py launch                       Open Cider
  cider.py configure                    Reveal this workflow in Alfred Preferences
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import results
from cider_client import CiderClient, CiderError

CONFIRMATIONS = {"play": "▶ Playing {}", "next": "⏭ Up next: {}", "later": "➕ Queued: {}"}
DEFAULT_BUNDLE_ID = "dev.joelgallant.alfred-cider"


def _outcome(future):
    try:
        return future.result(), None
    except CiderError as error:
        return None, error


def run_search(client, query):
    with ThreadPoolExecutor(max_workers=2) as pool:
        library_future = pool.submit(client.search_library, query, results.LIBRARY_LIMIT)
        catalog_future = pool.submit(client.search_catalog, query, results.CATALOG_LIMIT)
        library_outcome = _outcome(library_future)
        catalog_outcome = _outcome(catalog_future)
    return results.search_payload(query, library_outcome, catalog_outcome)


def _token(env):
    return env.get("cider_token", "").strip()


def search_command(args, env, make_client):
    query = (args[0] if args else "").strip()
    if len(query) < results.MIN_QUERY_LENGTH:
        return {"items": [results.keep_typing_item()]}
    token = _token(env)
    if not token:
        return {"items": [results.token_item()]}
    try:
        return run_search(make_client(token), query)
    except Exception as error:  # Alfred shows nothing on a traceback; surface it as a row.
        return {"items": [results.message_item("Unexpected error", str(error))]}


def action_command(action, args, env, make_client):
    """Return (exit_code, notification_line)."""
    token = _token(env)
    if not token:
        return 1, "Set your Cider app token in the workflow configuration"
    try:
        media_type, media_id = results.decode_arg(args[0] if args else "")
    except ValueError as error:
        return 2, f"Invalid selection: {error}"
    try:
        make_client(token).playback(action, media_type, media_id)
    except CiderError as error:
        return 1, error.message
    except Exception as error:  # A traceback would leave the notification empty.
        return 1, f"Unexpected error: {error}"
    return 0, CONFIRMATIONS[action].format(env.get("song_name") or "song")


def main(argv, env, make_client=CiderClient, run=subprocess.run, out=None):
    out = out or sys.stdout
    command, args = (argv[1], argv[2:]) if len(argv) > 1 else ("", [])
    if command == "search":
        out.write(json.dumps(search_command(args, env, make_client)))
        return 0
    if command in CONFIRMATIONS:
        code, line = action_command(command, args, env, make_client)
        out.write(line)
        return code
    if command == "launch":
        run(["open", "-a", "Cider"], check=False)
        return 0
    if command == "configure":
        bundle_id = env.get("alfred_workflow_bundleid", DEFAULT_BUNDLE_ID)
        script = f'tell application id "com.runningwithcrayons.Alfred" to reveal workflow "{bundle_id}"'
        run(["osascript", "-e", script], check=False)
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv, os.environ))
```

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `make test`
Expected: `Ran 52 tests` … `OK`

- [ ] **Step 5: Smoke-check the CLI by hand**

Run: `PYTHONPATH=src /usr/bin/python3 src/cider.py search a`
Expected: `{"items": [{"title": "Keep typing…", "subtitle": "Type at least 2 characters to search", "valid": false}]}`

Run: `PYTHONPATH=src /usr/bin/python3 src/cider.py search never; echo " exit=$?"`
Expected (no token set): a single item titled `Set your Cider app token`, then ` exit=0`

- [ ] **Step 6: Commit**

```bash
git add src/cider.py tests/test_cider.py
git commit -m "Add Alfred CLI entry point for search and queue actions

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Alfred workflow packaging

**Goal:** A valid `info.plist`, Makefile targets to link the repo into Alfred for development and to build a `.alfredworkflow`, and a short README.
**Success Criteria:** `make lint` reports `info.plist: OK`. `make build` produces `dist/Cider.alfredworkflow` containing only `info.plist`, `icon.png`, and `src/*.py`. `git check-ignore prefs.plist` prints `prefs.plist`.
**Tests:** `make test lint build`, plus listing the zip contents.
**Status:** Done on Linux; make build/link and plutil pending on Mac

**Files:**
- Create: `info.plist`
- Create: `README.md`
- Modify: `Makefile` (replace it whole)
- `.gitignore` already ignores `prefs.plist`, `icon.png`, `dist/` (verify only)

**Interfaces:**
- Consumes (Task 3): the `src/cider.py` CLI contract (`search <query>`; `<action> <arg>` with `action` in `play|next|later|launch|configure`), and the Alfred item variables `action` and `song_name` set by `results.py`.
- Produces: the installed workflow. Object uids: Script Filter `5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C01`, Run Script `5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02`, Notification `5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C03`.

- [ ] **Step 1: Write `info.plist`**

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>bundleid</key>
	<string>dev.joelgallant.alfred-cider</string>
	<key>category</key>
	<string>Productivity</string>
	<key>connections</key>
	<dict>
		<key>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C01</key>
		<array>
			<dict>
				<key>destinationuid</key>
				<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02</string>
				<key>modifiers</key>
				<integer>0</integer>
				<key>modifiersubtext</key>
				<string></string>
				<key>vitoclose</key>
				<false/>
			</dict>
			<dict>
				<key>destinationuid</key>
				<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02</string>
				<key>modifiers</key>
				<integer>1048576</integer>
				<key>modifiersubtext</key>
				<string>Play next</string>
				<key>vitoclose</key>
				<false/>
			</dict>
			<dict>
				<key>destinationuid</key>
				<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02</string>
				<key>modifiers</key>
				<integer>524288</integer>
				<key>modifiersubtext</key>
				<string>Add to end of queue</string>
				<key>vitoclose</key>
				<false/>
			</dict>
		</array>
		<key>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02</key>
		<array>
			<dict>
				<key>destinationuid</key>
				<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C03</string>
				<key>modifiers</key>
				<integer>0</integer>
				<key>modifiersubtext</key>
				<string></string>
				<key>vitoclose</key>
				<false/>
			</dict>
		</array>
	</dict>
	<key>createdby</key>
	<string>Joel Gallant</string>
	<key>description</key>
	<string>Search your library and Apple Music, then play in Cider</string>
	<key>disabled</key>
	<false/>
	<key>name</key>
	<string>Cider</string>
	<key>objects</key>
	<array>
		<dict>
			<key>config</key>
			<dict>
				<key>alfredfiltersresults</key>
				<false/>
				<key>alfredfiltersresultsmatchmode</key>
				<integer>0</integer>
				<key>argumenttrimmode</key>
				<integer>0</integer>
				<key>argumenttype</key>
				<integer>1</integer>
				<key>escaping</key>
				<integer>102</integer>
				<key>keyword</key>
				<string>{var:keyword}</string>
				<key>queuedelaycustom</key>
				<integer>3</integer>
				<key>queuedelayimmediatelyinitially</key>
				<false/>
				<key>queuedelaymode</key>
				<integer>1</integer>
				<key>queuemode</key>
				<integer>2</integer>
				<key>runningsubtext</key>
				<string>Searching Cider…</string>
				<key>script</key>
				<string>/usr/bin/python3 src/cider.py search "$1"</string>
				<key>scriptargtype</key>
				<integer>1</integer>
				<key>scriptfile</key>
				<string></string>
				<key>subtext</key>
				<string>Play a song from your library or Apple Music</string>
				<key>title</key>
				<string>Search Cider</string>
				<key>type</key>
				<integer>0</integer>
				<key>withspace</key>
				<true/>
			</dict>
			<key>type</key>
			<string>alfred.workflow.input.scriptfilter</string>
			<key>uid</key>
			<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C01</string>
			<key>version</key>
			<integer>3</integer>
		</dict>
		<dict>
			<key>config</key>
			<dict>
				<key>concurrently</key>
				<false/>
				<key>escaping</key>
				<integer>102</integer>
				<key>script</key>
				<string>/usr/bin/python3 src/cider.py "$action" "$1" || true</string>
				<key>scriptargtype</key>
				<integer>1</integer>
				<key>scriptfile</key>
				<string></string>
				<key>type</key>
				<integer>0</integer>
			</dict>
			<key>type</key>
			<string>alfred.workflow.action.script</string>
			<key>uid</key>
			<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02</string>
			<key>version</key>
			<integer>2</integer>
		</dict>
		<dict>
			<key>config</key>
			<dict>
				<key>lastpathcomponent</key>
				<false/>
				<key>onlyshowifquerypopulated</key>
				<true/>
				<key>removeextension</key>
				<false/>
				<key>text</key>
				<string>{query}</string>
				<key>title</key>
				<string>Cider</string>
			</dict>
			<key>type</key>
			<string>alfred.workflow.output.notification</string>
			<key>uid</key>
			<string>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C03</string>
			<key>version</key>
			<integer>1</integer>
		</dict>
	</array>
	<key>readme</key>
	<string>Type the keyword (default "cider") and a song name.

Enter: play now
Cmd-Enter: play next
Opt-Enter: add to end of queue

Needs a Cider app token: Cider → Settings → Connectivity → Manage External Application Access. Paste it into Configure Workflow.</string>
	<key>uidata</key>
	<dict>
		<key>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C01</key>
		<dict>
			<key>xpos</key>
			<integer>50</integer>
			<key>ypos</key>
			<integer>100</integer>
		</dict>
		<key>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C02</key>
		<dict>
			<key>xpos</key>
			<integer>300</integer>
			<key>ypos</key>
			<integer>100</integer>
		</dict>
		<key>5B1F0C4E-7A44-4C2B-9E0A-1C1D2A3B4C03</key>
		<dict>
			<key>xpos</key>
			<integer>550</integer>
			<key>ypos</key>
			<integer>100</integer>
		</dict>
	</dict>
	<key>userconfigurationconfig</key>
	<array>
		<dict>
			<key>config</key>
			<dict>
				<key>default</key>
				<string></string>
				<key>placeholder</key>
				<string>Paste the token from Cider → Settings → Connectivity</string>
				<key>required</key>
				<true/>
				<key>trim</key>
				<true/>
			</dict>
			<key>description</key>
			<string>Cider app token with playback and Apple Music API access</string>
			<key>label</key>
			<string>Cider app token</string>
			<key>type</key>
			<string>textfield</string>
			<key>variable</key>
			<string>cider_token</string>
		</dict>
		<dict>
			<key>config</key>
			<dict>
				<key>default</key>
				<string>cider</string>
				<key>placeholder</key>
				<string>cider</string>
				<key>required</key>
				<true/>
				<key>trim</key>
				<true/>
			</dict>
			<key>description</key>
			<string>Keyword that starts a search</string>
			<key>label</key>
			<string>Keyword</string>
			<key>type</key>
			<string>textfield</string>
			<key>variable</key>
			<string>keyword</string>
		</dict>
	</array>
	<key>version</key>
	<string>1.0.0</string>
	<key>webaddress</key>
	<string></string>
</dict>
</plist>
```

- [ ] **Step 2: Lint the plist**

Run: `plutil -lint info.plist`
Expected: `info.plist: OK`

- [ ] **Step 3: Replace the Makefile with the full version**

`Makefile` (recipe lines are indented with a TAB):
```make
PYTHON := /usr/bin/python3
BUNDLE_ID := dev.joelgallant.alfred-cider
ALFRED_WORKFLOWS := $(HOME)/Library/Application Support/Alfred/Alfred.alfredpreferences/workflows
LINK := $(ALFRED_WORKFLOWS)/$(BUNDLE_ID)
CIDER_ICNS := /Applications/Cider.app/Contents/Resources/electron.icns
DIST := dist/Cider.alfredworkflow

.PHONY: test lint build link unlink clean

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

lint:
	plutil -lint info.plist

icon.png:
	sips -s format png --resampleHeightWidth 256 256 "$(CIDER_ICNS)" --out icon.png

build: test lint icon.png
	rm -f $(DIST)
	mkdir -p dist
	zip -q -r $(DIST) info.plist icon.png src -x '*/__pycache__/*' '*.pyc'

link: icon.png
	ln -sfn "$(CURDIR)" "$(LINK)"

unlink:
	if [ -L "$(LINK)" ]; then rm "$(LINK)"; fi

clean:
	rm -rf dist icon.png
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
```

- [ ] **Step 4: Write `README.md`**

````markdown
# Alfred → Cider

Search your Apple Music library and the catalog from Alfred, then play in [Cider](https://cider.sh).

| Key | Action |
|---|---|
| Enter | Play now |
| ⌘ Enter | Play next |
| ⌥ Enter | Add to end of queue |

## Setup

1. In Cider, open Settings → Connectivity → Manage External Application Access and create a token with playback and Apple Music API access.
2. Install the workflow: `make build` and open `dist/Cider.alfredworkflow`, or `make link` while developing.
3. In Alfred Preferences → Workflows → Cider → Configure Workflow, paste the token.
4. Type `cider <song>`.

## Development

- `make test`: unit tests (system `/usr/bin/python3`, stdlib only)
- `make link` / `make unlink`: symlink this repo into Alfred's workflows folder
- `make build`: build `dist/Cider.alfredworkflow`

Alfred stores the token in `prefs.plist` inside the workflow folder. With `make link`, that folder is this repo, so `prefs.plist` is gitignored. Never commit it.
````

- [ ] **Step 5: Run lint, tests, and build, then check the zip contents**

Run: `make build && unzip -l dist/Cider.alfredworkflow`
Expected: `Ran 52 tests` … `OK`, then `info.plist: OK`, then a listing with exactly `info.plist`, `icon.png`, `src/`, `src/cider.py`, `src/cider_client.py`, `src/results.py` (no `__pycache__`, no `tests/`)

Run: `git check-ignore prefs.plist icon.png dist/Cider.alfredworkflow`
Expected: all three paths printed

- [ ] **Step 6: Commit**

```bash
git add info.plist Makefile README.md .gitignore
git commit -m "Add Alfred workflow definition, build targets and README

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Live verification against Cider

**Goal:** Prove the workflow works end to end with a real token and confirm the fixture shapes match live responses.
**Success Criteria:** Live responses parse into non-empty song lists with `extract_songs`. In Alfred, Enter, ⌘ and ⌥ each do the right thing, and the offline and bad-token rows appear.
**Tests:** The live capture script below, plus the manual Alfred checklist.
**Status:** Not Started

**Needs Joel:** creating the Cider token (Step 1) and pressing keys in Alfred (Step 4).

**Files:**
- Modify (only if live shapes differ): `tests/fixtures/library_search.json`, `tests/fixtures/catalog_search.json`, `src/results.py`

**Interfaces:**
- Consumes: everything above. `make link` from Task 4.
- Produces: nothing new.

- [ ] **Step 1: Joel creates the token and links the workflow**

Joel: in Cider, go to Settings → Connectivity → Manage External Application Access and create a token. Then run `make link`, open Alfred Preferences → Workflows → Cider → Configure Workflow, and paste the token.

Verify: `test -f prefs.plist && git status --porcelain | grep -c prefs.plist`
Expected: `0` (the file exists and git ignores it)

- [ ] **Step 2: Capture live responses without printing the token**

Write `/private/tmp/claude-501/s/248825544959/scratchpad/live_check.py`:
```python
import json
import plistlib
import sys

sys.path.insert(0, "src")
import results
from cider_client import CiderClient

token = plistlib.load(open("prefs.plist", "rb"))["cider_token"]
client = CiderClient(token)
term = sys.argv[1]
library = client.search_library(term, results.LIBRARY_LIMIT)
catalog = client.search_catalog(term, results.CATALOG_LIMIT)
for name, response, key in (("library", library, "library-songs"), ("catalog", catalog, "songs")):
    songs = results.extract_songs(response, key)
    print(name, "songs:", len(songs), "top-level keys:", sorted(response))
    if songs:
        print(json.dumps(songs[0], indent=1)[:1200])
```

Run (from the repo root, with a term Joel knows is in their library): `/usr/bin/python3 /private/tmp/claude-501/s/248825544959/scratchpad/live_check.py "<term>"`
Expected: `library songs: N` and `catalog songs: M`, both N > 0 and M > 0, with `top-level keys: ['data']`. The first library song has `type: library-songs` and `attributes.playParams.catalogId`. The first catalog song has `type: songs`.

If the counts are 0 or the keys differ: compare the printed shape with the fixtures, update the fixtures and `extract_songs` to match the live shape, rerun `make test`, and commit with the message `Match fixtures to live Cider response shape`.

- [ ] **Step 3: Confirm the Script Filter's queue settings in Alfred's UI**

Open the Script Filter in Alfred Preferences. Expected: "Run Behaviour" shows **Terminate previous script**, and the queue delay shows **Automatic after last character typed**. If Alfred shows something else, set those two options in the UI (Alfred rewrites `info.plist`), then run `git diff info.plist` and commit the change with the message `Set Script Filter queue behaviour from Alfred UI`.

- [ ] **Step 4: Manual Alfred checklist (Joel presses the keys)**

| # | Action | Expected |
|---|---|---|
| 1 | `cider a` | "Keep typing…" |
| 2 | `cider <library song>` | library rows tagged `♥ Library` on top, catalog rows below, no duplicate of an owned song |
| 3 | Enter on a library song | it plays now. Notification "▶ Playing …" |
| 4 | Enter on a catalog song | it plays now |
| 5 | ⌘ Enter on a song | the current song keeps playing, and the chosen song is next in Cider's queue. Notification "⏭ Up next: …" |
| 6 | ⌥ Enter on a song | added to the end of the queue. Notification "➕ Queued: …" |
| 7 | Quit Cider, then `cider never` | "Cider isn't running". Enter launches Cider |
| 8 | Change the token to `bad`, then `cider never` | "Set your Cider app token". Enter reveals the workflow in Alfred Preferences. Restore the real token afterwards |

If row 3 fails (a library song doesn't play while catalog songs do), the `library-songs` type is not accepted by Cider's `interact()`. Fix it in `_song_item` by using `songs:<playParams.catalogId>` as the arg when a `catalogId` exists. Add a test for that first (TDD), then commit.

- [ ] **Step 5: Wrap up**

Mark every task Done, delete `IMPLEMENTATION_PLAN.md`, and commit:
```bash
git rm IMPLEMENTATION_PLAN.md
git commit -m "Remove completed implementation plan

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
