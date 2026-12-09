"""Versioned SQLite storage. All migrations are atomic and forward-only."""
from __future__ import annotations

import argparse
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 2
MIGRATIONS = {
    1: [
        """CREATE TABLE projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL,
            budget_cents INTEGER NOT NULL CHECK(budget_cents >= 0),
            archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        """CREATE TABLE budgets (
            project_id TEXT NOT NULL REFERENCES projects(id), category TEXT NOT NULL,
            limit_cents INTEGER NOT NULL CHECK(limit_cents >= 0),
            PRIMARY KEY(project_id, category))""",
        """CREATE TABLE batches (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft'
                CHECK(status IN ('draft','submitted','approved','paid','rejected','cancelled')),
            required_json TEXT NOT NULL DEFAULT '[]', revision INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        """CREATE TABLE documents (
            id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
            name TEXT NOT NULL, sha256 TEXT NOT NULL, content BLOB NOT NULL,
            parsed_json TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(batch_id, name), UNIQUE(batch_id, sha256))""",
        """CREATE TABLE expenses (
            id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
            category TEXT NOT NULL, description TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            expense_date TEXT NOT NULL, invoice_id TEXT NOT NULL DEFAULT '',
            document_id TEXT REFERENCES documents(id))""",
        """CREATE TABLE reviews (
            id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
            revision INTEGER NOT NULL, report_json TEXT NOT NULL,
            rules_json TEXT, created_at TEXT NOT NULL)""",
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL REFERENCES projects(id),
            batch_id TEXT REFERENCES batches(id), action TEXT NOT NULL, actor TEXT NOT NULL,
            detail_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
    ],
    2: [
        """CREATE TABLE corrections (
            document_id TEXT PRIMARY KEY REFERENCES documents(id),
            values_json TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL,
            updated_at TEXT NOT NULL)""",
        """CREATE TABLE pairs (
            id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batches(id),
            invoice_document_id TEXT NOT NULL REFERENCES documents(id),
            payment_document_id TEXT NOT NULL REFERENCES documents(id),
            finding_json TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(batch_id, invoice_document_id), UNIQUE(batch_id, payment_document_id),
            CHECK(invoice_document_id != payment_document_id))""",
        "CREATE INDEX batches_project_status ON batches(project_id, status)",
        "CREATE INDEX documents_hash ON documents(sha256)",
        "CREATE INDEX expenses_invoice ON expenses(invoice_id)",
        "CREATE INDEX reviews_batch_revision ON reviews(batch_id, revision)",
    ],
}


def default_db_path() -> Path:
    return Path(os.getenv('UNIGUARD_DB_PATH', 'data/uniguard.sqlite3')).expanduser()


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    def connect(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA foreign_keys=ON')
        con.execute('PRAGMA busy_timeout=30000')
        return con

    @contextmanager
    def transaction(self, *, write=False):
        con = self.connect()
        try:
            con.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            con.close()

    def migrate(self):
        with self.transaction(write=True) as con:
            version = con.execute('PRAGMA user_version').fetchone()[0]
            if version > SCHEMA_VERSION:
                raise ValueError(f'Database version {version} is newer than supported {SCHEMA_VERSION}')
            for target in range(version + 1, SCHEMA_VERSION + 1):
                for statement in MIGRATIONS[target]:
                    con.execute(statement)
                con.execute(f'PRAGMA user_version={target}')
            if con.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Database foreign key validation failed')
        # SQLite may contain private documents. Keep newly-created database owner-only.
        self.path.chmod(0o600)

    def backup(self, destination: str | Path):
        target = Path(destination)
        if target.resolve() == self.path.resolve() or target.exists():
            raise ValueError('Backup destination must be a new file')
        target.parent.mkdir(parents=True, exist_ok=True)
        source = self.connect()
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()
        target.chmod(0o600)
        return target


def main():
    parser = argparse.ArgumentParser(description='UniGuard database migration and backup')
    parser.add_argument('--db', type=Path, default=default_db_path())
    parser.add_argument('command', choices=['migrate', 'status', 'backup'])
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.command == 'backup':
        if not args.output or not args.db.is_file():
            parser.error('backup requires an existing --db and a new --output')
        # Back up before migration, including when the source has an older schema.
        database = object.__new__(Database)
        database.path = args.db
        print(database.backup(args.output))
    elif args.command == 'status':
        if not args.db.is_file():
            parser.error('database does not exist')
        with sqlite3.connect(f'{args.db.resolve().as_uri()}?mode=ro', uri=True) as con:
            print(f'schema_version={con.execute("PRAGMA user_version").fetchone()[0]}')
            print(f'integrity={con.execute("PRAGMA integrity_check").fetchone()[0]}')
    else:
        Database(args.db)
        print(f'schema_version={SCHEMA_VERSION}')


if __name__ == '__main__':
    main()
