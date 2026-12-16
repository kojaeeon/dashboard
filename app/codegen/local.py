"""Render the user's local Jinja templates without bundling company code."""
from contextlib import closing
from pathlib import Path
import os
import re
from xml.etree import ElementTree

from jinja2 import FileSystemLoader, StrictUndefined, TemplateError
from jinja2.sandbox import ImmutableSandboxedEnvironment

from app.codegen.service import GeneratedFile, GenerationRequest
from app.common.db2_query import FACTORY_ENV, _connect

LOCAL_TARGETS = ('VO', 'Mapper', 'Controller')
DEFAULT_TEMPLATE_DIR = Path('app/docs/template/code')
FILES = {'VO': 'vo.java.j2', 'Mapper': 'templateDao.xml.j2', 'Controller': 'ctl.java.j2'}
OPTIONAL_FILES = {'Service': 'service.java.j2'}
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
JAVA_KEYWORDS = frozenset("""
abstract assert boolean break byte case catch char class const continue default do double else enum
extends final finally float for goto if implements import instanceof int interface long native new
package private protected public return short static strictfp super switch synchronized this throw
throws transient try void volatile while true false null _
""".split())
TYPES = {
    **dict.fromkeys(('CHAR', 'CHARACTER', 'VARCHAR', 'LONG VARCHAR', 'CLOB', 'GRAPHIC', 'VARGRAPHIC', 'DBCLOB', 'DATE', 'TIME'), 'String'),
    **dict.fromkeys(('SMALLINT', 'INTEGER', 'INT'), 'Integer'),
    **dict.fromkeys(('DECIMAL', 'NUMERIC', 'DECFLOAT'), 'BigDecimal'),
    'BIGINT': 'Long', 'TIMESTAMP': 'java.util.Date', 'REAL': 'Float', 'DOUBLE': 'Double',
    'FLOAT': 'Double', 'BOOLEAN': 'Boolean', 'BLOB': 'byte[]', 'BINARY': 'byte[]', 'VARBINARY': 'byte[]',
}
METADATA_SQL = """
SELECT C.TABSCHEMA, C.TABNAME, C.COLNO, C.COLNAME, C.REMARKS, C.TYPENAME,
       C."LENGTH", C."SCALE", C.NULLS, C."DEFAULT",
       CASE WHEN EXISTS (
           SELECT 1 FROM SYSCAT.KEYCOLUSE K
           JOIN SYSCAT.TABCONST T ON T.TABSCHEMA = K.TABSCHEMA
             AND T.TABNAME = K.TABNAME AND T.CONSTNAME = K.CONSTNAME
           WHERE T.TYPE = 'P' AND K.TABSCHEMA = C.TABSCHEMA
             AND K.TABNAME = C.TABNAME AND K.COLNAME = C.COLNAME
       ) THEN 'Y' ELSE 'N' END AS PK_YN
FROM SYSCAT.COLUMNS C
WHERE C.TABSCHEMA = COALESCE(CAST(? AS VARCHAR(128)), CURRENT SCHEMA) AND C.TABNAME = ?
ORDER BY C.COLNO
"""
META_KEYS = ('TABSCHEMA', 'TABNAME', 'COLNO', 'COLNAME', 'REMARKS', 'TYPENAME',
             'LENGTH', 'SCALE', 'NULLS', 'DEFAULT', 'PK_YN')


def _read_columns(request, factory):
    schema, sep, name = request.table_name.upper().partition('.')
    lookup = (schema, name) if sep else (None, schema)
    try:
        with closing(factory()) as conn, closing(conn.cursor()) as cur:
            cur.execute(METADATA_SQL, lookup)
            return [dict(zip(META_KEYS, row, strict=True)) for row in cur.fetchall()]
    except Exception as exc:
        raise ValueError('DB2 컬럼 메타 조회에 실패했습니다. 개발 DB 연결과 카탈로그 조회 권한을 확인하세요.') from exc


