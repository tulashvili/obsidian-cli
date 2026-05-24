#!/usr/bin/env python3
"""ob — Obsidian CLI: terminal interface for your Obsidian vault.

Usage:
  ob [VAULT_PATH]            Open TUI (defaults to current directory)
  ob search QUERY            Full-text search
  ob new NAME                Create a new note
  ob daily                   Open today's daily note
  ob tags                    List all tags
  ob backlinks NOTE          Show backlinks for a note
  ob graph                   Print note connections
  ob list                    List all notes
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import Optional

import click
import yaml

# ─── Data Layer ───────────────────────────────────────────────────────────────

WIKILINK = re.compile(r"\[\[([^\]|#\n]+?)(?:[|#][^\]\n]*)?\]\]")
INLINE_TAG = re.compile(r"(?<!\w)#([a-zA-Z][a-zA-Z0-9_/]*)")
HEADING = re.compile(r"^(#{1,6})\s+(.+)", re.MULTILINE)
FRONTMATTER = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n", re.DOTALL)


def _parse_fm(text: str) -> tuple[dict, str]:
    m = FRONTMATTER.match(text)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except Exception:
        meta = {}
    return meta, text[m.end():]


class Note:
    def __init__(self, path: Path, vault: "Vault"):
        self.path = path
        self.vault = vault
        self._raw: Optional[str] = None

    @property
    def name(self) -> str:
        return self.path.stem

    @property
    def rel(self) -> str:
        try:
            return str(self.path.relative_to(self.vault.root))
        except ValueError:
            return self.path.name

    @property
    def raw(self) -> str:
        if self._raw is None:
            try:
                self._raw = self.path.read_text("utf-8")
            except Exception:
                self._raw = ""
        return self._raw

    @raw.setter
    def raw(self, v: str) -> None:
        self._raw = v

    @property
    def meta(self) -> dict:
        return _parse_fm(self.raw)[0]

    @property
    def body(self) -> str:
        return _parse_fm(self.raw)[1]

    def save(self, content: str) -> None:
        self.path.write_text(content, "utf-8")
        self._raw = content

    def links(self) -> list[str]:
        return WIKILINK.findall(self.body)

    def tags(self) -> list[str]:
        result: set[str] = set()
        t = self.meta.get("tags", [])
        if isinstance(t, builtins_list):
            result.update(str(x) for x in t)
        elif isinstance(t, str):
            result.update(t.split())
        result.update(INLINE_TAG.findall(self.body))
        return sorted(result)

    def outline(self) -> list[tuple[int, str]]:
        return [(len(m.group(1)), m.group(2).strip()) for m in HEADING.finditer(self.body)]

    def word_count(self) -> int:
        text = re.sub(r"\[\[([^\]|]+)(?:[|#][^\]]*)?\]\]", r"\1", self.body)
        text = re.sub(r"[#*_`~\[\]()\->|]", " ", text)
        return len(text.split())


import builtins
import shutil as _shutil_local
builtins_list = builtins.list  # save before any shadowing

# File types Obsidian embeds with  ![[...]]
EMBED_EXTS: frozenset[str] = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".avif",
    ".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".opus",
    ".mp4", ".mov", ".webm", ".mkv", ".avi",
    ".pdf",
})


class Vault:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self._cache: dict[Path, Note] = {}

    def note(self, path: Path) -> Note:
        r = path.resolve()
        if r not in self._cache:
            self._cache[r] = Note(r, self)
        return self._cache[r]

    def notes(self) -> builtins_list[Note]:
        return [
            self.note(p)
            for p in sorted(self.root.rglob("*.md"))
            if ".obsidian" not in p.parts
        ]

    def by_name(self, name: str) -> Optional[Note]:
        name = name.lower().removesuffix(".md")
        return next((n for n in self.notes() if n.name.lower() == name), None)

    def create(self, name: str, content: str = "", folder: Optional[Path] = None) -> Note:
        d = folder or self.root
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{name}.md"
        p.write_text(content, "utf-8")
        return self.note(p)

    def search(self, q: str) -> builtins_list[tuple[Note, builtins_list[tuple[int, str]]]]:
        ql = q.lower()
        results = []
        for n in self.notes():
            hits: builtins_list[tuple[int, str]] = []
            if ql in n.name.lower():
                hits.append((0, f"[имя файла: {n.name}]"))
            hits += [
                (i + 1, line.strip())
                for i, line in enumerate(n.body.splitlines())
                if ql in line.lower() and line.strip()
            ]
            if hits:
                results.append((n, hits))
        return results

    def backlinks(self, note: Note) -> builtins_list[Note]:
        nm = note.name.lower()
        return [
            n for n in self.notes()
            if n.path != note.path and any(ln.lower() == nm for ln in n.links())
        ]

    def all_tags(self) -> dict[str, builtins_list[Note]]:
        tags: dict[str, builtins_list[Note]] = {}
        for n in self.notes():
            for t in n.tags():
                tags.setdefault(t, []).append(n)
        return dict(sorted(tags.items()))

    def daily(self) -> Note:
        cfg_p = self.root / ".obsidian" / "daily-notes.json"
        folder, fmt = self.root, "%Y-%m-%d"
        if cfg_p.exists():
            try:
                cfg = json.loads(cfg_p.read_text())
                if "folder" in cfg:
                    folder = self.root / cfg["folder"]
                if "format" in cfg:
                    f = cfg["format"]
                    for a, b in [("YYYY", "%Y"), ("MM", "%m"), ("DD", "%d")]:
                        f = f.replace(a, b)
                    fmt = f
            except Exception:
                pass
        name = date.today().strftime(fmt)
        path = folder / f"{name}.md"
        if not path.exists():
            folder.mkdir(parents=True, exist_ok=True)
            header = date.today().strftime("%B %d, %Y")
            path.write_text(f"# {header}\n\n", "utf-8")
        return self.note(path)

    def random(self) -> Optional[Note]:
        import random
        ns = self.notes()
        return random.choice(ns) if ns else None

    def bookmarks(self) -> builtins_list[str]:
        p = self.root / ".obsidian" / "bookmarks.json"
        if not p.exists():
            return []
        try:
            return [i["path"] for i in json.loads(p.read_text()).get("items", []) if "path" in i]
        except Exception:
            return []

    def add_bookmark(self, note: Note) -> None:
        p = self.root / ".obsidian" / "bookmarks.json"
        try:
            data = json.loads(p.read_text()) if p.exists() else {"items": []}
        except Exception:
            data = {"items": []}
        items: builtins_list[dict] = data.get("items", [])
        rel = note.rel
        if not any(i.get("path") == rel for i in items):
            items.append({"type": "file", "path": rel})
            data["items"] = items
            p.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")

    def graph_edges(self) -> builtins_list[tuple[str, str]]:
        all_names = {n.name.lower(): n.name for n in self.notes()}
        return [
            (n.name, all_names[lnk.lower()])
            for n in self.notes()
            for lnk in n.links()
            if lnk.lower() in all_names
        ]

    def templates(self) -> builtins_list[Note]:
        cfg_p = self.root / ".obsidian" / "templates.json"
        folder = self.root / "Templates"
        if cfg_p.exists():
            try:
                cfg = json.loads(cfg_p.read_text())
                if "folder" in cfg:
                    folder = self.root / cfg["folder"]
            except Exception:
                pass
        if not folder.exists():
            return []
        return [self.note(p) for p in sorted(folder.rglob("*.md"))]

    def _attachments_dir(self) -> Path:
        """Return the vault's attachments folder (from .obsidian/app.json)."""
        cfg_p = self.root / ".obsidian" / "app.json"
        folder = self.root / "attachments"
        if cfg_p.exists():
            try:
                cfg = json.loads(cfg_p.read_text())
                raw = cfg.get("attachmentFolderPath", "")
                if raw == "." or raw == "":
                    folder = self.root
                elif raw.startswith("./"):
                    folder = self.root / raw[2:]
                elif not raw.startswith("/"):
                    folder = self.root / raw
                else:
                    folder = Path(raw)
            except Exception:
                pass
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def attach(self, src: Path) -> tuple[Path, str]:
        """Copy *src* into the attachments folder.  Returns (dest_path, embed_ref)."""
        dest_dir = self._attachments_dir()
        dest = dest_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve():
            stem, suffix = src.stem, src.suffix
            i = 1
            while (dest_dir / f"{stem} {i}{suffix}").exists():
                i += 1
            dest = dest_dir / f"{stem} {i}{suffix}"
        if dest.resolve() != src.resolve():
            _shutil_local.copy2(src, dest)
        prefix = "!" if src.suffix.lower() in EMBED_EXTS else ""
        return dest, f"{prefix}[[{dest.name}]]"


