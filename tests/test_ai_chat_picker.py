from app.ai_chat.history import History
from app.ai_chat.picker import matching
from app.common.database import Database


def test_filters_literal_substrings_in_both_fields_without_reordering():
    items = [(2, 'DB2 조회', ''), (1, '빠른 모델', 'open/test-model'), (3, '매출 10%', '')]
    assert matching(items, '') == items
    assert matching(items, ' 조회 ') == items[:1]
    assert matching(items, 'TEST-MOD') == items[1:2]
    assert matching(items, '%') == items[2:]
    assert matching(items, '없는 항목') == []


def test_latest_ten_and_full_history_after_same_second_append(tmp_path):
    db = Database(tmp_path / 'app.db')
    history = History(db)
    ids = [history.append(None, f'대화 {i}', '응답', 'test/model') for i in range(12)]
    history.append(ids[0], '이어가기', '응답', 'test/model')
    # Make wall-clock times identical to verify ordering is based on latest turn.
    with db.connect() as con:
        con.execute("UPDATE ai_chat_threads SET updated_at='2026-12-09 12:00:00'")
    assert list(history.threads(10)) == [ids[0], *ids[:2:-1]]
    assert len(history.threads()) == 12
    assert history.title(ids[1]) == '대화 1'
