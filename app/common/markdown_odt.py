"""Convert Markdown into editable ODT paragraphs, tables, and numbered headings."""
from base64 import b64decode
from html.parser import HTMLParser
from io import BytesIO
import re
from struct import unpack_from

from markdown_it import MarkdownIt
from markdown_it.common.html_re import HTML_TAG_RE
from markdown_it.tree import SyntaxTreeNode
from odf import teletype
from odf.draw import Frame, Image
from odf.namespaces import TEXTNS
from odf.opendocument import OpenDocumentText
from odf.style import (
    ListLevelLabelAlignment, ListLevelProperties, ParagraphProperties, Style, TextProperties,
)
from odf.svg import Desc
from odf.table import Table, TableCell, TableRow
from odf.text import (
    A, H, LineBreak, List, ListItem, ListLevelStyleBullet, ListLevelStyleNumber,
    ListStyle, OutlineLevelStyle, OutlineStyle, P, Span,
)

from app.common.markdown_file import split_frontmatter
from app.common.markdown_odt_images import OdtImages, web_image_url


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
    add_style('MarkdownCodeBlock', 'paragraph',
              paragraph={'backgroundcolor': '#f3f5f8', 'border': '0.02cm solid #d6dce4', 'padding': '0.28cm',
                         'margintop': '0.16cm', 'marginbottom': '0.22cm', 'lineheight': '130%'},
              properties={'fontfamily': 'DejaVu Sans Mono', 'fontsize': '9pt', 'color': '#26364b'})
    add_style('MarkdownCodeLabel', 'text',
              properties={'fontfamily': 'Liberation Sans', 'fontweight': 'bold',
                          'fontsize': '8pt', 'color': '#40587a'})
    add_style('MarkdownDiagram', 'paragraph',
              paragraph={'textalign': 'center', 'margintop': '0.18cm', 'marginbottom': '0.22cm'})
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


def _inline(document, parent, nodes, images, *, in_link=False):
    styles = {'strong': 'MarkdownBold', 'em': 'MarkdownItalic', 's': 'MarkdownStrike',
              'code_inline': 'MarkdownCode'}
    for node in nodes:
        if node.type in styles:
            span = Span(stylename=styles[node.type])
            parent.addElement(span)
            if node.type == 'code_inline':
                teletype.addTextToElement(span, node.content)
            else:
                _inline(document, span, node.children, images, in_link=in_link)
        elif node.type == 'image':
            src = node.attrGet('src') or ''
            alt = ''.join(child.content for child in node.walk() if child.type in {'text', 'code_inline'})
            alt = alt or node.content or '이미지'
            picture = images.get(document, src)
            if picture is None:
                teletype.addTextToElement(parent, f'[이미지 불러오기 실패: {alt}]')
            else:
                url, width, height = picture
                scale = min(16 / width, 20 / height, 2.54 / 96)
                frame = Frame(anchortype='as-char', width=f'{width * scale:.3f}cm',
                              height=f'{height * scale:.3f}cm')
                frame.addElement(Image(href=url, type='simple', show='embed', actuate='onLoad'))
                frame.addElement(Desc(text=alt))
                parent.addElement(frame)
        elif node.type == 'link':
            target = node.attrGet('href')
            if in_link:
                _inline(document, parent, node.children, images, in_link=True)
                continue
            link = A(href=target)
            if node.children:
                _inline(document, link, node.children, images, in_link=True)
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
            _inline(document, parent, node.children, images, in_link=in_link)


def _table(document, parent, node, images):
    # ODF list items accept paragraphs and sublists, so keep table rows as tabbed text there.
    if parent.qname == (TEXTNS, 'list-item'):
        for section in node.children:
            for row in section.children:
                paragraph = P()
                for index, cell in enumerate(row.children):
                    if index:
                        teletype.addTextToElement(paragraph, '\t')
                    _inline(document, paragraph, cell.children, images)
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
                    _inline(document, span, item.children, images)
                else:
                    _inline(document, paragraph, item.children, images)
                cell.addElement(paragraph)
                line.addElement(cell)
            table.addElement(line)
    parent.addElement(table)


def _language(node):
    return next(iter(node.info.split()), '').lower() if node.type == 'fence' else ''


def _code_block(node):
    paragraph = P(stylename='MarkdownCodeBlock')
    language = _language(node)
    if language:
        label = Span(stylename='MarkdownCodeLabel')
        teletype.addTextToElement(label, language.upper())
        paragraph.addElement(label)
        paragraph.addElement(LineBreak())
    for index, line in enumerate(node.content.removesuffix('\n').split('\n')):
        if index:
            paragraph.addElement(LineBreak())
        teletype.addTextToElement(paragraph, line)
    return paragraph


