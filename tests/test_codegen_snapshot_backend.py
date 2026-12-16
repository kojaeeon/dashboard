from dataclasses import replace

import pytest

from app.ai_chat.local_catalog import Column, Snapshot, TableRef
from app.codegen.local import LocalGenerator, snapshot_java_fields
from app.codegen.service import GenerationRequest


def test_offline_generation_uses_source_dialect_and_keys(tmp_path):
    (tmp_path / 'templateDao.xml.j2').write_text(
        '<mapper>{{ maps.select_sql }}\n{{ maps.insert_sql }}</mapper>', encoding='utf8'
    )
    (tmp_path / 'service.java.j2').write_text('package {{ info.package_path }};', encoding='utf8')

    def unexpected():
        pytest.fail('offline generation opened a connection')

    provider = LocalGenerator(tmp_path, unexpected)
    assert 'Service' in provider.available_targets
    snapshot = Snapshot(TableRef('main', 'DEMO'), (
        Column('FIRST_KEY', 'INTEGER', False, None, True, 2),
        Column('SECOND_KEY', 'VARCHAR(90)', False, None, False, 1),
        Column('VALUE', 'TEXT', True, None),
    ), '', 'sqlite')
    assert snapshot_java_fields(snapshot)[1] == ('secondKey', 'String')
    request = GenerationRequest('main.DEMO', 'Demo', '테스트', 'demo.test', ('Mapper', 'Service'))
    mapper, service = provider.generate_from_snapshot(request, snapshot)
    assert 'SECOND_KEY = #{secondKey} AND FIRST_KEY = #{firstKey}' in mapper.content
    assert 'INSERT INTO main.DEMO (SECOND_KEY' in mapper.content
    assert 'WITH UR' not in mapper.content
    assert 'WITH UR' in provider.generate_from_snapshot(request, replace(snapshot, dialect='db2', columns=(
        *snapshot.columns[:2], replace(snapshot.columns[2], type='CLOB')
    )))[0].content
    assert service.path.endswith('/DemoService.java')
    with pytest.raises(ValueError, match='일치'):
        provider.generate_from_snapshot(replace(request, table_name='main.OTHER'), snapshot)
