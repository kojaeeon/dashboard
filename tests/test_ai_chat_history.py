import json

from app.ai_chat.client import request_bytes
from app.ai_chat.history import History, MAX_CONTEXT, pack_context
from app.common.database import Database


def test_sqlite_isolation_persistence_and_no_images(tmp_path):
    db = Database(str(tmp_path / 'chat.db'))
    chat = History(db)
    one = chat.append(None, '첫 질문', '첫 답변', 'test/demo')
    chat.append(one, '후속 질문', '후속 답변', 'test/demo')
    two = chat.append(None, '별개 질문', '다른 답변', 'test/demo')
    recovered = History(Database(db.path))
    assert set(recovered.threads()) == {one, two}
    assert not recovered.page(None)
    assert json.loads(recovered.context(one)[0]) == [['첫 질문', '첫 답변'], ['후속 질문', '후속 답변']]
    assert json.loads(recovered.context(two)[0]) == [['별개 질문', '다른 답변']]
    assert [r['question'] for r in recovered.page(one)] == ['후속 질문', '첫 질문']


def test_exact_byte_cap_chronological_pairs_and_current_attachment():
    latest = ('최신', '답변\n"*')
    old = ('오래된', '응' * 400_000)
    context, n = pack_context([latest, old])
    assert n == 1 and json.loads(context) == [list(latest)]
    assert pack_context([latest], len(context) - 1) == (b'', 0)
    assert pack_context([latest], len(context)) == (context, 1)
    full, n = pack_context([('x', 'a' * (MAX_CONTEXT - 10))])
    assert len(full) == MAX_CONTEXT and n == 1
    image = b'\x89PNG\r\n\x1a\nonly-current-image'
    header, payload = request_bytes('현재 질문', 'test/demo', image, context).split(b'\n', 1)
    assert json.loads(header)['context_size'] == len(context)
    assert payload == context + image
