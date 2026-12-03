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
