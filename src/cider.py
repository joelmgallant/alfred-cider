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
