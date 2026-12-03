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
