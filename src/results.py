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
