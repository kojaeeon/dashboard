"""Local-only Markdown search index, isolated from chat history."""
from __future__ import annotations

import hashlib
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Callable
import re

MAX_BYTES = 512 * 1024
MAX_DOCS = 10_000
FIELDS = ('title', 'group', 'body')


@dataclass(frozen=True)
class DocumentSource:
    id: str
    title: str
    group: str = ''
    body: str | None = None
    path: Path | None = None
    modified: str | float | None = None
    policy: str = 'body'
    root: Path | None = None
    revision: str | None = None
    load_body: Callable[[], str] | None = None


@dataclass(frozen=True)
class DocumentMatch:
    id: str
    title: str
    group: str
    snippet: str
    modified: str
    matched_fields: tuple[str, ...]


def _fold(value: str) -> str:
    return unicodedata.normalize('NFC', value).casefold()


def _protected_path(source: DocumentSource) -> tuple[Path, object] | None:
    if source.path is None or source.root is None:
        return None
    root, candidate = Path(source.root).absolute(), Path(source.path).absolute()
    try:
        parts = candidate.relative_to(root).parts
        if '..' in parts or candidate.suffix.lower() not in ('.md', '.markdown'):
            return None
        if root.is_symlink() or candidate.resolve(strict=True) != candidate:
            return None
        if not candidate.is_file():
            return None
        return candidate, candidate.stat()
    except (OSError, ValueError, RuntimeError):
        return None


