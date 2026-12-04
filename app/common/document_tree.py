"""Read-only selection tree for SQLite Markdown documents."""
from dataclasses import dataclass, field
from pathlib import Path
import re

from nicegui import ui

_GROUP_TITLE = re.compile(r'^\[([^\[\]\r\n]+)\][ \t]+(.+)$')
UNGROUPED = '미분류'
_COMPACT_STYLE = Path(__file__).with_suffix('.css')


@dataclass(frozen=True)
class DocumentTitle:
    groups: tuple[str, ...]
    title: str

    @property
    def location(self) -> str:
        return ' › '.join((*(self.groups or (UNGROUPED,)), self.title))


def split_title(title: str) -> DocumentTitle:
    title = title.strip()
    match = _GROUP_TITLE.fullmatch(title)
    if match:
        groups = tuple(part.strip() for part in match[1].split('/'))
        if len(groups) <= 12 and all(groups):
            return DocumentTitle(groups, match[2].strip())
    return DocumentTitle((), title)


@dataclass
class Group:
    children: dict[str, 'Group'] = field(default_factory=dict)
    documents: list[tuple[int, str]] = field(default_factory=list)
    count: int = 0


def group_documents(documents):
    root = Group()
    for document in documents:
        info = split_title(document['title'])
        node = root
        node.count += 1
        for part in info.groups:
            node = node.children.setdefault(part, Group())
            node.count += 1
        node.documents.append((document['id'], info.title))
    return root


class DocumentTree:
    """Loads only titles and IDs; callers decide what opening a document does."""

    def __init__(self, db, on_select, *, compact=False):
        self.db = db
        self.compact = compact
        self.on_select = on_select
        self.selected_id = None
        self.expanded: set[tuple[str, ...]] = set()
        self._closed: set[tuple[str, ...]] = set()
        if compact:
            ui.add_css(_COMPACT_STYLE.read_text(encoding='utf-8'))
            with ui.column().classes('md-compact-tree w-full min-w-0'):
                with ui.row().classes('md-tree-heading w-full items-center'):
                    ui.label('저장된 문서')
                    self.count = ui.label().classes('md-tree-total')
                self.body = ui.column().classes('md-tree-body w-full min-w-0')
        else:
            self.heading = ui.label('저장된 문서').classes('text-lg font-semibold')
            self.body = ui.column().classes('w-full gap-0 min-w-0')
        self.refresh()

    def refresh(self, selected_id=None):
        self.selected_id = selected_id
        documents = self.db.document_summaries()
        root = group_documents(documents)
        selected = next((doc for doc in documents if doc['id'] == selected_id), None)
        if selected:
            groups = split_title(selected['title']).groups
            self.expanded.update(groups[:i] for i in range(1, len(groups) + 1))
            if not groups:
                self.expanded.add(())
        if self.compact:
            self.count.set_text(f'{root.count}개')
        else:
            self.heading.set_text(f'저장된 문서 · {root.count}개')
        self.body.clear()
        with self.body:
            if not root.count:
                ui.label('저장된 문서가 없습니다.').classes(
                    'md-tree-empty' if self.compact else 'text-sm text-gray-500')
            self._subgroups(root, ())
            if root.documents:
                self._folder(UNGROUPED, (), len(root.documents),
                             lambda: self._leaves(root.documents), default_open=True)

    def _subgroups(self, group, prefix):
        for name, child in sorted(group.children.items(), key=lambda pair: pair[0].casefold()):
            path = (*prefix, name)

            def contents(g=child, p=path):
                self._leaves(g.documents)
                self._subgroups(g, p)

            self._folder(name, path, child.count, contents)

    def _folder(self, label, path, count, contents, *, default_open=False):
        def change(e):
            if e.value:
                self.expanded.add(path)
                self._closed.discard(path)
            else:
                self.expanded.discard(path)
                self._closed.add(path)

        # An ungrouped-only library remains as easy to browse as the old flat list.
        opened = path in self.expanded or (default_open and path not in self._closed)
        folder = ui.expansion(f'{label} · {count}', icon='folder', value=opened,
                              on_value_change=change).classes('w-full min-w-0').props('dense')
        child_classes = 'pl-2 border-l border-slate-500/30'
        if self.compact:
            folder.classes('md-tree-group').props('expand-icon=chevron_right')
            child_classes = 'md-tree-children'
            with folder.add_slot('header'):
                with ui.element('q-item-section'):
                    with ui.row().classes('w-full min-w-0 items-center gap-0 no-wrap'):
                        ui.icon('folder').classes('md-tree-group-icon shrink-0')
                        ui.label(label).classes('md-tree-group-label truncate').tooltip(label)
                with ui.element('q-item-section').props('side').classes('md-tree-group-count'):
                    ui.label(str(count))
        with folder:
            with ui.column().classes(f'w-full min-w-0 gap-0 {child_classes}'):
                contents()

    def _leaves(self, documents):
        for item_id, title in documents:
            selected = item_id == self.selected_id
            style = 'unelevated' if selected and not self.compact else 'flat'
            button = ui.button(title, icon='description',
                               on_click=lambda d=item_id: self.on_select(d)).props(
                f'no-caps dense align=left {style}')
            button.classes('w-full min-w-0 overflow-hidden text-left').mark(f'saved-md-{item_id}')
            if self.compact:
                button.classes('md-tree-doc').props(remove='color')
                if selected:
                    button.props('aria-current=true')
            button.tooltip(title)


class DocumentPicker:
    """Shared read-only dialog and selected document breadcrumb."""

    def __init__(self, db, on_select):
        self.db = db
        self.on_select = on_select
        self.selected_id = None
        with ui.dialog() as self.dialog, ui.card().classes(
                'w-[min(32rem,90vw)] max-h-[75vh] overflow-auto gap-2 p-3'):
            ui.label('SQLite 저장 문서 읽기 전용').classes('text-sm text-gray-500')
            self.tree = DocumentTree(db, self._choose, compact=True)
            ui.button('닫기', on_click=self.dialog.close).props('flat dense').classes('self-end')
        with ui.row().classes('w-full items-center gap-2'):
            self.button = ui.button('SQLite 저장 문서', icon='account_tree', on_click=self.open).props('outline no-caps')
            self.label = ui.label('').classes('text-sm text-gray-500 break-all')

    def set_document(self, document):
        self.selected_id = document['id'] if document else None
        self.label.set_text(split_title(document['title']).location if document else '')

    def open(self):
        self.tree.refresh(self.selected_id)
        self.dialog.open()

    def _choose(self, item_id):
        if self.on_select(item_id):
            self.dialog.close()
