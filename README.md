# ob — Obsidian CLI

A terminal interface for your [Obsidian](https://obsidian.md) vault that replicates the built-in core plugin functionality — no community plugins required.

```
ob [--vault PATH]   Open the TUI (defaults to current directory)
```

---

## Requirements

- Python 3.9+
- pip

---

## Installation

```bash
make install
```

That's it. The `ob` command becomes available system-wide.

To uninstall:

```bash
make uninstall
```

---

## Usage

### Open TUI

```bash
ob                          # current directory as vault
ob -v ~/Documents/my-vault  # explicit vault path
```

### CLI subcommands

```bash
ob search "query"               # full-text search across all notes
ob new "Note name"              # create a new note
ob daily                        # open/create today's daily note
ob tags                         # list all tags
ob backlinks "Note name"        # show notes that link to this note
ob graph                        # print the note connection graph
ob list                         # list all notes with word count and tags
ob random                       # open a random note
ob attach ~/Downloads/image.png # copy a file into the vault's attachments folder
ob attach ~/Downloads/photo.jpg --note "Project Notes"  # attach and insert reference
```

---

## TUI keybindings

### Normal mode (default)

| Key | Action |
|-----|--------|
| `i` | Enter INSERT (edit) mode |
| `j` / `k` | Scroll down / up |
| `g` / `G` | Jump to top / bottom |
| `h` | Focus file tree |
| `l` | Open note under cursor / expand folder |
| `Tab` | Cycle focus: tree → backlinks → tree |
| `/` | Full-text search |
| `o` | Quick switcher |
| `n` | New note |
| `d` | Open / create today's daily note |
| `t` | Browse tags |
| `a` | Attach a file from your computer |
| `b` | Bookmark current note |
| `r` | Open a random note |
| `Ctrl+G` | Graph view |
| `Ctrl+P` | Insert template |
| `q` / `Ctrl+Q` | Quit |

### Insert mode (editing)

| Key | Action |
|-----|--------|
| `[[` | WikiLink autocomplete (note picker appears) |
| `Ctrl+S` | Save |
| `Escape` | Return to Normal mode |

---

## Configuration

`ob` reads standard Obsidian configuration files from the `.obsidian/` folder inside your vault. No separate config file needed — if you already have a vault, everything is picked up automatically.

### Daily notes

Reads `.obsidian/daily-notes.json`:

```json
{
  "folder": "Journal",
  "format": "YYYY-MM-DD"
}
```

| Field | Default | Description |
|-------|---------|-------------|
| `folder` | vault root | Where daily notes are created |
| `format` | `YYYY-MM-DD` | Filename date format (Obsidian tokens: `YYYY`, `MM`, `DD`) |

### Templates

Reads `.obsidian/templates.json`:

```json
{
  "folder": "Templates"
}
```

Templates support the tokens `{{date}}`, `{{time}}`, and `{{title}}`.

### Attachments

Reads `.obsidian/app.json`:

```json
{
  "attachmentFolderPath": "assets"
}
```

| Value | Behaviour |
|-------|-----------|
| `assets` | `<vault>/assets/` subfolder |
| `./assets` | Same as above |
| _(empty or `.`)_ | Vault root |

Images, audio, video, and PDF files are embedded with `![[filename]]`. All other file types use `[[filename]]`.

### Bookmarks

Reads and writes `.obsidian/bookmarks.json` — the same file Obsidian itself uses, so bookmarks are shared between `ob` and the desktop app.

---

## Project layout

```
obsidian-cli/
├── ob.py            # single-file implementation
├── pyproject.toml   # package metadata & dependencies
├── Makefile         # install / uninstall helpers
└── README.md
```

---

## Development

After editing `ob.py` the changes take effect immediately — the package is installed in editable mode (`pip install -e`), so there is no rebuild step.

To reinstall from scratch:

```bash
make reinstall
```
