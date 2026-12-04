import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class RuleError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def require(mapping, key, label):
    if not isinstance(key, str) or key not in mapping:
        raise RuleError(f"Unknown {label}", 404)
    return mapping[key]


def text_field(value, label, limit=3000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise RuleError(f"{label} must be non-empty text within {limit} characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise RuleError(f"{label} is not valid Unicode text") from error
    return value.strip()


def allocate(state, prefix):
    state["serial"] += 1
    return f"{prefix}-{state['serial']}"


class Ledger:
    def __init__(self, path, initial):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.execute("CREATE TABLE IF NOT EXISTS hearing (id INTEGER PRIMARY KEY, revision INTEGER, document TEXT)")
            db.execute("INSERT OR IGNORE INTO hearing VALUES (1, 0, ?)", (json.dumps(initial),))

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            yield db
        finally:
            db.close()

    def read(self):
        with self._connection() as db:
            revision, document = db.execute("SELECT revision, document FROM hearing WHERE id=1").fetchone()
        return revision, json.loads(document)

    @contextmanager
    def change(self):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            revision, document = db.execute("SELECT revision, document FROM hearing WHERE id=1").fetchone()
            state = json.loads(document)
            try:
                yield revision, state
                updated = json.dumps(state)
                if updated != document:
                    db.execute("UPDATE hearing SET revision=?, document=? WHERE id=1", (revision + 1, updated))
                db.commit()
            except BaseException:
                db.rollback()
                raise