class LocalDocumentIndex:
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("""CREATE TABLE IF NOT EXISTS docs (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, folder TEXT NOT NULL,
                body TEXT NOT NULL, modified TEXT NOT NULL, signature TEXT NOT NULL,
                title_fold TEXT NOT NULL, group_fold TEXT NOT NULL, body_fold TEXT NOT NULL
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self.fts = self._probe_fts(db)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=6)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        return db

    @staticmethod
    def _probe_fts(db):
        try:
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='docs_search'").fetchone()
            db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS docs_search USING fts5(
                id UNINDEXED, title, folder, body, tokenize='trigram'
            )""")
            if not exists:
                db.execute("""INSERT INTO docs_search(rowid, id, title, folder, body) SELECT rowid, id, title_fold, group_fold, body_fold FROM docs""")
            # FTS shadow tables have their own legacy deletion behavior on SQLite <3.42.
            if sqlite3.sqlite_version_info >= (3, 42):
                db.execute("INSERT INTO docs_search(docs_search, rank) VALUES ('secure-delete', 1)")
            return True
        except sqlite3.OperationalError as exc:
            if not any(reason in str(exc).lower() for reason in ('no such module', 'no such tokenizer')):
                raise
            return False

    def sync(self, sources):
        """Apply a complete registered-source inventory. Failed inventory iteration rolls back."""
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = {r['id']: r['signature'] for r in db.execute("SELECT id, signature FROM docs")}
            seen = set()
            for source in sources:
                if source.policy not in ('body', 'title', 'off'):
                    raise ValueError('Unknown document indexing policy.')
                if source.policy == 'off':
                    continue
                if len(seen) >= MAX_DOCS:
                    raise ValueError(f'Document index is limited to {MAX_DOCS} documents.')
                modified = str(source.modified or '')
                content = ''
                signature_fields = [source.title, source.group, source.policy, modified]
                path = None
                if source.path is not None:
                    checked = _protected_path(source)
                    if checked is None:
                        continue
                    path, stat = checked
                    modified = modified or datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()
                    signature_fields += [str(path), str(stat.st_mtime_ns), str(stat.st_size)]
                elif source.policy == 'body' and source.load_body is not None:
                    signature_fields.append(source.revision)
                elif source.policy == 'body':
                    content = (source.body or '')[:MAX_BYTES]
                    signature_fields.append(hashlib.sha256(content.encode('utf-8')).hexdigest())
                signature = hashlib.sha256(repr(signature_fields).encode('utf-8')).hexdigest()
                if source.id in seen:
                    continue
                if old.get(source.id) == signature:
                    seen.add(source.id)
                    continue
                if path is not None and source.policy == 'body':
                    try:
                        with path.open('rb') as file:
                            content = file.read(MAX_BYTES).decode('utf-8-sig', errors='replace')
                    except OSError:
                        continue
                if source.policy == 'body' and source.load_body is not None:
                    content = source.load_body()[:MAX_BYTES]
                seen.add(source.id)
                db.execute("""INSERT INTO docs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title, folder=excluded.folder,
                    body=excluded.body, modified=excluded.modified, signature=excluded.signature,
                    title_fold=excluded.title_fold, group_fold=excluded.group_fold, body_fold=excluded.body_fold""",
                    (source.id, source.title, source.group, content, modified, signature,
                     _fold(source.title), _fold(source.group), _fold(content)))
                if self.fts:
                    rowid = db.execute("SELECT rowid FROM docs WHERE id=?", (source.id,)).fetchone()[0]
                    db.execute("DELETE FROM docs_search WHERE rowid=?", (rowid,))
                    db.execute("INSERT INTO docs_search(rowid, id, title, folder, body) VALUES (?, ?, ?, ?, ?)",
                               (rowid, source.id, _fold(source.title), _fold(source.group), _fold(content)))
            deleted = [(i,) for i in old.keys() - seen]
            if self.fts:
                db.executemany("DELETE FROM docs_search WHERE rowid=(SELECT rowid FROM docs WHERE id=?)", deleted)
            db.executemany("DELETE FROM docs WHERE id=?", deleted)
            now = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT OR REPLACE INTO state VALUES ('updated', ?)", (now,))
        return self.status()

    def status(self):
        with closing(self._connect()) as db:
            count, = db.execute("SELECT COUNT(*) FROM docs").fetchone()
            last = db.execute("SELECT value FROM state WHERE name='updated'").fetchone()
        return {'count': count, 'updated_at': last[0] if last else None, 'fts': self.fts}

    def clear(self):
        with closing(self._connect()) as db:
            with db:
                db.execute("DELETE FROM docs")
                db.execute("DELETE FROM state")
                if self.fts:
                    db.execute("DELETE FROM docs_search")
            db.execute("VACUUM")

    def search(self, query: str, fields=FIELDS, group: str | None = None, limit: int = 30,
               order: str = 'relevance') -> list[DocumentMatch]:
        terms = tuple(dict.fromkeys(_fold(query[:200]).split()))[:10]
        columns = {'title': 'title_fold', 'group': 'group_fold', 'body': 'body_fold'}
        fields = tuple(f for f in FIELDS if f in fields)
        if not terms or not fields:
            return []
        clauses, params = [], []
        if self.fts and any(len(t) >= 3 for t in terms):
            # Quoted literals only; short terms still verified through instr().
            query_fts = ' AND '.join('"' + t.replace('"', '""') + '"' for t in terms if len(t) >= 3)
            clauses.append("rowid IN (SELECT rowid FROM docs_search WHERE docs_search MATCH ?)")
            params.append(query_fts)
        for term in terms:
            clauses.append('(' + ' OR '.join(f'instr({columns[f]}, ?) > 0' for f in fields) + ')')
            params.extend([term] * len(fields))
        if group:
            clauses.append("folder = ?")
            params.append(group)
        ranks, rank_args = [], []
        for field, weight in [('title', 12), ('group', 6), ('body', 1)]:
            if field in fields:
                ranks.extend(f'(instr({columns[field]}, ?) > 0) * {weight}' for _ in terms)
                rank_args.extend(terms)
        rank = ' + '.join(ranks)
        sorting = 'modified DESC, score DESC' if order == 'recent' else 'score DESC, modified DESC'
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT *, ({rank}) AS score FROM docs WHERE {' AND '.join(clauses)} "
                f"ORDER BY {sorting}, title_fold, id LIMIT ?",
                [*rank_args, *params, min(100, max(1, int(limit)))],
            ).fetchall()
        results = []
        for row in rows:
            matched = tuple(f for f in fields if any(term in row[columns[f]] for term in terms))
            snippet = ''
            if 'body' in matched:
                pos = min(row['body_fold'].find(t) for t in terms if t in row['body_fold'])
                start = max(0, pos - 30)
                excerpt = row['body'][start:start + 140]
                snippet = ('…' if start else '') + ' '.join(excerpt.split())
                if start + 140 < len(row['body']):
                    snippet += '…'
            results.append(DocumentMatch(row['id'], row['title'], row['folder'], snippet, row['modified'], matched))
        return results



