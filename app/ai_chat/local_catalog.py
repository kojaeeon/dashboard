"""Read database catalog metadata and render SQL examples, never execute them."""
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Protocol


class CatalogError(ValueError):
    pass


@dataclass(frozen=True)
class TableRef:
    schema: str
    name: str


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool
    default: str | None
    generated: bool = False
    pk_order: int = 0
    remarks: str = ''
    length: int | None = None
    scale: int | None = None
    string_length: int | None = None
    string_unit: str = ''


@dataclass(frozen=True)
class Snapshot:
    table: TableRef
    columns: tuple[Column, ...]
    synced_at: str
    dialect: str
    cached: bool = False
    warning: str | None = None
    remarks: str = ''
    details_loaded: bool = True
    catalog_name: str = ''


@dataclass(frozen=True)
class SavedMetadata:
    source_key: str
    profile_label: str
    saved_at: str
    snapshot: Snapshot


@dataclass(frozen=True)
class Example:
    sql: str
    bindings: tuple[str, ...] = ()


class Source(Protocol):
    key: str
    dialect: str

    def search(self, term: str, schema: str, limit: int) -> list[TableRef]: ...
    def columns(self, ref: TableRef) -> tuple[Column, ...]: ...


def _like(term):
    return '%' + term.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'


class SQLiteSource:
    dialect = 'sqlite'

    def __init__(self, path):
        self._path = Path(path).expanduser().resolve()
        # Keep the path private even in the cache's connection identifier.
        self.key = 'sqlite:' + hashlib.sha256(str(self._path).encode()).hexdigest()

    def _connect(self):
        conn = sqlite3.connect(self._path.as_uri() + '?mode=ro', uri=True, timeout=2)
        conn.execute('PRAGMA trusted_schema=OFF')
        return conn

    def search(self, term, schema, limit):
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT "schema", name FROM pragma_table_list
                WHERE "schema" = 'main' AND type = 'table'
                  AND substr(name, 1, 7) <> 'sqlite_'
                  AND lower(name) LIKE lower(?) ESCAPE '!'
                  AND (? = '' OR lower("schema") = lower(?))
                ORDER BY name COLLATE NOCASE, name LIMIT ?
            """, (_like(term), schema, schema, limit))
            return [TableRef(*row) for row in rows]

    def namespaces(self):
        return [('', 'main')]

    def columns(self, ref):
        if ref.schema != 'main' or ref.name.lower().startswith('sqlite_'):
            return ()
        with closing(self._connect()) as conn:
            ordinary = conn.execute("""
                SELECT wr FROM pragma_table_list
                WHERE "schema" = 'main' AND type = 'table' AND name = ?
            """, (ref.name,)).fetchone()
            if ordinary is None:
                return ()
            rows = conn.execute("""
                SELECT name, type, "notnull", dflt_value, pk, hidden
                FROM pragma_table_xinfo(?, 'main') ORDER BY cid
            """, (ref.name,)).fetchall()
            pk_index = conn.execute("""
                SELECT 1 FROM pragma_index_list(?, 'main') WHERE origin = 'pk' LIMIT 1
            """, (ref.name,)).fetchone()
            rowid_key = not ordinary[0] and pk_index is None and sum(bool(r[4]) for r in rows) == 1
            return tuple(
                Column(name, kind or 'BLOB', not bool(notnull or auto), default,
                       bool(hidden or auto), int(pk))
                for name, kind, notnull, default, pk, hidden in rows
                for auto in (rowid_key and pk == 1 and kind.upper() == 'INTEGER',)
                if hidden != 1
            )


_DB2_TABLES = """
SELECT RTRIM(TABSCHEMA), RTRIM(TABNAME)
FROM SYSCAT.TABLES
WHERE TYPE = 'T' AND UPPER(TABNAME) LIKE UPPER(?) ESCAPE '!'
"""
_DB2_COLUMNS = """
SELECT C.COLNAME, C.TYPENAME, C.NULLS, C."DEFAULT", C.GENERATED, C.IDENTITY,
       COALESCE(P.COLSEQ, 0), C.HIDDEN, C."LENGTH", C."SCALE",
       C.REMARKS, C.STRINGUNITSLENGTH, C.TYPESTRINGUNITS, B.REMARKS, CURRENT SERVER
