"""Trusted local inbox for opaque Script signals. Enqueueing never runs code."""
from __future__ import annotations

import argparse
import os
import re
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from app.common.database import Database


_IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z')
_UNSAFE_SCRIPT = re.compile(r'[\\/:<>|"*?\x00-\x1f\x7f]')
_SELECT = 'SELECT id, source, kind, received, state, script, exit_code FROM dashboard_script_signals'


def _identifier(value: str, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f'{label} must be a 1–64 character ASCII identifier')
    return value


def _row_id(value: int) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError('Invalid Script signal ID')
    return value


class ScriptSignals:
    """Store only signal metadata, never a command, arguments or executable path."""

    def __init__(self, db: Database):
        self.db = db
        with self.db.connect() as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS dashboard_script_signals (
                    id INTEGER PRIMARY KEY,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    reference TEXT NOT NULL,
                    received TEXT NOT NULL DEFAULT (
                        STRFTIME('%Y-%m-%dT%H:%M:%fZ','now')
                    ),
                    state TEXT NOT NULL DEFAULT 'pending'
                        CHECK (state IN ('pending','running','succeeded','failed','dismissed')),
                    script TEXT,
                    exit_code INTEGER,
                    UNIQUE (source, reference)
                )
            """)

    def items(self, limit: int = 100) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('Script signal list limit must be 1–500')
        with self.db.connect() as con:
            rows = con.execute(_SELECT + ' ORDER BY id DESC LIMIT ?', (limit,))
            return [dict(row) for row in rows]

    def enqueue(self, source: str, kind: str, reference: str) -> int:
        source = _identifier(source, 'source')
        kind = _identifier(kind, 'kind')
        reference = _identifier(reference, 'reference')
        with self.db.connect() as con:
            con.execute(
                'INSERT INTO dashboard_script_signals(source, kind, reference) VALUES (?, ?, ?) '
                'ON CONFLICT(source, reference) DO NOTHING',
                (source, kind, reference),
            )
            row = con.execute(
                'SELECT id FROM dashboard_script_signals WHERE source=? AND reference=?',
                (source, reference),
            ).fetchone()
            return int(row['id'])

    def claim(self, id: int, script: str) -> None:
        # This is an audit display label written by the local UI, not a path
        # or an execution instruction. The runner independently resolves it.
        if (not isinstance(script, str) or not 1 <= len(script) <= 255 or
                not script.strip() or script in {'.', '..'} or _UNSAFE_SCRIPT.search(script)):
            raise ValueError('Expected a selected standalone script filename')
        with self.db.connect() as con:
            changed = con.execute(
                "UPDATE dashboard_script_signals SET state='running', script=? "
                "WHERE id=? AND state='pending'",
                (script, _row_id(id)),
            ).rowcount
            if changed != 1:
                raise ValueError('Script signal is no longer pending')

    def finish(self, id: int, success: bool, exit_code: int | None) -> None:
        if type(success) is not bool:
            raise ValueError('Script signal result must be success or failure')
        if exit_code is not None and (type(exit_code) is not int or not -(2**63) <= exit_code < 2**63):
            raise ValueError('Invalid script exit code')
        with self.db.connect() as con:
            changed = con.execute(
                "UPDATE dashboard_script_signals SET state=?, exit_code=? WHERE id=? AND state='running'",
                ('succeeded' if success else 'failed', exit_code, _row_id(id)),
            ).rowcount
            if changed != 1:
                raise ValueError('Script signal is no longer running')

    def dismiss(self, id: int) -> None:
        with self.db.connect() as con:
            changed = con.execute(
                "UPDATE dashboard_script_signals SET state='dismissed' WHERE id=? AND state='pending'",
                (_row_id(id),),
            ).rowcount
            if changed != 1:
                raise ValueError('Script signal is no longer pending')


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=None, help='Use an explicit Dashboard SQLite file')
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add', help='Queue opaque metadata only')
    add.add_argument('--db', default=argparse.SUPPRESS, help='Use an explicit Dashboard SQLite file')
    add.add_argument('--source', required=True)
    add.add_argument('--kind', required=True)
    add.add_argument('--reference', required=True)
    args = parser.parse_args(argv)
    try:
        _identifier(args.source, 'source')
        _identifier(args.kind, 'kind')
        _identifier(args.reference, 'reference')
        # Match Dashboard's local workspace configuration without importing
        # NiceGUI or starting its server.
        if args.db is None:
            try:
                from dotenv import load_dotenv
            except ImportError:
                pass
            else:
                load_dotenv(Path.cwd() / '.env')
        path = args.db if args.db is not None else os.getenv('DASHBOARD_DB_PATH', 'data/dashboard.db')
        if not path:
            raise ValueError('Dashboard DB path must not be empty')
        signal_id = ScriptSignals(Database(path)).enqueue(args.source, args.kind, args.reference)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(2, f'error: {exc}\n')
    print(signal_id)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
