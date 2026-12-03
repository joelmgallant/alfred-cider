# Alfred → Cider song search: design

Date: 2026-12-03
Status: approved in brainstorming, pending spec review

## Goal

An Alfred 5 workflow that searches songs and plays them in Cider (4.0.25), using Cider's local RPC server. Typing `cider <query>` lists matching songs from the user's library first, then the Apple Music catalog. Each result can be played now, played next, or queued at the end.

## Non-goals (v1)

- Albums, artists, playlists, stations as results.
- Artwork thumbnails.
- Playback controls (pause, skip, volume) beyond the three queue actions.

## Verified Cider API facts

Extracted from `/Applications/Cider.app/Contents/Resources/app.asar` (Cider 4.0.25), not from memory:

- Base URL `http://localhost:10767`. Auth: request header `apptoken: <token>`. A missing or unknown token returns `403 {"error":"UNAUTHORIZED_APP_TOKEN"}`. Tokens may carry scopes. A token lacking a scope returns `403 {"error":{"code":...}}`.
- Catalog search: `GET /api/v2/amapi/search?term=<q>&types=songs&limit=<n>`. Cider substitutes the user's storefront server-side.
- Library search: `GET /api/v2/amapi/raw/v1/me/library/search?term=<q>&types=library-songs&limit=<n>`.
- v2 success envelope is `{"data": <Apple's native response>}`. Song lists therefore sit at `data.results.songs.data` (catalog) and `data.results["library-songs"].data` (library). v2 errors are `{"error": {"code", "message"}}`. A missing scope is `403` with code `INSUFFICIENT_SCOPE` and message `Required scope: <scope>`. The shape is confirmed against a live response in the final smoke test.
- The raw passthrough only accepts query characters matching `[A-Za-z0-9/_.~$=&%,:+*[\]-]`, so the search term must be fully percent-encoded (`urllib.parse.quote(term, safe="")`).
- Playback POSTs are fire-and-forget (Cider evaluates JS in its frontend and returns `ok` immediately), so a bad id is only detectable by ear in the smoke test.
- Playback: `POST /api/v1/playback/play-item`, `/play-next`, `/play-later` with JSON body `{"type": "<type>", "id": "<id>"}`. Both fields must be non-empty and must not contain `'` or `"`. Success returns `{"status":"ok"}`.
- Types: library songs are `library-songs` (ids like `i.abc123`), catalog songs are `songs` (numeric ids).

## Approach

Python 3 script filter using the standard library only (`urllib`, `json`, `concurrent.futures`, `unittest`). It runs on the system `/usr/bin/python3` (3.9.6), so Alfred's minimal PATH cannot break it. All code must be 3.9-compatible.

Rejected: Bash + curl + jq (fragile merging and escaping, hard to test, `jq` not on Alfred's PATH); JXA (HTTP through the ObjC bridge, hard to test).

## Layout

```
alfred-cider/
  src/
    cider_client.py   # HTTP only: GET/POST to localhost:10767 with the apptoken header
    results.py        # pure: merge library + catalog, dedupe, build Alfred items
    cider.py          # CLI entry: `search <query>` | `play|next|later <type> <id>`
  info.plist          # Alfred workflow definition (bundle id: dev.joelgallant.alfred-cider)
  icon.png
  tests/              # unittest, stdlib only
  Makefile            # test, build (.alfredworkflow zip), link (symlink into Alfred prefs for dev)
```

Each module has one responsibility. `results.py` does no I/O and holds most of the logic under test.

## Configuration

Alfred 5 Workflow Configuration (`userconfigurationconfig`), exposed to scripts as environment variables:

- `cider_token` (text, required): the Cider app token. Never stored in code or git.
- `keyword` (text, default `cider`): used by the Script Filter as `{var:keyword}`.

While developing, the repo is symlinked into Alfred's workflows folder. Alfred writes user configuration (including the token) to `prefs.plist` in the workflow folder, so `prefs.plist` is gitignored.

The token is created in Cider → Settings → Connectivity → Manage External Application Access. It needs playback and amapi access.

## Data flow

1. User types `cider <query>`. Alfred runs `cider.py search "<query>"`. The script filter uses "Terminate previous script" and "Automatic after last character typed".
2. Queries shorter than 2 characters return a single "Keep typing…" item without calling Cider.
3. Otherwise, library and catalog searches run in parallel (thread pool, two workers), each with a 3-second timeout.
4. Merge in `results.py`:
   - Up to 8 library songs first, subtitle prefixed `♥ Library ·`.
   - Then up to 15 catalog songs.
   - Dedupe: drop a catalog song whose id equals a library song's `attributes.playParams.catalogId`.
5. Each Alfred item:
   - `title`: song name. `subtitle`: `artist — album`, with album omitted if absent.
   - `arg`: `<type>:<id>`, e.g. `library-songs:i.abc123` or `songs:1440833098`.
   - `mods.cmd.subtitle`: `Play next`. `mods.alt.subtitle`: `Add to end of queue`.
   - `uid`: `<type>:<id>`, so Alfred learns frequently chosen songs.
6. Action: one Run Script object runs `cider.py "$action" "$1" || true`. Each item and modifier sets the `action` variable (Enter → `play`, ⌘ → `next`, ⌥ → `later`, plus `launch`/`configure` on error items). Explicit ⌘ and ⌥ connections point at the same Run Script. The script POSTs to the matching playback endpoint and prints a one-line confirmation, which an Alfred Post Notification shows (`▶ Playing <song>` / `⏭ Up next: <song>` / `➕ Queued: <song>`). The song name travels to the action in an Alfred item variable.

## Error handling

Errors appear as non-actionable Alfred items (`valid: false`) unless noted, never as stack traces.

| Situation | Item shown |
|---|---|
| Connection refused on both calls | "Cider isn't running". Enter opens `/Applications/Cider.app` (valid item with a separate `launch` action) |
| `cider_token` unset, or 403 `UNAUTHORIZED_APP_TOKEN` | "Set your Cider app token". Enter reveals the workflow in Alfred Preferences (AppleScript `tell application id "com.runningwithcrayons.Alfred" to reveal workflow "<bundleid>"`), where the Configure Workflow button lives |
| Timeout on both calls | "Cider took too long to respond" |
| 403 scope error | "Token lacks permission: <code>" |
| Exactly one search fails | Results from the other search, plus one row "⚠ <library\|catalog> search failed: <reason>" |
| No results | "No songs found for '<query>'" |
| Query under 2 chars | "Keep typing…" |

For the action, a failed POST prints an error line that the notification shows (e.g. "Cider isn't running"), and the script exits non-zero. The Alfred script appends `|| true` so the line still reaches the notification. The notification only shows when the text is non-empty.

Any unexpected exception during search becomes a single "Unexpected error" item.

## Testing

- Unit tests (`python3 -m unittest`), run on `/usr/bin/python3`:
  - `results.py`: fixture JSON captured from a live Cider response, covering merge order, limits, dedupe, missing album or artist, and the error-to-item mapping.
  - `cider.py`: a fake client injected to cover CLI routing, `<type>:<id>` parsing (including rejecting quotes), and exit codes.
  - `cider_client.py`: a thin wrapper, tested against a local `http.server` stub for the header, URL building, and 403/connection-refused classification.
- Manual smoke test against live Cider: search, then Enter / ⌘ / ⌥, plus the Cider-quit and bad-token states.
