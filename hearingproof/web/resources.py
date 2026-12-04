"""Allowlisted resources for the local browser workbench."""

from pathlib import Path

from ..storage.ledger import RuleError


ROOT = Path(__file__).resolve().parent
CONTENT_TYPES = {".css": "text/css", ".js": "text/javascript", ".html": "text/html"}
ASSETS = frozenset({"app.css", "app.js", "ui.js", "listen.js", "editor.js", "batches.js", "publish.js", "reports.js", "planning.js", "queue.js", "terms.js", "playlist.js", "worksheet.js"})


def resource(parts):
    if parts == ["workbench"]:
        filename = "index.html"
    elif len(parts) == 3 and parts[:2] == ["workbench", "assets"] and parts[2] in ASSETS:
        filename = parts[2]
    else:
        raise RuleError("Unknown workbench resource", 404)
    file = ROOT / "assets" / filename
    return 200, file.read_bytes(), CONTENT_TYPES[file.suffix] + "; charset=utf-8"