# ─── TUI ──────────────────────────────────────────────────────────────────────

try:
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.containers import Container, Horizontal, ScrollableContainer, Vertical
    from textual.screen import ModalScreen
    from textual.widgets import (
        Button,
        DataTable,
        Footer,
        Header,
        Input,
        Label,
        Markdown,
        Static,
        TabbedContent,
        TabPane,
        TextArea,
        Tree,
    )
    from textual import on
    HAS_TUI = True
except ImportError:
    HAS_TUI = False


if HAS_TUI:

    APP_CSS = """
    Screen { layout: vertical; background: $surface; }

    #main { layout: horizontal; height: 1fr; }

    #file-panel {
        width: 24;
        border-right: solid $primary-darken-2;
        overflow-y: auto;
        padding: 0 1;
    }
    #file-panel Tree { height: 1fr; }

    #content-panel {
        width: 1fr;
        border-right: solid $primary-darken-2;
        overflow-y: auto;
        padding: 0 1;
    }
    #viewer { height: 1fr; }
    #editor { height: 1fr; display: none; }

    #side-panel {
        width: 28;
        overflow-y: auto;
    }
    #side-panel TabbedContent { height: 1fr; }
    #side-panel DataTable { height: 1fr; }
    #properties-view { padding: 1; }

    #statusbar {
        height: 1;
        background: $primary-darken-3;
        layout: horizontal;
        padding: 0 1;
        color: $text-muted;
    }
    #sb-mode  { width: 9; color: $success; text-style: bold; }
    #sb-words { width: 10; }
    #sb-path  { width: 1fr; text-align: center; }
    #sb-date  { width: 12; text-align: right; }

    SearchScreen, SwitcherScreen, NewNoteScreen, GraphScreen,
    TagsScreen, TemplateScreen, WikiLinkScreen {
        align: center middle;
    }
    .modal-box {
        width: 82%;
        height: 78%;
        background: $surface;
        border: solid $accent;
        padding: 1 2;
        layout: vertical;
    }
    .modal-sm {
        width: 60%;
        height: auto;
        max-height: 60%;
        background: $surface;
        border: solid $accent;
        padding: 1 2;
        layout: vertical;
    }
    .modal-title {
        text-style: bold;
        margin-bottom: 1;
    }
    .modal-input { margin-bottom: 1; }
    #tags-body { layout: horizontal; height: 1fr; }
    #tag-list  { width: 1fr; }
    #tag-notes { width: 2fr; }
    .graph-box { height: 1fr; overflow-y: auto; }
    .btn-row   { height: 3; layout: horizontal; margin-top: 1; }

    AttachFileScreen { align: center middle; }
    #attach-box {
        width: 72%;
        height: 70%;
        background: $surface;
        border: solid $accent;
        padding: 1 2;
        layout: vertical;
    }
    #attach-suggestions {
        height: 1fr;
        border: solid $primary-darken-2;
        margin-bottom: 1;
    }
    #attach-info { height: 1; margin-bottom: 1; color: $text-muted; }
    """

    # ── Search ─────────────────────────────────────────────────────────────────

    class SearchScreen(ModalScreen):
        BINDINGS = [
            ("escape", "dismiss", "Close"),
            Binding("up",   "list_up",   show=False, priority=True),
            Binding("down", "list_down", show=False, priority=True),
        ]

        def __init__(self, vault: Vault) -> None:
            self._vault = vault
            self._rows: builtins_list[Note] = []
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(classes="modal-box"):
                yield Label("🔍 Search", classes="modal-title")
                yield Input(placeholder="Enter search query…  ↑↓ navigate  Enter open", id="q", classes="modal-input")
                tbl = DataTable(id="results")
                tbl.add_columns("Note", "Line", "Preview")
                yield tbl

        def on_mount(self) -> None:
            self.query_one("#q", Input).focus()

        def action_list_down(self) -> None:
            self.query_one("#results", DataTable).action_cursor_down()

        def action_list_up(self) -> None:
            self.query_one("#results", DataTable).action_cursor_up()

        @on(Input.Changed, "#q")
        def _on_query(self, e: Input.Changed) -> None:
            if len(e.value) >= 2:
                self._run(e.value)

        def _run(self, q: str) -> None:
            tbl = self.query_one("#results", DataTable)
            tbl.clear()
            self._rows = []
            for note, hits in self._vault.search(q):
                for lineno, text in hits[:4]:
                    ln = str(lineno) if lineno > 0 else "—"
                    tbl.add_row(note.name[:20], ln, text[:55])
                    self._rows.append(note)

        @on(DataTable.RowSelected, "#results")
        def _pick(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._rows):
                self.dismiss(self._rows[idx])

    # ── Quick Switcher ─────────────────────────────────────────────────────────

    class SwitcherScreen(ModalScreen):
        BINDINGS = [
            ("escape", "dismiss", "Close"),
            Binding("up",   "list_up",   show=False, priority=True),
            Binding("down", "list_down", show=False, priority=True),
        ]

        def __init__(self, vault: Vault) -> None:
            self._vault = vault
            self._notes: builtins_list[Note] = []
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(classes="modal-box"):
                yield Label("⚡ Quick Switch", classes="modal-title")
                yield Input(placeholder="Note name…  ↑↓ navigate  Enter open", id="q", classes="modal-input")
                tbl = DataTable(id="results", show_header=False)
                tbl.add_column("Note", width=60)
                yield tbl

        def on_mount(self) -> None:
            self.query_one("#q", Input).focus()
            self._refresh("")

        def action_list_down(self) -> None:
            self.query_one("#results", DataTable).action_cursor_down()

        def action_list_up(self) -> None:
            self.query_one("#results", DataTable).action_cursor_up()

        @on(Input.Changed, "#q")
        def _on_query(self, e: Input.Changed) -> None:
            self._refresh(e.value)

        def _refresh(self, q: str) -> None:
            tbl = self.query_one("#results", DataTable)
            tbl.clear()
            self._notes = []
            ql = q.lower()
            for n in self._vault.notes():
                if not ql or ql in n.name.lower():
                    tbl.add_row(n.rel)
                    self._notes.append(n)

        @on(DataTable.RowSelected, "#results")
        def _pick(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._notes):
                self.dismiss(self._notes[idx])

    # ── New Note ───────────────────────────────────────────────────────────────

    class NewNoteScreen(ModalScreen):
        BINDINGS = [("escape", "dismiss", "Cancel")]

        def compose(self) -> ComposeResult:
            with Container(classes="modal-sm"):
                yield Label("📝 New Note", classes="modal-title")
                yield Input(placeholder="Note name…", id="name", classes="modal-input")
                with Horizontal(classes="btn-row"):
                    yield Button("Create", variant="primary", id="create")
                    yield Button("Cancel", id="cancel")

        def on_mount(self) -> None:
            self.query_one("#name", Input).focus()

        @on(Button.Pressed, "#create")
        def _create(self) -> None:
            name = self.query_one("#name", Input).value.strip()
            if name:
                self.dismiss(name)

        @on(Button.Pressed, "#cancel")
        def _cancel(self) -> None:
            self.dismiss(None)

        @on(Input.Submitted, "#name")
        def _submit(self, e: Input.Submitted) -> None:
            if e.value.strip():
                self.dismiss(e.value.strip())

    # ── WikiLink Autocomplete ──────────────────────────────────────────────────

    class WikiLinkScreen(ModalScreen):
        """Opened automatically when typing [[ in edit mode."""
        BINDINGS = [
            ("escape", "dismiss", "Cancel"),
            Binding("up",   "list_up",   show=False, priority=True),
            Binding("down", "list_down", show=False, priority=True),
        ]

        def __init__(self, vault: Vault) -> None:
            self._vault = vault
            self._notes: builtins_list[Note] = []
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(classes="modal-sm"):
                yield Label("🔗 Insert Link  [[…]]", classes="modal-title")
                yield Input(placeholder="Filter notes…  ↑↓ navigate  Enter select", id="q", classes="modal-input")
                tbl = DataTable(id="results", show_header=False)
                tbl.add_column("Note", width=55)
                yield tbl

        def on_mount(self) -> None:
            self.query_one("#q", Input).focus()
            self._refresh("")

        def action_list_down(self) -> None:
            self.query_one("#results", DataTable).action_cursor_down()

        def action_list_up(self) -> None:
            self.query_one("#results", DataTable).action_cursor_up()

        @on(Input.Changed, "#q")
        def _on_query(self, e: Input.Changed) -> None:
            self._refresh(e.value)

        def _refresh(self, q: str) -> None:
            tbl = self.query_one("#results", DataTable)
            tbl.clear()
            self._notes = []
            ql = q.lower()
            for n in self._vault.notes():
                if not ql or ql in n.name.lower():
                    tbl.add_row(n.name)
                    self._notes.append(n)

        @on(DataTable.RowSelected, "#results")
        def _pick(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._notes):
                self.dismiss(self._notes[idx].name)

        @on(Input.Submitted, "#q")
        def _submit(self, e: Input.Submitted) -> None:
            tbl = self.query_one("#results", DataTable)
            idx = tbl.cursor_row
            if 0 <= idx < len(self._notes):
                self.dismiss(self._notes[idx].name)
            elif e.value.strip():
                # Allow linking to a not-yet-existing note
                self.dismiss(e.value.strip())

    # ── Graph ──────────────────────────────────────────────────────────────────

    class GraphScreen(ModalScreen):
        BINDINGS = [("escape", "dismiss", "Close"), ("q", "dismiss", "Close")]

        def __init__(self, vault: Vault) -> None:
            self._vault = vault
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(classes="modal-box"):
                yield Label("🕸 Graph View", classes="modal-title")
                with ScrollableContainer(classes="graph-box"):
                    yield Static("Loading…", id="graph-content")
                with Horizontal(classes="btn-row"):
                    yield Button("Close [Esc]", id="close")

        def on_mount(self) -> None:
            edges = self._vault.graph_edges()
            notes = self._vault.notes()
            adj: dict[str, set[str]] = {n.name: set() for n in notes}
            for a, b in edges:
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set())
            lines: builtins_list[str] = []
            for node, targets in sorted(adj.items(), key=lambda x: -len(x[1])):
                inbound = [n for n, ts in adj.items() if node in ts and n != node]
                marker = "●" if targets or inbound else "○"
                lines.append(
                    f"{marker} [bold]{node}[/bold]  "
                    f"[dim]({len(targets)} out, {len(inbound)} in)[/dim]"
                )
                for t in sorted(targets):
                    lines.append(f"    ├─→ {t}")
                for bl in sorted(inbound):
                    lines.append(f"    ←─ [dim]{bl}[/dim]")
            self.query_one("#graph-content", Static).update(
                "\n".join(lines) if lines else "[dim]No notes in vault[/dim]"
            )

        @on(Button.Pressed, "#close")
        def _close(self) -> None:
            self.dismiss()

    # ── Tags ───────────────────────────────────────────────────────────────────

    class TagsScreen(ModalScreen):
        BINDINGS = [("escape", "dismiss", "Close")]

        def __init__(self, vault: Vault) -> None:
            self._vault = vault
            self._all_tags: dict[str, builtins_list[Note]] = {}
            self._tag_keys: builtins_list[str] = []
            self._shown_notes: builtins_list[Note] = []
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(classes="modal-box"):
                yield Label("🏷 Tags", classes="modal-title")
                with Horizontal(id="tags-body"):
                    tl = DataTable(id="tag-list")
                    tl.add_columns("Tag", "Count")
                    yield tl
                    nl = DataTable(id="tag-notes", show_header=False)
                    nl.add_column("Note", width=30)
                    yield nl

        def on_mount(self) -> None:
            self._all_tags = self._vault.all_tags()
            self._tag_keys = builtins_list(self._all_tags.keys())
            tl = self.query_one("#tag-list", DataTable)
            for tag, nts in self._all_tags.items():
                tl.add_row(f"#{tag}", str(len(nts)))

        @on(DataTable.RowSelected, "#tag-list")
        def _tag_selected(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._tag_keys):
                tag = self._tag_keys[idx]
                self._shown_notes = self._all_tags[tag]
                nl = self.query_one("#tag-notes", DataTable)
                nl.clear()
                for n in self._shown_notes:
                    nl.add_row(n.name)

        @on(DataTable.RowSelected, "#tag-notes")
        def _note_selected(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._shown_notes):
                self.dismiss(self._shown_notes[idx])

    # ── Template Picker ────────────────────────────────────────────────────────

    class TemplateScreen(ModalScreen):
        BINDINGS = [("escape", "dismiss", "Cancel")]

        def __init__(self, vault: Vault) -> None:
            self._vault = vault
            self._templates: builtins_list[Note] = []
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(classes="modal-sm"):
                yield Label("📋 Templates", classes="modal-title")
                tbl = DataTable(id="tmpl-list", show_header=False)
                tbl.add_column("Template", width=50)
                yield tbl

        def on_mount(self) -> None:
            self._templates = self._vault.templates()
            tbl = self.query_one("#tmpl-list", DataTable)
            if self._templates:
                for t in self._templates:
                    tbl.add_row(t.name)
            else:
                tbl.add_row("[dim]No templates found[/dim]")

        @on(DataTable.RowSelected, "#tmpl-list")
        def _pick(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._templates):
                self.dismiss(self._templates[idx])

    # ── Attach File ────────────────────────────────────────────────────────────

    class AttachFileScreen(ModalScreen):
        """File picker with path autocomplete. a — attach asset to vault."""

        BINDINGS = [("escape", "dismiss", "Cancel")]

        def __init__(self, vault: Vault, current_note: Optional[Note]) -> None:
            self._vault = vault
            self._current_note = current_note
            self._suggestions: builtins_list[Path] = []
            self._selected: Optional[Path] = None
            super().__init__()

        def compose(self) -> ComposeResult:
            with Container(id="attach-box"):
                yield Label("📎 Attach File", classes="modal-title")
                yield Input(
                    placeholder="~/Downloads/image.png   (Tab → autocomplete)",
                    id="fpath",
                    classes="modal-input",
                )
                tbl = DataTable(id="attach-suggestions", show_header=False)
                tbl.add_columns("", "Name", "Size")
                yield tbl
                yield Static("", id="attach-info")
                with Horizontal(classes="btn-row"):
                    yield Button("Attach + Insert ↩", variant="primary",
                                 id="btn-attach-insert", disabled=True)
                    yield Button("Attach Only", id="btn-attach-only", disabled=True)
                    yield Button("Cancel", id="btn-cancel")

        def on_mount(self) -> None:
            self.query_one("#fpath", Input).focus()
            self._refresh_suggestions("")

        # ── Path autocomplete ───────────────────────────────────────────────────

        @on(Input.Changed, "#fpath")
        def _on_path_changed(self, e: Input.Changed) -> None:
            self._refresh_suggestions(e.value)
            self._check_selected(e.value)

        def _refresh_suggestions(self, raw: str) -> None:
            tbl = self.query_one("#attach-suggestions", DataTable)
            tbl.clear()
            self._suggestions = []

            if not raw.strip():
                self._suggestions = self._list_dir(Path.home())
            else:
                p = Path(raw.strip()).expanduser()
                if raw.strip().endswith("/"):
                    self._suggestions = self._list_dir(p)
                else:
                    parent, prefix = p.parent, p.name
                    self._suggestions = [
                        i for i in self._list_dir(parent)
                        if i.name.lower().startswith(prefix.lower())
                    ]

            for item in self._suggestions:
                icon = "📁" if item.is_dir() else self._icon(item)
                size = self._fmt_size(item) if item.is_file() else ""
                tbl.add_row(icon, item.name, size)

        @staticmethod
        def _list_dir(p: Path) -> builtins_list[Path]:
            try:
                return sorted(
                    (i for i in p.iterdir() if not i.name.startswith(".")),
                    key=lambda x: (x.is_file(), x.name.lower()),
                )[:20]
            except Exception:
                return []

        @staticmethod
        def _icon(p: Path) -> str:
            ext = p.suffix.lower()
            if ext in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".avif"}:
                return "🖼"
            if ext in {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"}:
                return "🎵"
            if ext in {".mp4", ".mov", ".webm", ".mkv", ".avi"}:
                return "🎬"
            if ext == ".pdf":
                return "📑"
            return "📄"

        @staticmethod
        def _fmt_size(p: Path) -> str:
            try:
                s = p.stat().st_size
                if s >= 1024 ** 2:
                    return f"{s/1024**2:.1f} MB"
                if s >= 1024:
                    return f"{s/1024:.1f} KB"
                return f"{s} B"
            except Exception:
                return ""

        # ── Tab: autocomplete path ──────────────────────────────────────────────

        def on_key(self, event) -> None:
            if event.key != "tab":
                return
            event.prevent_default()
            event.stop()
            tbl = self.query_one("#attach-suggestions", DataTable)
            idx = tbl.cursor_row
            if 0 <= idx < len(self._suggestions):
                p = self._suggestions[idx]
                new_val = str(p) + ("/" if p.is_dir() else "")
                inp = self.query_one("#fpath", Input)
                inp.value = new_val
                inp.cursor_position = len(new_val)
                if p.is_file():
                    self._check_selected(new_val)

        # ── File info / enable button ───────────────────────────────────────────

        def _check_selected(self, raw: str) -> None:
            p = Path(raw.strip()).expanduser()
            enabled = p.is_file()
            self._selected = p if enabled else None

            self.query_one("#btn-attach-insert", Button).disabled = not enabled
            self.query_one("#btn-attach-only", Button).disabled = not enabled

            if enabled:
                prefix = "!" if p.suffix.lower() in EMBED_EXTS else ""
                ref = f"{prefix}[[{p.name}]]"
                size = self._fmt_size(p)
                dest_dir = self._vault._attachments_dir()
                self.query_one("#attach-info", Static).update(
                    f"[green]✓[/green] {p.name}  [dim]{size}[/dim]  →  "
                    f"[cyan]{ref}[/cyan]  [dim]→ {dest_dir.relative_to(self._vault.root) if dest_dir != self._vault.root else '(vault root)'}[/dim]"
                )
            else:
                self.query_one("#attach-info", Static).update("")

        # ── Submit / dismiss ────────────────────────────────────────────────────

        @on(Input.Submitted, "#fpath")
        def _on_submit(self, e: Input.Submitted) -> None:
            p = Path(e.value.strip()).expanduser()
            if p.is_file():
                self.dismiss(("insert", p))
            elif p.is_dir():
                e.input.value = str(p) + "/"

        @on(Button.Pressed, "#btn-attach-insert")
        def _do_attach_insert(self) -> None:
            if self._selected:
                self.dismiss(("insert", self._selected))

        @on(Button.Pressed, "#btn-attach-only")
        def _do_attach_only(self) -> None:
            if self._selected:
                self.dismiss(("copy", self._selected))

        @on(Button.Pressed, "#btn-cancel")
        def _cancel(self) -> None:
            self.dismiss(None)

        # Navigate suggestions with j/k when Input has focus
        @on(DataTable.RowSelected, "#attach-suggestions")
        def _suggestion_selected(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._suggestions):
                p = self._suggestions[idx]
                new_val = str(p) + ("/" if p.is_dir() else "")
                inp = self.query_one("#fpath", Input)
                inp.value = new_val
                inp.cursor_position = len(new_val)
                inp.focus()
                if p.is_file():
                    self._check_selected(new_val)

    # ── Main App ───────────────────────────────────────────────────────────────

    class ObsidianApp(App):
        CSS = APP_CSS
        TITLE = "Obsidian CLI"
        BINDINGS = [
            # ── Swallow modifier-only keys ────────────────────────────────────
            Binding("caps_lock", "noop",        show=False,           priority=True),
            # ── Mode (vim-style) ──────────────────────────────────────────────
            Binding("escape",  "normal_mode",   show=False,           priority=True),
            Binding("i",       "enter_edit",    "i Insert",           show=True),
            Binding("ctrl+s",  "save",          "^S :w",              show=True),
            # ── Motion ───────────────────────────────────────────────────────
            Binding("j",       "vim_down",      show=False),
            Binding("k",       "vim_up",        show=False),
            Binding("g",       "vim_top",       show=False),
            Binding("G",       "vim_bottom",    show=False),
            Binding("h",       "focus_tree",    show=False),
            Binding("l",       "focus_right",   show=False),
            Binding("tab",     "next_panel",    show=False),
            # ── Commands ─────────────────────────────────────────────────────
            Binding("/",       "search",        "/ Search",           show=True),
            Binding("o",       "switcher",      "o Open",             show=True),
            Binding("n",       "new_note",      "n New",              show=True),
            Binding("d",       "daily_note",    "d Daily",            show=True),
            Binding("t",       "tags",          "t Tags",             show=True),
            Binding("a",       "attach_file",   "a Attach",           show=True),
            Binding("b",       "bookmark",      show=False),
            Binding("r",       "random_note",   show=False),
            Binding("ctrl+g",  "graph",         "^G Graph",           show=True),
            Binding("ctrl+p",  "templates",     show=False),
            # ── Quit ─────────────────────────────────────────────────────────
            Binding("q",       "quit_normal",   "q Quit",             show=True),
            Binding("ctrl+q",  "quit",          show=False),
        ]

        def __init__(self, vault: Vault) -> None:
            self.vault = vault
            self.current_note: Optional[Note] = None
            self._edit_mode = False
            self._backlink_notes: builtins_list[Note] = []
            # WikiLink autocomplete state
            self._completion_active = False
            self._wl_bracket_start: Optional[tuple[int, int]] = None
            super().__init__()

        def compose(self) -> ComposeResult:
            yield Header(show_clock=True)
            with Horizontal(id="main"):
                with Container(id="file-panel"):
                    yield Tree(self.vault.root.name, id="file-tree")
                with Container(id="content-panel"):
                    yield Markdown("*Выберите заметку из списка слева*", id="viewer")
                    yield TextArea("", language="markdown", id="editor")
                with Container(id="side-panel"):
                    with TabbedContent():
                        with TabPane("Backlinks"):
                            yield DataTable(id="backlinks-table", show_header=False)
                        with TabPane("Outline"):
                            yield DataTable(id="outline-table", show_header=False)
                        with TabPane("Properties"):
                            yield Static("[dim]No properties[/dim]", id="properties-view")
            with Horizontal(id="statusbar"):
                yield Static("NORMAL", id="sb-mode")
                yield Static("", id="sb-words")
                yield Static("", id="sb-path")
                yield Static(date.today().strftime("%Y-%m-%d"), id="sb-date")
            yield Footer()

        def on_mount(self) -> None:
            self.sub_title = str(self.vault.root)
            self._populate_tree()
            self.query_one("#backlinks-table", DataTable).add_column("Note", width=24)
            self.query_one("#outline-table", DataTable).add_column("Heading", width=24)

        # ── Tree ────────────────────────────────────────────────────────────────

        def _populate_tree(self) -> None:
            tree = self.query_one("#file-tree", Tree)
            tree.clear()
            tree.root.set_label(self.vault.root.name)
            self._fill_node(tree.root, self.vault.root)
            tree.root.expand()

        def _fill_node(self, node, folder: Path) -> None:
            items = sorted(folder.iterdir())
            for item in items:
                if item.is_dir() and not item.name.startswith("."):
                    branch = node.add(f"📁 {item.name}", expand=False)
                    self._fill_node(branch, item)
            for item in items:
                if item.is_file() and item.suffix == ".md":
                    node.add_leaf(f"📄 {item.stem}", data=item)

        @on(Tree.NodeSelected, "#file-tree")
        def _tree_selected(self, e: Tree.NodeSelected) -> None:
            data = e.node.data
            if isinstance(data, Path) and data.is_file():
                self.load_note(self.vault.note(data))

        # ── Note Loading ────────────────────────────────────────────────────────

        def load_note(self, note: Note) -> None:
            self.current_note = note
            self._edit_mode = False
            self._completion_active = False
            self._wl_bracket_start = None

            viewer = self.query_one("#viewer", Markdown)
            editor = self.query_one("#editor", TextArea)
            viewer.display = True
            editor.display = False

            viewer.update(note.raw)
            self._set_mode("NORMAL")
            self._update_status()
            self._update_backlinks()
            self._update_outline()
            self._update_properties()

        def _update_status(self) -> None:
            n = self.current_note
            self.query_one("#sb-words", Static).update(f"W:{n.word_count()}" if n else "")
            self.query_one("#sb-path", Static).update(n.rel if n else "")

        def _update_backlinks(self) -> None:
            tbl = self.query_one("#backlinks-table", DataTable)
            tbl.clear()
            self._backlink_notes = []
            if self.current_note:
                bls = self.vault.backlinks(self.current_note)
                self._backlink_notes = bls
                for bl in bls:
                    tbl.add_row(bl.name)
                if not bls:
                    tbl.add_row("[dim]Нет backlinks[/dim]")

        def _update_outline(self) -> None:
            tbl = self.query_one("#outline-table", DataTable)
            tbl.clear()
            if self.current_note:
                headings = self.current_note.outline()
                if headings:
                    for level, heading in headings:
                        tbl.add_row(f"{'  ' * (level-1)}[dim]{'#'*level}[/dim] {heading}")
                else:
                    tbl.add_row("[dim]Нет заголовков[/dim]")

        def _update_properties(self) -> None:
            view = self.query_one("#properties-view", Static)
            if self.current_note and self.current_note.meta:
                lines = [f"[bold]{k}:[/bold] {v}" for k, v in self.current_note.meta.items()]
                view.update("\n".join(lines))
            else:
                view.update("[dim]No properties[/dim]")

        @on(DataTable.RowSelected, "#backlinks-table")
        def _bl_selected(self, e: DataTable.RowSelected) -> None:
            idx = e.cursor_row
            if 0 <= idx < len(self._backlink_notes):
                self.load_note(self._backlink_notes[idx])

        # ── WikiLink Autocomplete ───────────────────────────────────────────────

        @on(TextArea.Changed, "#editor")
        def _on_editor_changed(self, e: TextArea.Changed) -> None:
            if not self._edit_mode or self._completion_active:
                return
            editor: TextArea = self.query_one("#editor", TextArea)
            row, col = editor.cursor_location
            try:
                line = editor.document.get_line(row)
            except Exception:
                return
            if not isinstance(line, str):
                return
            text_before = line[:col]
            m = re.search(r"\[\[([^\]\n]*)$", text_before)
            if not m:
                return

            self._completion_active = True
            self._wl_bracket_start = (row, m.start())

            def _done(note_name: Optional[str]) -> None:
                self._completion_active = False
                if note_name:
                    self._insert_wikilink(note_name)
                self.query_one("#editor", TextArea).focus()

            self.push_screen(WikiLinkScreen(self.vault), _done)

        def _insert_wikilink(self, note_name: str) -> None:
            """Replace [[ at stored position with [[note_name]]."""
            if self._wl_bracket_start is None:
                return
            editor = self.query_one("#editor", TextArea)
            row, bc = self._wl_bracket_start
            # Replace exactly the 2-char "[["
            editor.replace(f"[[{note_name}]]", (row, bc), (row, bc + 2))
            self._wl_bracket_start = None

        # ── Mode helpers ─────────────────────────────────────────────────────────

        def _enter_edit_mode(self) -> None:
            if not self.current_note:
                return
            self._edit_mode = True
            viewer = self.query_one("#viewer", Markdown)
            editor = self.query_one("#editor", TextArea)
            editor.load_text(self.current_note.raw)
            viewer.display = False
            editor.display = True
            editor.focus()
            self._set_mode("INSERT")
            self.notify("[[ wikilink   ^S :w save   Esc normal", timeout=3)

        def _exit_edit_mode(self) -> None:
            self._edit_mode = False
            self._completion_active = False
            viewer = self.query_one("#viewer", Markdown)
            editor = self.query_one("#editor", TextArea)
            if self.current_note:
                viewer.update(self.current_note.raw)
            editor.display = False
            viewer.display = True
            self._set_mode("NORMAL")
            try:
                self.query_one("#file-tree", Tree).focus()
            except Exception:
                pass

        def _set_mode(self, mode: str) -> None:
            color = "green" if mode == "INSERT" else "white"
            self.query_one("#sb-mode", Static).update(
                f"[bold {color}]{mode}[/bold {color}]"
            )

        # ── Mode actions ──────────────────────────────────────────────────────

        def action_noop(self) -> None:
            """Swallow modifier-only key events (Caps Lock, etc.)."""

        # Some terminals encode Caps Lock differently — catch all variants here
        _CAPS_LOCK_KEYS = frozenset({"caps_lock", "capslock", "f13"})

        def on_key(self, event) -> None:
            if event.key in self._CAPS_LOCK_KEYS:
                event.prevent_default()
                event.stop()

        def action_enter_edit(self) -> None:
            """i — enter INSERT mode (vim's i)."""
            if not self._edit_mode:
                self._enter_edit_mode()

        def action_normal_mode(self) -> None:
            """Escape — return to NORMAL mode."""
            if self._edit_mode:
                self._exit_edit_mode()

        # ── Motion ────────────────────────────────────────────────────────────

        def action_vim_down(self) -> None:
            if self._edit_mode:
                return
            fid = getattr(self.focused, "id", None)
            if fid == "file-tree":
                try:
                    self.query_one("#file-tree", Tree).action_cursor_down()
                except Exception:
                    pass
            else:
                self.query_one("#content-panel").scroll_down(animate=False)

        def action_vim_up(self) -> None:
            if self._edit_mode:
                return
            fid = getattr(self.focused, "id", None)
            if fid == "file-tree":
                try:
                    self.query_one("#file-tree", Tree).action_cursor_up()
                except Exception:
                    pass
            else:
                self.query_one("#content-panel").scroll_up(animate=False)

        def action_vim_top(self) -> None:
            if self._edit_mode:
                return
            fid = getattr(self.focused, "id", None)
            if fid == "file-tree":
                try:
                    self.query_one("#file-tree", Tree).action_scroll_home()
                except Exception:
                    pass
            else:
                self.query_one("#content-panel").scroll_home(animate=False)

        def action_vim_bottom(self) -> None:
            if self._edit_mode:
                return
            fid = getattr(self.focused, "id", None)
            if fid == "file-tree":
                try:
                    self.query_one("#file-tree", Tree).action_scroll_end()
                except Exception:
                    pass
            else:
                self.query_one("#content-panel").scroll_end(animate=False)

        def action_focus_tree(self) -> None:
            """h — focus file tree."""
            if not self._edit_mode:
                self.query_one("#file-tree", Tree).focus()

        def action_focus_right(self) -> None:
            """l — open note under cursor / focus side panel."""
            if self._edit_mode:
                return
            fid = getattr(self.focused, "id", None)
            if fid == "file-tree":
                tree = self.query_one("#file-tree", Tree)
                node = tree.cursor_node
                if node and isinstance(node.data, Path) and node.data.is_file():
                    self.load_note(self.vault.note(node.data))
                elif node:
                    node.toggle()
            else:
                try:
                    self.query_one("#backlinks-table", DataTable).focus()
                except Exception:
                    pass

        def action_next_panel(self) -> None:
            """Tab — cycle: tree → backlinks → tree."""
            if self._edit_mode:
                return
            fid = getattr(self.focused, "id", None)
            if fid == "file-tree":
                try:
                    self.query_one("#backlinks-table", DataTable).focus()
                except Exception:
                    pass
            else:
                self.query_one("#file-tree", Tree).focus()

        # ── File / vault actions ──────────────────────────────────────────────

        def action_save(self) -> None:
            if not self.current_note or not self._edit_mode:
                return
            content = self.query_one("#editor", TextArea).text
            self.current_note.save(content)
            self.query_one("#viewer", Markdown).update(content)
            self._update_status()
            self.notify(f":w  {self.current_note.name}")

        def action_new_note(self) -> None:
            def _done(name: Optional[str]) -> None:
                if name:
                    note = self.vault.create(name)
                    self._populate_tree()
                    self.load_note(note)
                    self._enter_edit_mode()
            self.push_screen(NewNoteScreen(), _done)

        def action_search(self) -> None:
            self.push_screen(SearchScreen(self.vault),
                             lambda n: self.load_note(n) if n else None)

        def action_switcher(self) -> None:
            self.push_screen(SwitcherScreen(self.vault),
                             lambda n: self.load_note(n) if n else None)

        def action_daily_note(self) -> None:
            self.load_note(self.vault.daily())

        def action_graph(self) -> None:
            self.push_screen(GraphScreen(self.vault))

        def action_tags(self) -> None:
            self.push_screen(TagsScreen(self.vault),
                             lambda n: self.load_note(n) if n else None)

        def action_attach_file(self) -> None:
            """a — copy a file into the vault's attachments folder."""
            def _done(result: Optional[tuple[str, Path]]) -> None:
                if not result:
                    return
                mode, src = result
                try:
                    dest, ref = self.vault.attach(src)
                    if mode == "insert" and self.current_note:
                        if self._edit_mode:
                            self.query_one("#editor", TextArea).insert(f"\n{ref}")
                        else:
                            merged = self.current_note.raw.rstrip("\n") + f"\n\n{ref}\n"
                            self.current_note.save(merged)
                            self.query_one("#viewer", Markdown).update(merged)
                            self._update_status()
                    self.notify(f"📎 {dest.name}  {ref}")
                except Exception as ex:
                    self.notify(f"Attach failed: {ex}", severity="error")

            self.push_screen(AttachFileScreen(self.vault, self.current_note), _done)

        def action_bookmark(self) -> None:
            if self.current_note:
                self.vault.add_bookmark(self.current_note)
                self.notify(f"Bookmark: {self.current_note.name}")

        def action_random_note(self) -> None:
            note = self.vault.random()
            if note:
                self.load_note(note)

        def action_templates(self) -> None:
            if not self.current_note:
                self.notify("Сначала выберите заметку", severity="warning")
                return

            def _insert(tmpl: Optional[Note]) -> None:
                if not tmpl or not self.current_note:
                    return
                import datetime
                now = datetime.datetime.now()
                content = tmpl.body
                content = content.replace("{{date}}", now.strftime("%Y-%m-%d"))
                content = content.replace("{{time}}", now.strftime("%H:%M"))
                content = content.replace("{{title}}", self.current_note.name)
                merged = self.current_note.raw.rstrip("\n") + "\n\n" + content
                self.current_note.save(merged)
                self.query_one("#viewer", Markdown).update(merged)
                if self._edit_mode:
                    self.query_one("#editor", TextArea).load_text(merged)
                self.notify(f"Template: {tmpl.name}")

            self.push_screen(TemplateScreen(self.vault), _insert)

        def action_quit_normal(self) -> None:
            """q — quit (in INSERT mode TextArea eats 'q', so this only fires in NORMAL)."""
            if not self._edit_mode:
                self.action_quit()

        def action_quit(self) -> None:
            self.exit()


# ─── CLI Commands ──────────────────────────────────────────────────────────────

@click.group(invoke_without_command=True, context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--vault", "-v", default=".", type=click.Path(),
              metavar="PATH", help="Vault directory (default: current dir)")
@click.pass_context
def cli(ctx: click.Context, vault: str) -> None:
    """Obsidian CLI — терминальный интерфейс для вашего Obsidian vault.

    \b
    Примеры:
      ob                                  # текущая папка как vault
      ob -v ~/Documents/my-vault          # конкретный vault
    """
    ctx.ensure_object(dict)
    vp = Path(vault).expanduser().resolve()
    ctx.obj["vault"] = Vault(vp)
    if ctx.invoked_subcommand is None:
        if not vp.exists():
            raise click.BadParameter(f"Vault не найден: {vault}", param_hint="--vault/-v")
        if not HAS_TUI:
            click.echo("textual не установлен. Запустите: pip install textual", err=True)
            sys.exit(1)
        ObsidianApp(ctx.obj["vault"]).run()


@cli.command()
@click.argument("query")
@click.pass_context
def search(ctx: click.Context, query: str) -> None:
    """Полнотекстовый поиск по vault."""
    vault: Vault = ctx.obj["vault"]
    results = vault.search(query)
    if not results:
        click.echo("Ничего не найдено.")
        return
    for note, hits in results:
        click.echo(f"\n\033[1m{note.rel}\033[0m")
        for lineno, text in hits[:5]:
            ln = str(lineno) if lineno > 0 else "-"
            click.echo(f"  {ln:>4}: {text[:80]}")


@cli.command()
@click.argument("name")
@click.pass_context
def new(ctx: click.Context, name: str) -> None:
    """Создать новую заметку."""
    vault: Vault = ctx.obj["vault"]
    note = vault.create(name)
    click.echo(f"Создана: {note.rel}")


@cli.command()
@click.pass_context
def daily(ctx: click.Context) -> None:
    """Открыть/создать сегодняшнюю ежедневную заметку."""
    vault: Vault = ctx.obj["vault"]
    note = vault.daily()
    click.echo(f"Daily note: {note.rel}")
    import subprocess
    subprocess.run(["open", str(note.path)])


@cli.command()
@click.pass_context
def tags(ctx: click.Context) -> None:
    """Показать все теги в vault."""
    vault: Vault = ctx.obj["vault"]
    all_tags = vault.all_tags()
    if not all_tags:
        click.echo("Теги не найдены.")
        return
    for tag, notes in all_tags.items():
        note_names = ", ".join(n.name for n in notes[:5])
        suffix = f" … (+{len(notes)-5})" if len(notes) > 5 else ""
        click.echo(f"  #{tag} ({len(notes)}): {note_names}{suffix}")


@cli.command()
@click.argument("note_name")
@click.pass_context
def backlinks(ctx: click.Context, note_name: str) -> None:
    """Показать backlinks для заметки."""
    vault: Vault = ctx.obj["vault"]
    note = vault.by_name(note_name)
    if not note:
        click.echo(f"Заметка '{note_name}' не найдена.", err=True)
        sys.exit(1)
    bls = vault.backlinks(note)
    if bls:
        click.echo(f"Backlinks для «{note.name}»:")
        for bl in bls:
            click.echo(f"  ← {bl.rel}")
    else:
        click.echo("Backlinks не найдены.")


@cli.command()
@click.pass_context
def graph(ctx: click.Context) -> None:
    """Показать граф связей между заметками."""
    vault: Vault = ctx.obj["vault"]
    notes = vault.notes()
    edges = vault.graph_edges()
    adj: dict[str, set[str]] = {n.name: set() for n in notes}
    for a, b in edges:
        adj.setdefault(a, set()).add(b)
    for node, targets in sorted(adj.items(), key=lambda x: -len(x[1])):
        inbound = [n for n, ts in adj.items() if node in ts and n != node]
        click.echo(f"{'●' if targets or inbound else '○'} {node}  "
                   f"({len(targets)} out, {len(inbound)} in)")
        for t in sorted(targets):
            click.echo(f"    ├─→ {t}")
        for bl in sorted(inbound):
            click.echo(f"    ←─ {bl}")


@cli.command("list")
@click.pass_context
def cmd_list(ctx: click.Context) -> None:
    """Показать все заметки в vault."""
    vault: Vault = ctx.obj["vault"]
    notes = vault.notes()
    if not notes:
        click.echo("В vault нет заметок.")
        return
    for note in notes:
        wc = note.word_count()
        tags_str = " ".join(f"#{t}" for t in note.tags()[:3])
        click.echo(f"  {note.rel:<40} {wc:>5}w  {tags_str}")


@cli.command()
@click.pass_context
def random(ctx: click.Context) -> None:
    """Открыть случайную заметку."""
    vault: Vault = ctx.obj["vault"]
    note = vault.random()
    if note:
        click.echo(f"Случайная заметка: {note.rel}")
        import subprocess
        subprocess.run(["open", str(note.path)])
    else:
        click.echo("В vault нет заметок.")


@cli.command()
@click.argument("file", type=click.Path(exists=True))
@click.option("--note", "-n", default=None, metavar="NAME",
              help="Append embed reference to this note")
@click.option("--insert", is_flag=True, default=False,
              help="Append reference even without --note if current dir has exactly one note")
@click.pass_context
def attach(ctx: click.Context, file: str, note: Optional[str], insert: bool) -> None:
    """Copy FILE into the vault's attachments folder.

    \b
    Examples:
      ob attach ~/Downloads/diagram.png
      ob -v ~/vault attach ~/Downloads/photo.jpg --note "Project Notes"
    """
    vault: Vault = ctx.obj["vault"]
    src = Path(file).expanduser().resolve()

    dest, ref = vault.attach(src)

    try:
        display = dest.relative_to(vault.root)
    except ValueError:
        display = dest
    click.echo(f"Attached: {display}")
    click.echo(f"Reference: {ref}")

    if note:
        n = vault.by_name(note)
        if not n:
            click.echo(f"Note '{note}' not found — creating.", err=True)
            n = vault.create(note)
        merged = n.raw.rstrip("\n") + f"\n\n{ref}\n"
        n.save(merged)
        click.echo(f"Inserted {ref} into '{n.name}'")


if __name__ == "__main__":
    cli()