FROM SYSCAT.COLUMNS C
JOIN SYSCAT.TABLES B ON B.TABSCHEMA = C.TABSCHEMA AND B.TABNAME = C.TABNAME
LEFT JOIN (
    SELECT K.TABSCHEMA, K.TABNAME, K.COLNAME, K.COLSEQ
    FROM SYSCAT.KEYCOLUSE K
    JOIN SYSCAT.TABCONST T ON T.TABSCHEMA = K.TABSCHEMA
      AND T.TABNAME = K.TABNAME AND T.CONSTNAME = K.CONSTNAME AND T.TYPE = 'P'
) P ON P.TABSCHEMA = C.TABSCHEMA AND P.TABNAME = C.TABNAME AND P.COLNAME = C.COLNAME
WHERE B.TYPE = 'T' AND C.TABSCHEMA = ? AND C.TABNAME = ?
ORDER BY C.COLNO
"""


def _db2_type(kind, length, scale):
    kind = str(kind).strip()
    if kind in {'DECIMAL', 'NUMERIC'}:
        return f'{kind}({length},{scale})'
    if kind in {'CHAR', 'CHARACTER', 'VARCHAR', 'GRAPHIC', 'VARGRAPHIC', 'BINARY', 'VARBINARY'}:
        return f'{kind}({length})'
    return kind


class Db2Source:
    dialect = 'db2'

    def __init__(self, connect, key='db2'):
        self._factory = connect
        self.key = str(key)

    def search(self, term, schema, limit):
        # FETCH FIRST is generated from a clamped integer, not user text.
        conditional = ' AND UPPER(TABSCHEMA) = UPPER(?)' if schema else ''
        bound = max(1, min(100, int(limit)))
        sql = _DB2_TABLES + conditional + f' ORDER BY TABSCHEMA, TABNAME FETCH FIRST {bound} ROWS ONLY'
        params = (_like(term), schema) if schema else (_like(term),)
        with closing(self._factory()) as conn, closing(conn.cursor()) as cur:
            cur.execute(sql, params)
            return [TableRef(str(a).rstrip(), str(b).rstrip()) for a, b in cur.fetchall()]

    def search_details(self, term, schema, limit):
        conditional = ' AND UPPER(TABSCHEMA) = UPPER(?)' if schema else ''
        bound = max(1, min(100, int(limit)))
        term = _like(str(term or '').strip()[:128])
        sql = """
            SELECT RTRIM(TABSCHEMA), RTRIM(TABNAME), REMARKS
            FROM SYSCAT.TABLES WHERE TYPE = 'T'
              AND (UPPER(TABNAME) LIKE UPPER(?) ESCAPE '!'
                   OR UPPER(REMARKS) LIKE UPPER(?) ESCAPE '!')
        """ + conditional + f' ORDER BY TABSCHEMA, TABNAME FETCH FIRST {bound} ROWS ONLY'
        with closing(self._factory()) as conn, closing(conn.cursor()) as cur:
            cur.execute(sql, (term, term, schema) if schema else (term, term))
            return [(TableRef(str(schema).rstrip(), str(table).rstrip()), str(remarks or '').strip())
                    for schema, table, remarks in cur.fetchall()]

    def namespaces(self):
        with closing(self._factory()) as conn, closing(conn.cursor()) as cur:
            cur.execute("""
                SELECT DISTINCT CURRENT SERVER, RTRIM(TABSCHEMA)
                FROM SYSCAT.TABLES WHERE TYPE = 'T'
                ORDER BY 2 FETCH FIRST 200 ROWS ONLY
            """, ())
            return [(str(catalog or '').strip(), str(schema or '').strip()) for catalog, schema in cur.fetchall()]

    def columns(self, ref):
        return self.metadata(ref)[0]

    def metadata(self, ref):
        with closing(self._factory()) as conn, closing(conn.cursor()) as cur:
            cur.execute(_DB2_COLUMNS, (ref.schema, ref.name))
            rows = cur.fetchall()
        columns = tuple(
            Column(
                str(name), _db2_type(kind, string_length if string_length is not None else length, scale),
                nulls == 'Y', None if default is None else str(default),
                identity == 'Y' or str(generated or '').strip() in {'A', 'D'}, int(pk or 0),
                str(remarks or '').strip(), length,
                scale if str(kind).strip() in {'DECIMAL', 'NUMERIC', 'TIMESTAMP'} else None,
                string_length, str(string_unit or '').strip(),
            )
            for (name, kind, nulls, default, generated, identity, pk, hidden,
                 length, scale, remarks, string_length, string_unit, _, _) in rows
            if str(hidden or '').strip() not in {'S', 'I'} or int(pk or 0) > 0
        )
        if not rows:
            return columns, '', ''
        return columns, str(rows[0][-2] or '').strip(), str(rows[0][-1] or '').strip()


class Catalog:
    """Separate, per-source metadata cache. The cache never contains DB rows or credentials."""

    def __init__(self, cache_path):
        self._path = Path(cache_path)

    def _cache(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._path, timeout=3)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS catalog_snapshot (
                source TEXT, dialect TEXT, schema_name TEXT, table_name TEXT,
                synced_at TEXT NOT NULL, columns_json TEXT NOT NULL,
                PRIMARY KEY (source, dialect, schema_name, table_name)
            )
        """)
        return conn

    def search(self, source, term='', schema='', cached_only=False, limit=30):
        term, schema = str(term).strip()[:128], str(schema).strip()[:128]
        limit = max(1, min(100, int(limit)))
        if cached_only:
            with closing(self._cache()) as conn:
                rows = conn.execute("""
                    SELECT schema_name, table_name FROM catalog_snapshot
                    WHERE source = ? AND dialect = ?
                      AND lower(table_name) LIKE lower(?) ESCAPE '!'
                      AND (? = '' OR lower(schema_name) = lower(?))
                    ORDER BY schema_name, table_name LIMIT ?
                """, (source.key, source.dialect, _like(term), schema, schema, limit))
                return [TableRef(*row) for row in rows]
        try:
            return source.search(term, schema, limit)
        except Exception as exc:
            raise CatalogError('DB 카탈로그를 검색하지 못했습니다. 연결과 메타 조회 권한을 확인하거나 저장본을 선택하세요.') from exc

    def load(self, source, ref, refresh=False, cached_only=False):
        key = source.key, source.dialect, ref.schema, ref.name
        with closing(self._cache()) as conn:
            row = conn.execute("""
                SELECT synced_at, columns_json FROM catalog_snapshot
                WHERE source = ? AND dialect = ? AND schema_name = ? AND table_name = ?
            """, key).fetchone()

            def cached(warning=None):
                stamp, data = row
                saved = json.loads(data)
                legacy = isinstance(saved, list)
                return Snapshot(
                    ref, tuple(Column(**col) for col in (saved if legacy else saved['columns'])),
                    stamp, source.dialect, True, warning, '' if legacy else saved.get('remarks', ''),
                    not legacy or source.dialect != 'db2',
                    '' if legacy else saved.get('catalog_name', ''),
                )

            if cached_only:
                if row:
                    return cached()
                raise CatalogError('선택한 테이블의 메타 저장본이 없습니다.')
            if row and not refresh:
                previous = cached()
                if previous.details_loaded and (source.dialect != 'db2' or previous.catalog_name):
                    return previous
            try:
                metadata = getattr(source, 'metadata', None)
                columns, remarks, catalog_name = metadata(ref) if metadata else (source.columns(ref), '', '')
            except Exception as exc:
                msg = 'DB 메타 조회에 실패했습니다. 연결과 메타 조회 권한을 확인하세요.'
                if row:
                    return cached(msg + ' 최신 여부를 확인하지 못한 저장본입니다.')
                raise CatalogError(msg) from exc
            if not columns:
                if row:
                    with conn:
                        conn.execute("""
                            DELETE FROM catalog_snapshot
                            WHERE source = ? AND dialect = ? AND schema_name = ? AND table_name = ?
                        """, key)
                raise CatalogError('선택한 테이블을 찾지 못했습니다. 스키마와 테이블명을 확인하세요.')
            stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
            with conn:
                conn.execute("""
                    INSERT INTO catalog_snapshot VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT (source, dialect, schema_name, table_name)
                    DO UPDATE SET synced_at=excluded.synced_at, columns_json=excluded.columns_json
                """, (*key, stamp, json.dumps({
                        'columns': [asdict(col) for col in columns], 'remarks': remarks,
                        'catalog_name': catalog_name,
                    }, ensure_ascii=False)))
            return Snapshot(ref, columns, stamp, source.dialect, remarks=remarks, catalog_name=catalog_name)

    def _saved_db(self):
        conn = self._cache()
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS saved_table_metadata (
                    source_key TEXT NOT NULL, profile_label TEXT NOT NULL,
                    dialect TEXT NOT NULL, catalog_name TEXT NOT NULL,
                    schema_name TEXT NOT NULL, table_name TEXT NOT NULL,
                    remarks TEXT NOT NULL, synced_at TEXT NOT NULL, saved_at TEXT NOT NULL,
                    columns_json TEXT NOT NULL,
                    PRIMARY KEY (source_key, dialect, catalog_name, schema_name, table_name)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS saved_table_metadata_lookup
                ON saved_table_metadata(dialect, catalog_name, schema_name, table_name)
            """)
        except BaseException:
            conn.close()
            raise
        return conn

    def save_explicit(self, source, snapshot, profile_label=''):
        """Persist a selected table's definition, separate from the automatic cache."""
        if snapshot.dialect != source.dialect or not snapshot.columns or snapshot.warning or not snapshot.details_loaded:
            raise CatalogError('정상 조회한 메타만 저장할 수 있어요. 새로고침 후 다시 시도하세요.')
        saved_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
        label = str(profile_label).strip()[:120] or snapshot.dialect.upper()
        with closing(self._saved_db()) as conn, conn:
            conn.execute("""
                INSERT INTO saved_table_metadata VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (source_key, dialect, catalog_name, schema_name, table_name)
                DO UPDATE SET profile_label=excluded.profile_label, remarks=excluded.remarks,
                              synced_at=excluded.synced_at, saved_at=excluded.saved_at,
                              columns_json=excluded.columns_json
            """, (source.key, label, snapshot.dialect, snapshot.catalog_name,
                  snapshot.table.schema, snapshot.table.name, snapshot.remarks, snapshot.synced_at, saved_at,
                  json.dumps([asdict(col) for col in snapshot.columns], ensure_ascii=False)))
        return SavedMetadata(source.key, label, saved_at, snapshot)

    def saved_facets(self):
        with closing(self._saved_db()) as conn:
            return conn.execute("""
                SELECT source_key, MAX(profile_label), dialect, catalog_name, schema_name
                FROM saved_table_metadata
                GROUP BY source_key, dialect, catalog_name, schema_name
                ORDER BY 2, dialect, catalog_name, schema_name
            """).fetchall()

    def find_saved(self, term='', *, source_key=None, dialect=None, catalog_name=None, schema=None, limit=50):
        """Search explicit snapshots only; no source objects or network needed."""
        query = """
            SELECT source_key, profile_label, dialect, catalog_name, schema_name,
                   table_name, remarks, synced_at, saved_at, columns_json
            FROM saved_table_metadata
            WHERE (instr(lower(table_name), lower(?)) > 0 OR instr(lower(remarks), lower(?)) > 0 OR ? = '')
        """
        term = str(term or '').strip()[:128]
        params = [term, term, term]
        for field, value in (('source_key', source_key), ('dialect', dialect),
                             ('catalog_name', catalog_name), ('schema_name', schema)):
            if value is not None:
                query += f' AND {field} = ?'
                params.append(value)
        query += ' ORDER BY saved_at DESC, profile_label, catalog_name, schema_name, table_name LIMIT ?'
        params.append(max(1, min(200, int(limit))))
        with closing(self._saved_db()) as conn:
            records = conn.execute(query, params).fetchall()
        return [
            SavedMetadata(source_key, label, saved, Snapshot(
                TableRef(schema, table), tuple(Column(**col) for col in json.loads(columns)),
                synced, dialect, cached=True, remarks=remarks, catalog_name=catalog_name,
            ))
            for source_key, label, dialect, catalog_name, schema, table, remarks, synced, saved, columns in records
        ]


def _quote(value):
    return '"' + value.replace('"', '""') + '"'


def crud(snapshot, include_defaults=False):
    """Return SQL and positional binding labels, not SQL values or execution handles."""
    if snapshot.dialect not in {'sqlite', 'db2'}:
        raise CatalogError('이 DB 유형에는 SQL 예시 생성기가 등록되지 않았습니다.')
    columns = snapshot.columns
    if not columns:
        return {}
    keys = sorted((col for col in columns if col.pk_order), key=lambda col: col.pk_order)
    qtable = '.'.join(map(_quote, (snapshot.table.schema, snapshot.table.name)))
    names = ', '.join(_quote(col.name) for col in columns)
    read = f'SELECT {names}\nFROM {qtable}'
    row_limit = 'LIMIT 100' if snapshot.dialect == 'sqlite' else 'FETCH FIRST 100 ROWS ONLY'
    examples = {'SELECT': Example(f'{read}\n{row_limit};')}
    key_names = tuple(col.name for col in keys)
    if keys:
        where = ' AND '.join(_quote(col.name) + ' = ?' for col in keys)
        examples['SELECT ONE'] = Example(f'{read}\nWHERE {where};', key_names)

    # Insert all writable non-default columns; nullable fields can bind NULL.
    insert = tuple(col for col in columns if not col.generated and
                   (include_defaults or col.default is None))
    if insert:
        fields = ', '.join(_quote(col.name) for col in insert)
        marks = ', '.join('?' for col in insert)
        examples['INSERT'] = Example(f'INSERT INTO {qtable} ({fields})\nVALUES ({marks});',
                                     tuple(col.name for col in insert))
    elif snapshot.dialect == 'sqlite':
        examples['INSERT'] = Example(f'INSERT INTO {qtable} DEFAULT VALUES;')
    elif columns:
        col = next((c for c in columns if not c.generated and c.default is not None), None)
        if col:
            examples['INSERT'] = Example(f'INSERT INTO {qtable} ({_quote(col.name)})\nVALUES (DEFAULT);')

    if keys:
        updatable = tuple(col for col in columns if not col.pk_order and not col.generated)
        if updatable:
            setters = ',\n    '.join(_quote(col.name) + ' = ?' for col in updatable)
            examples['UPDATE'] = Example(f'UPDATE {qtable}\nSET {setters}\nWHERE {where};',
                                         tuple(col.name for col in updatable) + key_names)
        examples['DELETE'] = Example(f'DELETE FROM {qtable}\nWHERE {where};', key_names)
        examples['DELETE CHECK'] = Example(f'{read}\nWHERE {where};', key_names)
    return examples
