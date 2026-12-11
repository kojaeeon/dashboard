from app.ai_chat.roles import question_preview


def test_short_question_stays_open():
    assert question_preview('한 줄 질문') is None
    assert question_preview('한 줄\n' * 12) is None
    assert question_preview('가' * 1000) is None


def test_long_question_has_bounded_preview():
    assert question_preview('코드 리뷰 요청\n' + '\n'.join(['select 1;'] * 15)) == '코드 리뷰 요청 select 1;…'
    assert question_preview('가' * 1001) == '가' * 160 + '…'
