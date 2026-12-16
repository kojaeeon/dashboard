from dataclasses import replace

import pytest

from app.codegen.extra_vo import ExtraVo, VoField, render_extra_vo


COMMON = ExtraVo('common', 'PagingVo', 'demo.common', (VoField('offset', 'int'),))
SERVICE = ExtraVo('service', 'OrdersVo', 'demo.orders',
                  (VoField('amount', 'BigDecimal'), VoField('attachment', 'byte[]')))


def test_common_and_service_have_independent_java_sources():
    common, service = map(render_extra_vo, (COMMON, SERVICE))
    assert common.path == 'docs/output/demo/common/PagingVo.java'
    assert 'public int getOffset()' in common.content
    assert 'private java.math.BigDecimal amount;' in service.content
    assert 'public void setAttachment(byte[] attachment)' in service.content


@pytest.mark.parametrize('vo', (
    replace(COMMON, kind='unknown'),
    replace(COMMON, class_name='class'),
    replace(COMMON, package_path='demo/../../'),
    replace(COMMON, fields=()),
    replace(COMMON, fields=(VoField('x', 'int'), VoField('x', 'long'))),
    replace(COMMON, fields=(VoField('x', 'int'), VoField('X', 'long'))),
    replace(COMMON, fields=(VoField('Class', 'String'),)),
    replace(COMMON, fields=(VoField('x', 'String; int injected'),)),
))
def test_rejects_ambiguous_or_unsafe_java(vo):
    with pytest.raises(ValueError):
        render_extra_vo(vo)


def test_only_explicit_extra_template_used(tmp_path):
    (tmp_path / 'vo.java.j2').write_text('base template stays separate', encoding='utf-8')
    assert 'public class PagingVo' in render_extra_vo(COMMON, tmp_path).content
    (tmp_path / 'extraVo.java.j2').write_text('custom {{ kind }} {{ class_name }}', encoding='utf-8')
    assert render_extra_vo(COMMON, tmp_path).content == 'custom common PagingVo'
