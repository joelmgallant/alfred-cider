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