def _columns(rows):
    if not rows:
        raise ValueError('DB2에서 테이블 컬럼을 찾지 못했습니다. 스키마와 테이블명을 확인하세요.')
    found = set()
    result = []
    for row in rows:
        name = str(row['COLNAME']).strip()
        if not IDENTIFIER.fullmatch(name):
            raise ValueError('따옴표가 필요한 DB2 컬럼명은 코드젠에서 지원하지 않습니다.')
        parts = name.lower().split('_')
        camel = parts[0] + ''.join(x.capitalize() for x in parts[1:])
        if not IDENTIFIER.fullmatch(camel) or camel in JAVA_KEYWORDS or camel in found:
            raise ValueError(f'유효하고 고유한 Java 필드명으로 변환할 수 없습니다: {name}')
        found.add(camel)
        kind = str(row['TYPENAME']).strip().upper()
        java_type = TYPES.get(kind)
        if java_type is None:
            raise ValueError(f'Java 타입 매핑이 없는 DB2 타입입니다: {kind}')
        remarks = ' '.join(str(row['REMARKS'] or '').splitlines()).replace('*/', '* /').replace('/*', '/ *')
        result.append(dict(row, COLNAME=name, REMARKS=remarks, CAMEL_NAME=camel, JAVA_TYPE=java_type))
    return result


def _mapper_sql(table, columns, dialect="db2"):
    keys = [col for col in columns if col['PK_YN'] == 'Y']
    keys.sort(key=lambda col: col.get('PK_ORDER', 0))
    if not keys:
        raise ValueError('기본키(PK)가 없는 테이블은 Mapper XML을 생성하지 않습니다.')
    changes = [col for col in columns if col['PK_YN'] != 'Y' and not col.get('GENERATED')]
    insertable = [col for col in columns if not col.get('GENERATED')]
    if not changes:
        raise ValueError('기본키 이외에 변경할 컬럼이 없어 Mapper XML을 생성하지 않습니다.')

    def bind(col):
        return '#{' + col['CAMEL_NAME'] + '}'

    def assign(col):
        return f"{col['COLNAME']} = {bind(col)}"

    names = ',\n    '.join(col['COLNAME'] for col in columns)
    insert_names = ',\n    '.join(col['COLNAME'] for col in insertable)
    values = ',\n    '.join(bind(col) for col in insertable)
    suffix = '\nWITH UR' if dialect == 'db2' else ''
    where = ' AND '.join(assign(col) for col in keys)
    update = ',\n    '.join(assign(col) for col in changes)
    return {
        'select_sql': f'SELECT {names}\nFROM {table}\nWHERE {where}{suffix}',
        'insert_sql': f'INSERT INTO {table} ({insert_names})\nVALUES ({values})',
        'update_sql': f'UPDATE {table}\nSET {update}\nWHERE {where}',
        'delete_sql': f'DELETE FROM {table}\nWHERE {where}',
    }


def _snapshot_rows(snapshot):
    if snapshot.dialect not in ('db2', 'sqlite'):
        raise ValueError('지원하지 않는 메타 원본 DB입니다.')
    def type_name(col):
        kind = col.type.upper().partition('(')[0].strip()
        if snapshot.dialect == 'db2' or kind in TYPES:
            return kind
        if 'INT' in kind:
            return 'BIGINT'
        if any(t in kind for t in ('CHAR', 'CLOB', 'TEXT')):
            return 'VARCHAR'
        if 'BLOB' in kind or not kind:
            return 'BLOB'
        if any(t in kind for t in ('REAL', 'FLOA', 'DOUB')):
            return 'DOUBLE'
        return 'NUMERIC'

    return [dict(zip(META_KEYS, (
        snapshot.table.schema, snapshot.table.name, i, col.name, col.remarks,
        type_name(col), col.length, col.scale, 'Y' if col.nullable else 'N',
        col.default, 'Y' if col.pk_order else 'N',
    ), strict=True), PK_ORDER=col.pk_order, GENERATED=col.generated)
        for i, col in enumerate(snapshot.columns)]


def snapshot_java_fields(snapshot):
    return tuple((item['CAMEL_NAME'], item['JAVA_TYPE']) for item in _columns(_snapshot_rows(snapshot)))


