.PHONY: install uninstall reinstall check

# Detect the right pip: prefer the one next to the active python3
PIP := $(shell python3 -m pip --version > /dev/null 2>&1 && echo "python3 -m pip" || echo "pip3")

# ── Install ────────────────────────────────────────────────────────────────────
install:
	@echo "→ Installing ob in editable mode…"
	$(PIP) install -e . --break-system-packages --quiet
	@echo ""
	@echo "✓ Done. Run  ob --help  to get started."

# ── Uninstall ──────────────────────────────────────────────────────────────────
uninstall:
	@echo "→ Removing obsidian-cli…"
	$(PIP) uninstall -y obsidian-cli --break-system-packages 2>/dev/null || true
	@echo "✓ Uninstalled."

# ── Reinstall (clean slate) ────────────────────────────────────────────────────
reinstall: uninstall install

# ── Sanity check ──────────────────────────────────────────────────────────────
check:
	@python3 -c "import ast, pathlib; \
	    src = pathlib.Path('ob.py').read_text(); \
	    ast.parse(src); \
	    print('ob.py  — syntax OK')"
	@ob --help > /dev/null && echo "ob     — command OK" || echo "ob     — not found (run make install)"
