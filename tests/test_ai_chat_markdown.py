from html.parser import HTMLParser

import pytest

from app.ai_chat.markdown import render_answer


class Snippets(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.copy_buttons = 0
        self.tags = set()
        self.codes = []
        self.in_code = False
        self.feed(value)

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        props = dict(attrs)
        if tag == 'button' and 'data-ai-copy' in props:
            self.copy_buttons += 1
        if tag == 'code' and 'data-ai-code' in props:
            self.in_code = True
            self.codes.append('')

    def handle_endtag(self, tag):
        if tag == 'code':
            self.in_code = False

    def handle_data(self, data):
        if self.in_code:
            self.codes[-1] += data


@pytest.mark.parametrize(('lang', 'label', 'code'), [
    ('ps1', 'PowerShell', '$p = Get-Process\n\tWrite-Host $p\n'),
    ('shell', 'Shell', 'for i in "a" "b"; do\n  echo "$i"\ndone\n'),
    ('python', 'Python', 'def run():\n    return "<ok> & α"\n'),
    ('java', 'Java', 'public class Demo {\n    int id = 5;\n}\n'),
    ('db2', 'SQL', 'SELECT *\nFROM T\nWHERE id < 5;\n'),
])
def test_highlight_and_copy_preserve_code(lang, label, code):
    output = render_answer(f'~~~{lang}\n{code}~~~\n')
    snippets = Snippets(output)
    assert f'<span>{label}</span>' in output and 'class="syntax-' in output
    assert snippets.copy_buttons == 1
    assert snippets.codes == [code]


def test_untagged_unknown_and_nested_code_are_safe_and_copyable():
    markdown = ('**설명**과 \x60inline\x60\n\n> ~~~unknown-xyz\n> <script>x()</script>\n> ~~~\n\n'
                '~~~\n  no language\n~~~\n\n'
                '<img src=https://outside.test/pixel> ![pix](https://outside.test/pixel) '
                '[go](https://outside.test/) <https://outside.test/>')
    rendered = render_answer(markdown)
    snippets = Snippets(rendered)
    assert {'strong', 'blockquote'} <= snippets.tags
    assert not {'script', 'img', 'a'} & snippets.tags
    assert snippets.copy_buttons == 2
    assert snippets.codes == ['<script>x()</script>\n', '  no language\n']


def test_mermaid_has_explicit_text_and_render_modes_without_active_markup():
    source = 'flowchart LR\n    A["<img src=https://outside.test/pixel>"] --> B\n'
    output = render_answer(f'~~~Mermaid\n{source}~~~\n\n~~~sql\nSELECT 1\n~~~\n')
    snippets = Snippets(output)
    assert snippets.codes == [source, 'SELECT 1\n']
    assert snippets.copy_buttons == 2
    assert output.count('data-ai-diagram-mode="text" aria-pressed="true"') == 1
    assert output.count('data-ai-diagram-mode="render" aria-pressed="false"') == 1
    assert 'data-ai-diagram-preview="" hidden' in output
    assert not {'img', 'iframe', 'svg'} & snippets.tags


def test_mermaid_quoted_as_code_does_not_get_preview_controls():
    output = render_answer('~~~~markdown\n~~~mermaid\nflowchart LR\n~~~\n~~~~\n')
    assert 'data-ai-diagram-mode' not in output
    assert Snippets(output).copy_buttons == 1
