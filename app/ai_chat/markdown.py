"""Render AI answer text locally. Model output is never executable markup."""
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt
from pygments import format, lex
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

LANGUAGES = {
    'powershell': ('powershell', 'PowerShell'), 'pwsh': ('powershell', 'PowerShell'),
    'ps': ('powershell', 'PowerShell'), 'ps1': ('powershell', 'PowerShell'),
    'bash': ('bash', 'Bash'), 'sh': ('bash', 'Shell'), 'shell': ('bash', 'Shell'),
    'zsh': ('bash', 'Zsh'), 'ksh': ('bash', 'Shell'),
    'console': ('console', 'Shell'), 'shell-session': ('console', 'Shell'),
    'bat': ('batch', 'Batch'), 'cmd': ('batch', 'Batch'), 'batch': ('batch', 'Batch'),
    'python': ('python', 'Python'), 'py': ('python', 'Python'),
    'java': ('java', 'Java'),
    'sql': ('sql', 'SQL'), 'db2': ('sql', 'SQL'), 'db2sql': ('sql', 'SQL'),
    'plsql': ('sql', 'SQL'), 'mysql': ('mysql', 'SQL'), 'postgresql': ('postgresql', 'SQL'),
    'javascript': ('javascript', 'JavaScript'), 'js': ('javascript', 'JavaScript'),
    'typescript': ('typescript', 'TypeScript'), 'ts': ('typescript', 'TypeScript'),
    'xml': ('xml', 'XML'), 'json': ('json', 'JSON'), 'yaml': ('yaml', 'YAML'),
    'yml': ('yaml', 'YAML'), 'rust': ('rust', 'Rust'), 'toml': ('toml', 'TOML'),
}
DIAGRAM_PREVIEW = (Path(__file__).resolve().parents[1] / 'common' / 'ai_mermaid_preview.js').read_text(encoding='utf-8')

FORMATTER = HtmlFormatter(nowrap=True, style='monokai', classprefix='syntax-')


def _code(tokens, idx, _options, _env):
    token = tokens[idx]
    info = token.info.lower().split()
    name = info[0] if info else ''
    contents, label = escape(token.content), '코드'
    if name in LANGUAGES and len(token.content) <= 64_000:
        lang, label = LANGUAGES[name]
        try:
            lexer = get_lexer_by_name(lang, stripnl=False, ensurenl=False, tabsize=0)
            parts = list(lex(token.content, lexer))
            # Some transcript lexers normalize prompts or whitespace. In
            # that case favor exact copy over adding colors.
            if ''.join(text for _, text in parts) == token.content:
                contents = format(parts, FORMATTER)
        except ClassNotFound:
            pass
    controls, preview = '', ''
    if token.type == 'fence' and name == 'mermaid':
        label = 'Mermaid'
        controls = (
            '<button class="ai-snippet-copy" type="button" data-ai-diagram-mode="text" '
            'aria-pressed="true">텍스트</button>'
            '<button class="ai-snippet-copy" type="button" data-ai-diagram-mode="render" '
            'aria-pressed="false">렌더</button>'
        )
        preview = '<div class="ai-mermaid-preview" data-ai-diagram-preview="" hidden></div>'
    return (
        '<figure class="ai-snippet">\n'
        '<figcaption class="ai-snippet-bar">'
        f'<span>{escape(label)}</span><div class="ai-snippet-actions">{controls}'
        '<button class="ai-snippet-copy" type="button" data-ai-copy="" aria-label="코드 복사">'
        '코드 복사</button></div></figcaption>'
        f'<pre><code data-ai-code="">{contents}</code></pre>{preview}\n</figure>\n'
    )


MARKDOWN = MarkdownIt('commonmark', {'html': False, 'linkify': False})
MARKDOWN.enable(['table', 'strikethrough'])
# No remote downloads or navigations originate from model output.
MARKDOWN.disable(['image', 'link', 'autolink'])
MARKDOWN.renderer.rules['fence'] = _code
MARKDOWN.renderer.rules['code_block'] = _code


def render_answer(markdown: str) -> str:
    return MARKDOWN.render(markdown)


ANSWER_CSS = """
.ai-md-answer { min-width: 0; line-height: 1.65; overflow-wrap: anywhere; }
.ai-md-answer p, .ai-md-answer blockquote { margin: .4rem 0 .8rem; }
.ai-md-answer h1, .ai-md-answer h2, .ai-md-answer h3, .ai-md-answer h4 {
  font-size: 1.05rem; font-weight: 700; margin: .8rem 0 .4rem;
}
.ai-md-answer ul, .ai-md-answer ol { padding-inline-start: 1.6rem; margin: .4rem 0 .8rem; }
.ai-md-answer ul { list-style: disc; }
.ai-md-answer ol { list-style: decimal; }
.ai-md-answer :not(pre) > code { background: rgba(120,132,160,.17); border-radius: .25rem; padding: .1em .27em; }
.ai-md-answer td, .ai-md-answer th { border: 1px solid #8b95a766; padding: .25rem .55rem; }
.ai-md-answer .ai-snippet { margin: .7rem 0; max-width: 100%; min-width: 0; background: #1e2430;
  color: #f2f4f8; border-radius: .55rem; overflow: hidden; }
.ai-md-answer .ai-snippet-bar { display: flex; align-items: center; justify-content: space-between;
  padding: .3rem .7rem; font-size: .78rem; background: #303949; color: #e8edf5; }
.ai-md-answer .ai-snippet pre { margin: 0; overflow-x: auto; padding: .7rem .85rem;
  font-size: .86rem; line-height: 1.52; white-space: pre; tab-size: 4; overflow-wrap: normal; }
.ai-md-answer .ai-snippet code { font-family: ui-monospace, Consolas, monospace; }
.ai-md-answer .ai-snippet-copy { border-radius: .3rem; border: 1px solid #7c8ba3;
  background: #273244; color: #fff; cursor: pointer; padding: .15rem .5rem; }
.ai-md-answer .ai-snippet-actions { display: flex; flex-wrap: wrap; gap: .25rem; justify-content: flex-end; }
.ai-md-answer .ai-snippet-copy[aria-pressed="true"] { background: #dceaff; color: #112648; }
.ai-md-answer .ai-snippet [hidden] { display: none !important; }
.ai-md-answer .ai-mermaid-preview { padding: .45rem; }
.ai-md-answer .ai-mermaid-frame { width: 100%; height: min(48vh, 24rem); min-height: 14rem;
  display: block; background: #fff; border: 0; border-radius: .3rem; }
.ai-md-answer .ai-snippet-copy:focus-visible { outline: 2px solid #a5d5ff; outline-offset: 2px; }
""" + FORMATTER.get_style_defs('.ai-md-answer pre')

COPY_CODE = """async event => {
  const button = event.target.closest('button[data-ai-copy]');
  if (!button || !event.currentTarget.contains(button)) return;
  const code = button.closest('.ai-snippet')?.querySelector('code[data-ai-code]');
  if (!code) return;
  try {
    await navigator.clipboard.writeText(code.textContent || '');
    button.textContent = '복사됨';
  } catch {
    button.textContent = '복사 실패';
  }
  window.clearTimeout(button.aiCopyTimer);
  button.aiCopyTimer = window.setTimeout(() => { button.textContent = '코드 복사'; }, 1400);
}"""
