"""Render validated common and service VOs without opening a database."""
from dataclasses import dataclass
from pathlib import Path
import re

from jinja2 import DictLoader, FileSystemLoader, StrictUndefined, TemplateError
from jinja2.sandbox import ImmutableSandboxedEnvironment

from app.codegen.service import GeneratedFile

TEMPLATE_NAME = 'extraVo.java.j2'
IDENTIFIER = re.compile(r'[a-zA-Z_$][a-zA-Z0-9_$]*')
KEYWORDS = set("""
abstract assert boolean break byte case catch char class const continue default
do double else enum extends final finally float for goto if implements import
instanceof int interface long native new package private protected public return
short static strictfp super switch synchronized this throw throws transient try
void volatile while true false null _ record sealed permits yield var
""".split())
PRIMITIVES = set('boolean byte char double float int long short'.split())
ALIASES = {
    'BigDecimal': 'java.math.BigDecimal', 'BigInteger': 'java.math.BigInteger',
    'Date': 'java.util.Date', 'Timestamp': 'java.sql.Timestamp',
    'Time': 'java.sql.Time', 'LocalDate': 'java.time.LocalDate',
    'LocalDateTime': 'java.time.LocalDateTime', 'LocalTime': 'java.time.LocalTime',
    'Instant': 'java.time.Instant', 'UUID': 'java.util.UUID',
}
JAVA_LANG = set('String Boolean Byte Character Double Float Integer Long Short Object'.split())
DEFAULT_TEMPLATE = """package {{ package_path }};

public class {{ class_name }} {
{% for field in fields %}
    private {{ field.java_type }} {{ field.name }};
{% endfor %}
{% for field in fields %}

    public {{ field.java_type }} get{{ field.suffix }}() {
        return {{ field.name }};
    }

    public void set{{ field.suffix }}({{ field.java_type }} {{ field.name }}) {
        this.{{ field.name }} = {{ field.name }};
    }
{% endfor %}
}
"""


@dataclass(frozen=True)
class VoField:
    name: str
    java_type: str


@dataclass(frozen=True)
class ExtraVo:
    kind: str
    class_name: str
    package_path: str
    fields: tuple[VoField, ...]


def _identifier(value):
    return bool(IDENTIFIER.fullmatch(value)) and value not in KEYWORDS


def _java_type(value):
    match = re.fullmatch(r'([a-zA-Z_$][a-zA-Z0-9_$.]*)(\[\]){0,3}', value)
    if not match:
        raise ValueError(f'지원하지 않는 Java 타입: {value}')
    base = match[1]
    if base in ALIASES:
        base = ALIASES[base]
    elif base in JAVA_LANG:
        base = 'java.lang.' + base
    elif base not in PRIMITIVES and ('.' not in base or not all(map(_identifier, base.split('.')))):
        raise ValueError(f'지원하지 않는 Java 타입: {value}')
    return base + value[len(match[1]):]


def render_extra_vo(vo: ExtraVo, template_dir: str | Path | None = None) -> GeneratedFile:
    if vo.kind not in ('common', 'service'):
        raise ValueError('VO 종류는 common 또는 service여야 합니다.')
    if not _identifier(vo.class_name) or not all(map(_identifier, vo.package_path.split('.'))):
        raise ValueError('VO 클래스명 또는 패키지명을 확인하세요.')
    if not 1 <= len(vo.fields) <= 200:
        raise ValueError('추가 VO에 필드를 1~200개 지정하세요.')
    names, suffixes, fields = set(), set(), []
    for field in vo.fields:
        suffix = field.name[:1].upper() + field.name[1:]
        if not _identifier(field.name) or field.name in names or suffix in suffixes or suffix == 'Class':
            raise ValueError(f'올바르지 않거나 중복된 VO 필드명: {field.name}')
        names.add(field.name)
        suffixes.add(suffix)
        fields.append({'name': field.name, 'java_type': _java_type(field.java_type), 'suffix': suffix})
    custom = template_dir is not None and (Path(template_dir) / TEMPLATE_NAME).is_file()
    loader = FileSystemLoader(str(template_dir)) if custom else DictLoader({TEMPLATE_NAME: DEFAULT_TEMPLATE})
    env = ImmutableSandboxedEnvironment(loader=loader, undefined=StrictUndefined, autoescape=False,
                               trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    try:
        content = env.get_template(TEMPLATE_NAME).render(
            kind=vo.kind, class_name=vo.class_name, package_path=vo.package_path, fields=fields,
        )
    except (TemplateError, OSError, UnicodeError) as exc:
        raise ValueError(f'{TEMPLATE_NAME}을 읽거나 렌더링하지 못했어요.') from exc
    return GeneratedFile(f'docs/output/{vo.package_path.replace(".", "/")}/{vo.class_name}.java', content)