def _diagram(document, encoded):
    if isinstance(encoded, str):
        try:
            data = b64decode(encoded, validate=True)
        except ValueError:
            data = b''
        if len(data) >= 24 and data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'):
            width, height = unpack_from('>II', data, 16)
            if width and height:
                scale = min(16 / width, 20 / height, 1 / 65)
                frame = Frame(anchortype='as-char', width=f'{width * scale:.3f}cm', height=f'{height * scale:.3f}cm')
                url = document.addPictureFromString(data, 'image/png')
                frame.addElement(Image(href=url, type='simple', show='embed', actuate='onLoad'))
                paragraph = P(stylename='MarkdownDiagram')
                paragraph.addElement(frame)
                return paragraph
    return P(text='흐름도를 렌더링할 수 없습니다. MD 미리보기에서 Mermaid 문법을 확인해 주세요.')


def _blocks(document, parent, nodes, diagrams, images, *, quoted=False):
    for node in nodes:
        if node.type == 'heading':
            level = int(node.tag[1:])
            heading = H(outlinelevel=level, stylename=f'Heading_20_{level}')
            _inline(document, heading, node.children, images)
            parent.addElement(heading)
        elif node.type == 'paragraph':
            paragraph = P(stylename='MarkdownQuote') if quoted else P()
            _inline(document, paragraph, node.children, images)
            parent.addElement(paragraph)
        elif node.type in {'fence', 'code_block'}:
            if _language(node) == 'mermaid':
                parent.addElement(_diagram(document, next(diagrams, None)))
            else:
                parent.addElement(_code_block(node))
        elif node.type in {'bullet_list', 'ordered_list'}:
            ordered = node.type == 'ordered_list'
            listing = List(stylename='MarkdownNumbers' if ordered else 'MarkdownBullets')
            start = node.attrGet('start') if ordered else None
            for index, entry in enumerate(node.children):
                item = ListItem(startvalue=start) if index == 0 and start is not None else ListItem()
                _blocks(document, item, entry.children, diagrams, images, quoted=quoted)
                listing.addElement(item)
            parent.addElement(listing)
        elif node.type == 'blockquote':
            _blocks(document, parent, node.children, diagrams, images, quoted=True)
        elif node.type == 'table':
            _table(document, parent, node, images)
        elif node.type == 'hr':
            parent.addElement(P(stylename='MarkdownRule'))


class _ImgTag(HTMLParser):
    attributes = None

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.attributes = dict(attrs)


def _html_image(state, silent):
    # Recognize only <img> and keep all other raw HTML disabled in the converter.
    if not re.match(r'<img(?=[\s/>])', state.src[state.pos:state.pos + 5], re.I):
        return False
    match = HTML_TAG_RE.match(state.src[state.pos:state.posMax])
    if not match:
        return False
    if not silent:
        parser = _ImgTag()
        parser.feed(match[0])
        attrs = parser.attributes or {}
        token = state.push('image', 'img', 0)
        token.attrSet('src', state.md.normalizeLink(attrs.get('src') or ''))
        token.content = attrs.get('alt') or ''
    state.pos += len(match[0])
    return True


def _parse(markdown):
    _, body = split_frontmatter(markdown)
    body = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', body)
    if not body.strip():
        raise ValueError('출력할 Markdown 본문이 없습니다.')
    parser = MarkdownIt('commonmark', {'html': False}).enable(['table', 'strikethrough'])

    parser.inline.ruler.before('html_inline', 'odt_html_image', _html_image)
    return SyntaxTreeNode(parser.parse(body))


def odt_mermaid_sources(markdown: str) -> list[str]:
    return [node.content for node in _parse(markdown).walk() if _language(node) == 'mermaid']


def odt_web_image_sources(markdown: str) -> list[str]:
    sources = (node.attrGet('src') or '' for node in _parse(markdown).walk() if node.type == 'image')
    return list(dict.fromkeys(src for src in sources if web_image_url(src)))


def export_markdown_odt(markdown: str, mermaid_images=(), base_directory=None, web_images=None, *,
                        image_directory=None) -> tuple[bytes, int]:
    root = _parse(markdown)
    document = OpenDocumentText()
    images = OdtImages(base_directory, web_images, image_directory=image_directory)
    _add_styles(document)
    _blocks(document, document.text, root.children, iter(mermaid_images), images)
    output = BytesIO()
    document.write(output)
    return output.getvalue(), images.missing


def markdown_to_odt(markdown: str, mermaid_images: tuple[str | None, ...] = (), **image_options) -> bytes:
    return export_markdown_odt(markdown, mermaid_images, **image_options)[0]
