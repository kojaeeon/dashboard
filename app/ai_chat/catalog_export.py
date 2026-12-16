"""Display and export the same catalog fields without querying user data."""
import csv
import io
import re
from html import escape


FIELDS = (
    ('position', '#'), ('name', '컬럼명'), ('remarks', '설명'),
    ('type', '데이터 타입'), ('length', '길이 / 정밀도'), ('scale', '스케일'),
    ('units', '문자 단위'), ('required', 'NOT NULL'), ('key', 'PK 순번'),
    ('default', '기본값'), ('generated', '자동 생성'),
)


def rows(snapshot):
    return [
        {
            'position': i,
            'name': col.name,
            'remarks': col.remarks,
            'type': col.type,
            'length': col.length,
            'scale': col.scale,
            'units': f'{col.string_length} {col.string_unit}'.strip() if col.string_length is not None else '',
            'required': 'Y' if not col.nullable else 'N',
            'key': col.pk_order or None,
            'default': col.default,
            'generated': 'Y' if col.generated else 'N',
        }
        for i, col in enumerate(snapshot.columns, 1)
    ]


def _sheet(value):
    if value is None:
        return ''
    if isinstance(value, int):
        return value
    if value.startswith(('\t', '\r', '\n')) or value.lstrip().startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠')):
        return "'" + value
    return value


def _markdown(value):
    if value is None:
        return ''
    # Escape source metadata so remarks cannot create tables, links or active HTML.
    return (escape(' '.join(str(value).splitlines())).replace('\\', '&#92;')
            .replace('|', '&#124;').replace(chr(96), '&#96;').replace('[', '&#91;')
            .replace(']', '&#93;').replace('*', '&#42;').replace('_', '&#95;')
            .replace('~', '&#126;').replace('!', '&#33;'))


def as_text(snapshot, format):
    grid = rows(snapshot)
    labels = [label for _, label in FIELDS]
    if format == 'md':
        title = _markdown(f'{snapshot.table.schema}.{snapshot.table.name}')
        lines = [f'# {title}', '']
        if snapshot.remarks:
            lines.extend([_markdown(snapshot.remarks), ''])
        matrix = [labels, ['---'] * len(labels)]
        matrix.extend([_markdown(row[key]) for key, _ in FIELDS] for row in grid)
        return '\n'.join(lines + ['| ' + ' | '.join(line) + ' |' for line in matrix]) + '\n'
    if format == 'tsv':
        def cell(value):
            return re.sub(r'[\t\r\n]+', ' ', str(_sheet(value)))
        matrix = [labels] + [[cell(row[key]) for key, _ in FIELDS] for row in grid]
        return '\n'.join('\t'.join(line) for line in matrix)
    if format == 'csv':
        out = io.StringIO(newline='')
        writer = csv.writer(out)
        writer.writerow(labels)
        writer.writerows([_sheet(row[key]) for key, _ in FIELDS] for row in grid)
        return out.getvalue()
    raise ValueError('Unsupported catalog export format')


def filename(snapshot, extension):
    name = re.sub(r'[^\w.-]', '_', f'{snapshot.table.schema}.{snapshot.table.name}')[:100].rstrip('.')
    return f'catalog-{name or "table"}.{extension}'
