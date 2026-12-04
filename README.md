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