def _split_title(title: str) -> tuple[str, str]:
    # Same grouped-title convention as the MD viewer, without importing its UI.
    title = title.strip()
    match = re.fullmatch(r'^\[([^\[\]\r\n]+)\][ \t]+(.+)$', title)
    if match:
        groups = tuple(part.strip() for part in match[1].split('/'))
        if len(groups) <= 12 and all(groups):
            return match[2].strip(), ' / '.join(groups)
    return title, '미분류'


def _get_policy(policies, folder_id) -> str:
    return (policies or {}).get(folder_id, (policies or {}).get(str(folder_id), 'title'))


def gather_sources(db, folder_policies=None):
    """Build a current inventory, never walking outside registered roots."""
    with db.connect() as conn:
        # Legacy saves have second resolution. Hash the bounded body inside SQLite
        # to detect same-second changes without transferring unchanged text.
        conn.create_function('local_search_revision', 1,
                             lambda value: hashlib.sha256((value or '').encode('utf-8')).hexdigest())
        rows = conn.execute(
            """SELECT id, title, updated_at,
                      CASE WHEN instr(updated_at, '.') > 0 THEN CAST(length(content) AS TEXT)
                           ELSE local_search_revision(substr(content, 1, ?)) END AS revision
                 FROM documents ORDER BY id""", (MAX_BYTES,)
        )
        for row in rows:
            def get_content(item_id=row['id']):
                existing = conn.execute('SELECT substr(content,1,?) FROM documents WHERE id=?',
                                        (MAX_BYTES, item_id)).fetchone()
                return existing[0] if existing else ''
            title, group = _split_title(row['title'])
            # Bind each callback to an open connection during consumption by sync().
            yield DocumentSource(f"document:{row['id']}", title, group, modified=row['updated_at'],
                                 revision=row['revision'], load_body=get_content)
    for folder in db.folders():
        policy = _get_policy(folder_policies, folder['id'])
        if policy == 'off':
            continue
        root = Path(folder['path'])
        try:
            if root.resolve(strict=True) != root.absolute():
                continue
            for path in root.iterdir():
                if path.suffix.lower() not in ('.md', '.markdown'):
                    continue
                title, group = _split_title(path.stem)
                group = root.name if group == '미분류' else f'{root.name} / {group}'
                yield DocumentSource(f"file:{folder['id']}:{path.name}", title, group,
                                     path=path, policy=policy, root=root)
        except (OSError, RuntimeError):
            continue


def load_preview(db, document_id, folder_policies=None) -> str | None:
    """Validate against current DB registries, not paths remembered by the index."""
    kind, _, payload = document_id.partition(':')
    if kind == 'document' and payload.isascii() and payload.isdecimal() and len(payload) <= 18:
        record = db.document(int(payload))
        return record['content'][:MAX_BYTES] if record else None
    folder_id, _, name = payload.partition(':')
    if kind != 'file' or not name or Path(name).name != name or '\\' in name:
        return None
    for folder in db.folders():
        if str(folder['id']) != folder_id or _get_policy(folder_policies, folder['id']) == 'off':
            continue
        root = Path(folder['path'])
        source = DocumentSource(document_id, name, path=root / name, root=root)
        checked = _protected_path(source)
        if checked:
            try:
                with checked[0].open('rb') as file:
                    return file.read(MAX_BYTES).decode('utf-8-sig', errors='replace')
            except OSError:
                return None
    return None
