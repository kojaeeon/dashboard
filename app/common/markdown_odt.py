"""Convert Markdown into editable ODT paragraphs, tables, and numbered headings."""
from io import BytesIO
import re

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode
from odf import teletype
from odf.namespaces import TEXTNS
from odf.opendocument import OpenDocumentText
from odf.style import (
    ListLevelLabelAlignment, ListLevelProperties, ParagraphProperties, Style, TextProperties,
)
from odf.table import Table, TableCell, TableRow
from odf.text import (
    A, H, LineBreak, List, ListItem, ListLevelStyleBullet, ListLevelStyleNumber,
    ListStyle, OutlineLevelStyle, OutlineStyle, P, Span,
)

from app.common.markdown_file import split_frontmatter


def _label_spacing(style, *, margin='0cm', indent='0cm'):
    properties = ListLevelProperties(listlevelpositionandspacemode='label-alignment')
    properties.addElement(ListLevelLabelAlignment(labelfollowedby='space', marginleft=margin, textindent=indent))
    style.addElement(properties)


def _add_styles(document):
    def add_style(name, family, *, paragraph=None, properties=None, **attributes):
        style = Style(name=name, family=family, **attributes)
        if paragraph:
            style.addElement(ParagraphProperties(**paragraph))
        if properties:
            style.addElement(TextProperties(**properties))
        document.styles.addElement(style)

    outline = OutlineStyle(name='Outline')
    for level, size in enumerate((20, 16, 13, 12, 11, 11), start=1):
        add_style(f'Heading_20_{level}', 'paragraph', displayname=f'Heading {level}',
                  defaultoutlinelevel=level, paragraph={'keepwithnext': 'always', 'margintop': '0.25cm'},
                  properties={'fontweight': 'bold', 'fontsize': f'{size}pt',
                              'fontsizeasian': f'{size}pt', 'fontweightasian': 'bold'})
        if level <= 3:
            numbering = OutlineLevelStyle(level=level, numformat='1', displaylevels=level)
            _label_spacing(numbering)
            outline.addElement(numbering)
        else:
            outline.addElement(OutlineLevelStyle(level=level, numformat=''))
    document.styles.addElement(outline)

    add_style('MarkdownBold', 'text', properties={'fontweight': 'bold', 'fontweightasian': 'bold'})
    add_style('MarkdownItalic', 'text', properties={'fontstyle': 'italic', 'fontstyleasian': 'italic'})
    add_style('MarkdownStrike', 'text', properties={'textlinethroughstyle': 'solid'})
    add_style('MarkdownCode', 'text', properties={'fontfamily': 'monospace'})
    add_style('MarkdownCodeBlock', 'paragraph', paragraph={'marginleft': '0.4cm'},
              properties={'fontfamily': 'monospace'})
    add_style('MarkdownRule', 'paragraph', paragraph={'borderbottom': '0.03cm solid #999999'})
    add_style('MarkdownQuote', 'paragraph', paragraph={'marginleft': '0.5cm'})
    for name, level_style, attributes in (
        ('MarkdownBullets', ListLevelStyleBullet, {'bulletchar': '•'}),
        ('MarkdownNumbers', ListLevelStyleNumber, {'numformat': '1', 'numsuffix': '.'}),
    ):
        style = ListStyle(name=name)
        for level in range(1, 11):
            numbering = level_style(level=level, **attributes)
            _label_spacing(numbering, margin=f'{0.5 * level:g}cm', indent='-0.25cm')
            style.addElement(numbering)
        document.styles.addElement(style)


def _inline(parent, nodes, *, in_link=False):
    styles = {'strong': 'MarkdownBold', 'em': 'MarkdownItalic', 's': 'MarkdownStrike',
              'code_inline': 'MarkdownCode'}
    for node in nodes:
        if node.type in styles:
            span = Span(stylename=styles[node.type])
            parent.addElement(span)
            if node.type == 'code_inline':
                teletype.addTextToElement(span, node.content)
            else:
                _inline(span, node.children, in_link=in_link)
        elif node.type in {'link', 'image'}:
            target = node.attrGet('href' if node.type == 'link' else 'src')
            if in_link:
                _inline(parent, node.children, in_link=True)
                continue
            link = A(href=target)
            if node.children:
                _inline(link, node.children, in_link=True)
            else:
                teletype.addTextToElement(link, target)
            parent.addElement(link)
        elif node.type == 'hardbreak':
            parent.addElement(LineBreak())
        elif node.type == 'softbreak':
            teletype.addTextToElement(parent, ' ')
        elif node.type == 'text':
            teletype.addTextToElement(parent, node.content)
        else:
            _inline(parent, node.children, in_link=in_link)


def _table(parent, node):
    # ODF list items accept paragraphs and sublists, so keep table rows as tabbed text there.
    if parent.qname == (TEXTNS, 'list-item'):
        for section in node.children:
            for row in section.children:
                paragraph = P()
                for index, cell in enumerate(row.children):
                    if index:
                        teletype.addTextToElement(paragraph, '\t')
                    _inline(paragraph, cell.children)
                parent.addElement(paragraph)
        return

    table = Table()
    for section in node.children:
        for row in section.children:
            line = TableRow()
            for item in row.children:
                cell = TableCell(valuetype='string')
                paragraph = P()
                if section.type == 'thead':
                    span = Span(stylename='MarkdownBold')
                    paragraph.addElement(span)
                    _inline(span, item.children)
                else:
                    _inline(paragraph, item.children)
                cell.addElement(paragraph)
                line.addElement(cell)
            table.addElement(line)
    parent.addElement(table)


def _blocks(parent, nodes, *, quoted=False):
    for node in nodes:
        if node.type == 'heading':
            level = int(node.tag[1:])
            heading = H(outlinelevel=level, stylename=f'Heading_20_{level}')
            _inline(heading, node.children)
            parent.addElement(heading)
        elif node.type == 'paragraph':
            paragraph = P(stylename='MarkdownQuote') if quoted else P()
            _inline(paragraph, node.children)
            parent.addElement(paragraph)
        elif node.type in {'fence', 'code_block'}:
            for line in node.content.removesuffix('\n').split('\n'):
                paragraph = P(stylename='MarkdownCodeBlock')
                teletype.addTextToElement(paragraph, line)
                parent.addElement(paragraph)
        elif node.type in {'bullet_list', 'ordered_list'}:
            ordered = node.type == 'ordered_list'
            listing = List(stylename='MarkdownNumbers' if ordered else 'MarkdownBullets')
            start = node.attrGet('start') if ordered else None
            for index, entry in enumerate(node.children):
                item = ListItem(startvalue=start) if index == 0 and start is not None else ListItem()
                _blocks(item, entry.children, quoted=quoted)
                listing.addElement(item)
            parent.addElement(listing)
        elif node.type == 'blockquote':
            _blocks(parent, node.children, quoted=True)
        elif node.type == 'table':
            _table(parent, node)
        elif node.type == 'hr':
            parent.addElement(P(stylename='MarkdownRule'))


def markdown_to_odt(markdown: str) -> bytes:
    _, body = split_frontmatter(markdown)
    body = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', body)
    if not body.strip():
        raise ValueError('출력할 Markdown 본문이 없습니다.')
    parser = MarkdownIt('commonmark', {'html': False}).enable(['table', 'strikethrough'])
    root = SyntaxTreeNode(parser.parse(body))
    document = OpenDocumentText()
    _add_styles(document)
    _blocks(document.text, root.children)
    output = BytesIO()
    document.write(output)
    return output.getvalue()
