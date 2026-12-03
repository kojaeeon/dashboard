from app.common.document_tree import group_documents, split_title


def test_split_title_forms_and_literal_brackets():
    assert split_title('[ 업무 / 정기점검 ] 001-설계').location == '업무 › 정기점검 › 001-설계'
    assert split_title('[QA] 테스트').groups == ('QA',)
    assert split_title('[draft]notes').groups == ()
    assert split_title('[업무//QA] 문서').title == '[업무//QA] 문서'
    assert split_title('기존 문서').location == '미분류 › 기존 문서'


def test_group_counts_include_nested_documents_without_conflating_duplicates():
    tree = group_documents([
        {'id': 1, 'title': '[업무/QA] 체크'},
        {'id': 2, 'title': '[업무/QA] 체크'},
        {'id': 3, 'title': '[업무] 표'},
        {'id': 4, 'title': '운영 메모'},
    ])
    assert tree.count == 4
    assert tree.children['업무'].count == 3
    assert tree.children['업무'].children['QA'].documents == [(1, '체크'), (2, '체크')]
    assert tree.documents == [(4, '운영 메모')]
