from app.ai_chat.archive import excerpt, find_chats
from app.ai_chat.history import History
from app.common.database import Database


def test_search_scopes_return_one_hit_per_chat_in_activity_order(tmp_path):
    db = Database(tmp_path / 'a.db')
    h = History(db)
    title = h.append(None, '타임스탬프 문서', 'initial', 'demo/model')
    first = h.append(None, 'DB2 날짜', 'TIMESTAMPDIFF 계산', 'demo/model')
    second = h.append(None, 'DB2 SQL', 'timestampdiff 결과', 'demo/model')
    h.append(first, '추가 질문 TIMESTAMPDIFF?', '실제 답변', 'demo/model')
    latest_first = h.page(first)[0]['id']
    found = find_chats(db, 'Ｔｉｍｅｓｔａｍｐｄｉｆｆ')
    assert [(r['id'], r['kind']) for r in found] == [(first, 'question'), (second, 'answer')]
    assert found[0]['hit_id'] == latest_first and found[0]['total'] == 2
    assert len(find_chats(db, 'TIMESTAMPDIFF', limit=1)) == 1
    assert [r['id'] for r in find_chats(db, '타임스탬프', 'title')] == [title]
    assert [r['id'] for r in find_chats(db, 'TIMESTAMPDIFF', 'question')] == [first]
    answers = find_chats(db, 'TIMESTAMPDIFF', 'answer')
    assert [r['id'] for r in answers] == [first, second]
    assert answers[0]['hit_id'] != latest_first
    assert not find_chats(db, '%_')
    assert len(find_chats(db, '')) == 3


def test_excerpt_tracks_casefold_and_wide_letters():
    before, term, after = excerpt('앞 ß ＳＱＬ <literal>', 'ss sql')
    assert (before, term, after) == ('앞 ', 'ß SQL', ' <literal>')
    assert excerpt('긴 답변', '없는 검색어') == ('긴 답변', '', '')


def test_old_match_loads_nearby_turns_only(tmp_path):
    h = History(Database(tmp_path / 'b.db'))
    convo = h.append(None, 'DB2', 'first', 'demo/model')
    for i in range(80):
        h.append(convo, f'question {i}', f'answer {i}', 'demo/model')
    target = find_chats(h.db, 'answer 22', 'answer')[0]['hit_id']
    window = h.newer(convo, target, 10) + h.page(convo, target + 1)
    assert len(window) == 30 and window[10]['answer'] == 'answer 22'
    assert sorted((r['id'] for r in window), reverse=True) == [r['id'] for r in window]
