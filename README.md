# Alfred → Cider

Search your Apple Music library and the catalog from Alfred, then play in [Cider](https://cider.sh).

| Key | Action |
|---|---|
| Enter | Play now |
| ⌘ Enter | Play next |
| ⌥ Enter | Add to end of queue |

Requires [Alfred 5](https://www.alfredapp.com) with the Powerpack, and Cider 4 running on the same Mac.

## Setup

1. In Cider, open Settings → Connectivity → Manage External Application Access and create a token with playback and Apple Music API access.
2. Install the workflow: download `Cider.alfredworkflow` from the [latest release](https://github.com/joelmgallant/alfred-cider/releases/latest) and double-click it. Or build it yourself with `make build` and open `dist/Cider.alfredworkflow`.
3. In Alfred Preferences → Workflows → Cider → Configure Workflow, paste the token.
4. Type `cider <song>`.

## Development

- `make test`: unit tests (system `/usr/bin/python3`, stdlib only)
- `make link` / `make unlink`: symlink this repo into Alfred's workflows folder
- `make build`: build `dist/Cider.alfredworkflow`
- `make icon`: re-render `icon.png` from `icon.svg` (needs `rsvg-convert` from librsvg)

Alfred stores the token in `prefs.plist` inside the workflow folder. With `make link`, that folder is this repo, so `prefs.plist` is gitignored. Never commit it.

## License

[MIT](LICENSE). Not affiliated with Cider Collective or Apple.
