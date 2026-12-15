import sqlite3

import pytest

from app.ai_chat.local_documents import (
    DocumentSource, LocalDocumentIndex, gather_sources, load_preview,
)
from app.common.database import Database


def test_search_supports_korean_substrings_rank_group_and_literals(tmp_path):
    index = LocalDocumentIndex(tmp_path / 'search.db')
    index.sync([
        DocumentSource('1', '정기점검 안내', '업무 / CDD', '접근 권한 확인', modified='2026-12-16'),
        DocumentSource('2', '가이드', '업무 / CDD', 'CDD 정기점검과 query "quoted" 확인', modified='2026-12-17'),
        DocumentSource('3', '테스트', '개인', 'CDD 기점검', modified='2026-12-18'),
    ])
    assert [row.id for row in index.search('기점검')] == ['1', '3', '2']
    assert [row.id for row in index.search('점검', fields=('title',))] == ['1']
    assert [row.id for row in index.search('CDD 점검', group='업무 / CDD')] == ['1', '2']
    assert '"quoted"' in index.search('"quoted"')[0].snippet
    assert index.search('no-match') == []
    assert [row.id for row in index.search('점검', order='recent')] == ['3', '2', '1']


def test_incremental_cache_policy_registry_and_preview(tmp_path):
    db = Database(str(tmp_path / 'main.db'))
    item = db.save_document('[업무/CDD] 가이드', 'Example Alpha')
    folder = tmp_path / 'registered'
    folder.mkdir()
    db.add_folder(str(folder))
    folder_id = db.folders()[0]['id']
    doc = folder / '테스트.md'
    doc.write_text('example omega', encoding='utf-8')
    external = tmp_path / 'secret.md'
    external.write_text('not registered', encoding='utf-8')
    link = folder / 'external.md'
    try:
        link.symlink_to(external)
    except OSError:
        pass

    index = LocalDocumentIndex(tmp_path / 'search.db')
    assert index.sync(gather_sources(db))['count'] == 2
    found = index.search('테스트')[0]
    assert index.search('omega') == []
    assert load_preview(db, found.id) == 'example omega'
    assert load_preview(db, f'file:{folder_id}:../secret.md') is None
    assert load_preview(db, f'file:{folder_id}:external.md') is None
    assert index.search('Alpha')[0].id == f'document:{item}'
    db.save_document('[업무/CDD] 가이드', 'Example Bravo', item)
    index.sync(gather_sources(db, {folder_id: 'body'}))
    assert index.search('Alpha') == []
    assert index.search('Bravo')
    assert len(index.search('omega')) == 1
    index.sync(gather_sources(db, {folder_id: 'title'}))
    assert index.search('omega') == []
    if index.fts:
        with sqlite3.connect(index.path) as conn:
            assert conn.execute("SELECT body FROM docs_search WHERE id=?", (found.id,)).fetchone()[0] == ''
    db.remove_folder(folder_id)
    index.sync(gather_sources(db))
    assert not load_preview(db, found.id) and not index.search('테스트')
    assert index.status()['count'] == 1
    index.clear()
    assert index.status()['count'] == 0 and index.status()['updated_at'] is None


def test_fallback_and_atomic_inventory_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(LocalDocumentIndex, '_probe_fts', staticmethod(lambda _db: False))
    index = LocalDocumentIndex(tmp_path / 'search.db')
    index.sync([DocumentSource('before', '정기점검')])
    assert index.search('기점검')[0].id == 'before'

    def broken():
        yield DocumentSource('after', '새 문서')
        raise RuntimeError('source unavailable')
    with pytest.raises(RuntimeError):
        index.sync(broken())
    assert index.search('기점검') and not index.search('문서')
