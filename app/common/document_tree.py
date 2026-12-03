"""Read-only selection tree for SQLite Markdown documents."""
from dataclasses import dataclass, field
import re

from nicegui import ui

_GROUP_TITLE = re.compile(r'^\[([^\[\]\r\n]+)\][ \t]+(.+)$')
UNGROUPED = '미분류'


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

    def __init__(self, db, on_select):
        self.db = db
        self.on_select = on_select
        self.selected_id = None
        self.expanded: set[tuple[str, ...]] = set()
        self._closed: set[tuple[str, ...]] = set()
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
        self.heading.set_text(f'저장된 문서 · {root.count}개')
        self.body.clear()
        with self.body:
            if not root.count:
                ui.label('저장된 문서가 없습니다.').classes('text-sm text-gray-500')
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
        with ui.expansion(f'{label} · {count}', icon='folder', value=opened,
                          on_value_change=change).classes('w-full min-w-0').props('dense'):
            with ui.column().classes('w-full gap-0 pl-2 border-l border-slate-500/30'):
                contents()

    def _leaves(self, documents):
        for item_id, title in documents:
            selected = item_id == self.selected_id
            button = ui.button(title, icon='description',
                               on_click=lambda d=item_id: self.on_select(d)).props(
                'no-caps dense align=left ' + ('unelevated' if selected else 'flat'))
            button.classes('w-full min-w-0 overflow-hidden text-left').mark(f'saved-md-{item_id}')
            button.tooltip(title)


class DocumentPicker:
    """Shared read-only dialog and selected document breadcrumb."""

    def __init__(self, db, on_select):
        self.db = db
        self.on_select = on_select
        self.selected_id = None
        with ui.dialog() as self.dialog, ui.card().classes('w-[min(32rem,90vw)] max-h-[75vh] overflow-auto'):
            ui.label('SQLite 저장 문서 읽기 전용').classes('text-sm text-gray-500')
            self.tree = DocumentTree(db, self._choose)
            ui.button('닫기', on_click=self.dialog.close).props('flat')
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