class LocalGenerator:
    def __init__(self, template_dir, connect):
        self.template_dir = Path(template_dir)
        self.connect = connect

    @property
    def available_targets(self):
        return (*LOCAL_TARGETS, 'Service') if (self.template_dir / OPTIONAL_FILES['Service']).is_file() else LOCAL_TARGETS

    def generate(self, request: GenerationRequest):
        return self._generate(request)

    def generate_from_snapshot(self, request: GenerationRequest, snapshot):
        return self._generate(request, snapshot)

    def _generate(self, request: GenerationRequest, snapshot=None):
        request.validate()
        if any(t not in self.available_targets for t in request.targets):
            raise ValueError('선택한 생성 대상의 실사용 템플릿이 없습니다.')
        if 'Controller' in request.targets and not request.program_name:
            raise ValueError('Controller 생성에는 화면 파일명(workItem.pgmNm)이 필요합니다.')
        env = ImmutableSandboxedEnvironment(loader=FileSystemLoader(self.template_dir),
                                            undefined=StrictUndefined, keep_trailing_newline=True,
                                            autoescape=False)
        templates = {}
        template_names = FILES | OPTIONAL_FILES
        for target in request.targets:
            try:
                templates[target] = env.get_template(template_names[target])
            except (TemplateError, OSError, UnicodeError) as exc:
                raise ValueError(f'{template_names[target]}을 읽을 수 없습니다. 로컬 템플릿을 확인하세요.') from exc
        if snapshot is not None:
            if request.table_name != f'{snapshot.table.schema}.{snapshot.table.name}':
                raise ValueError('선택한 테이블과 메타가 일치하지 않습니다.')
            columns = _columns(_snapshot_rows(snapshot))
        else:
            columns = _columns(_read_columns(request, self.connect))
        schema, table = (str(columns[0][k]).strip() for k in ('TABSCHEMA', 'TABNAME'))
        if not all(IDENTIFIER.fullmatch(name) for name in (schema, table)):
            raise ValueError('따옴표가 필요한 DB2 스키마 또는 테이블명은 지원하지 않습니다.')
        qualified_table = f'{schema}.{table}'
        info = dict(table_name=qualified_table, service_name=request.service_name,
                    service_korean_name=request.service_korean_name.replace('*/', '* /'),
                    package_path=request.package_path, pgmNm=request.program_name)
        outputs = {
            'Service': (f'{request.service_name}Service.java', 'java'),
            'VO': (f'{request.service_name}Vo.java', 'java'),
            'Mapper': (f'{request.service_name}Dao.xml', 'xml'),
            'Controller': (f'{request.program_name}Ctl.java', 'java'),
        }
        result = []
        for target, template in templates.items():
            args = dict(info=info, columns=columns)
            if target == 'Mapper':
                args['maps'] = _mapper_sql(qualified_table, columns, snapshot.dialect if snapshot else "db2")
            try:
                content = template.render(**args)
            except TemplateError as exc:
                raise ValueError(f'{template_names[target]} 렌더링 실패: {exc}') from exc
            name, language = outputs[target]
            if target == 'Mapper':
                try:
                    root = ElementTree.fromstring(content)
                except ElementTree.ParseError as exc:
                    raise ValueError(f'{name}: 생성된 Mapper XML 문법을 확인하세요 ({exc}).') from exc
                if root.tag != 'mapper':
                    raise ValueError(f'{name}: Mapper XML의 최상위 요소는 mapper여야 합니다.')
            result.append(GeneratedFile(f'docs/output/{name}', content, language))
        return result


def configured_generator():
    custom_dir = os.getenv('DASHBOARD_CODEGEN_TEMPLATE_DIR', '').strip()
    directory = Path(custom_dir) if custom_dir else DEFAULT_TEMPLATE_DIR
    if not custom_dir and not directory.is_dir():
        return None
    return LocalGenerator(directory, lambda: _connect(
        os.getenv('DASHBOARD_CODEGEN_DB2_CONNECT', '').strip() or os.getenv(FACTORY_ENV, '').strip()
    ))
