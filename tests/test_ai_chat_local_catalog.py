from contextlib import closing
import sqlite3

import pytest

from app.ai_chat.local_catalog import Catalog, CatalogError, Db2Source, SQLiteSource, TableRef, crud


def test_sqlite_metadata_cache_and_crud_are_read_only(tmp_path):
    path = tmp_path / 'db #?.sqlite'
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("""
          CREATE TABLE "Order_%" (
             code TEXT NOT NULL,
             store INTEGER NOT NULL,
             status TEXT DEFAULT 'new',
             "strange""name" TEXT NOT NULL,
             generated TEXT GENERATED ALWAYS AS (upper(status)),
             PRIMARY KEY (store, code)
          );
          CREATE VIEW order_view AS SELECT * FROM "Order_%";
          CREATE TABLE no_key (name TEXT);
          CREATE TABLE row_id (id INTEGER PRIMARY KEY, msg TEXT DEFAULT 'empty');
          CREATE TABLE tricky_pk (id INTEGER PRIMARY KEY DESC, note TEXT);
        """)
    source = SQLiteSource(path)
    cache = Catalog(tmp_path / 'cache.sqlite')
    before = path.read_bytes()
    ref = TableRef('main', 'Order_%')
    assert cache.search(source, '_%') == [ref]
    assert cache.search(source, 'view') == []
    assert cache.search(source, 'no_key', 'missing') == []
    with pytest.raises(CatalogError):
        cache.load(source, ref, cached_only=True)
    snap = cache.load(source, ref)
    assert not snap.cached
    assert snap.synced_at.endswith('+00:00')
    assert snap.columns[0].type == 'TEXT'
    assert snap.columns[2].default == "'new'"
    assert snap.columns[4].generated
    sql = crud(snap)
    assert sql['SELECT'].sql.endswith('LIMIT 100;')
    assert sql['UPDATE'].bindings == ('status', 'strange"name', 'store', 'code')
    assert sql['UPDATE'].sql.endswith('WHERE "store" = ? AND "code" = ?;')
    assert sql['DELETE CHECK'].bindings == sql['DELETE'].bindings
    assert sql['INSERT'].bindings == ('code', 'store', 'strange"name')
    assert '"strange""name"' in sql['INSERT'].sql
    assert crud(snap, include_defaults=True)['INSERT'].bindings[2] == 'status'
    assert set(crud(cache.load(source, TableRef('main', 'no_key')))) == {'SELECT', 'INSERT'}
    rowid = cache.load(source, TableRef('main', 'row_id'))
    assert rowid.columns[0].generated
    assert 'DEFAULT VALUES' in crud(rowid)['INSERT'].sql
    tricky = cache.load(source, TableRef('main', 'tricky_pk'))
    assert not tricky.columns[0].generated
    assert path.read_bytes() == before
    path.rename(path.with_suffix('.offline'))
    assert cache.search(source, '_%', cached_only=True) == [ref]
    assert cache.load(source, ref, cached_only=True, refresh=True).warning is None
    stale = cache.load(source, ref, refresh=True)
    assert stale.cached and stale.warning and stale.synced_at == snap.synced_at


class TraceConnection:
    def __init__(self, statements):
        self.statements = statements

    def close(self):
        pass

    def cursor(self):
        return self

    def execute(self, sql, params):
        self.statements.append((sql, params))

    def fetchall(self):
        sql, _ = self.statements[-1]
        if 'FROM SYSCAT.COLUMNS' not in sql:
            return [('PRODUCT ', 'ORDERS ')]
        return [
            ('CODE', 'VARCHAR', 'N', None, '', 'N', 2, '', 30, 0),
            ('STORE', 'INTEGER', 'N', None, '', 'N', 1, '', 4, 0),
            ('AMOUNT', 'DECIMAL', 'N', '0', '', 'N', 0, '', 10, 2),
            ('SYS_READ_ONLY', 'TIMESTAMP', 'N', None, 'A', 'N', 0, 'S', 10, 6),
        ]


def test_db2_queries_only_catalog_and_bind_values(tmp_path):
    statements = []
    source = Db2Source(lambda: TraceConnection(statements))
    cache = Catalog(tmp_path / 'cache.sqlite')
    ref = TableRef('PRODUCT', 'ORDERS')
    assert cache.search(source, '_%junk', 'PRODUCT') == [ref]
    snapshot = cache.load(source, ref)
    assert snapshot.columns[2].type == 'DECIMAL(10,2)'
    assert crud(snapshot)['UPDATE'].bindings == ('AMOUNT', 'STORE', 'CODE')
    assert crud(snapshot)['SELECT'].sql.endswith('FETCH FIRST 100 ROWS ONLY;')
    assert len(statements) == 2
    assert statements[0][1] == ('%!_!%junk%', 'PRODUCT')
    assert statements[1][1] == ('PRODUCT', 'ORDERS')
    assert all(sql.strip().startswith('SELECT') and 'SYSCAT.' in sql for sql, _ in statements)
    assert cache.search(Db2Source(lambda: None, key='unrelated'), cached_only=True) == []

