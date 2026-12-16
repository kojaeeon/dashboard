"""Pick one immutable catalog snapshot for Code Gen."""
import sqlite3

from nicegui import run, ui

from app.ai_chat.local_catalog import Catalog, CatalogError
from app.ai_chat.local_tools_ui import catalog_profile_label, configured_catalog_sources, open_metadata_dialog
from app.runtime import data_root


class MetadataPicker:
    LIVE = '업무 DB 연결'
    SAVED = '로컬 SQLite 저장본'

    def __init__(self, on_change):
        self.sources = configured_catalog_sources()
        self.catalog = Catalog(data_root() / 'local-tools' / 'catalog.sqlite3')
        self.on_change = on_change
        self.selected = None
        self.current_source = None
        self.results = []
        self.facets = []
        self.busy = False
        self._setting = False
        with ui.card().classes('w-full min-w-0'):
            ui.label('① 테이블 메타 출처').classes('text-lg font-semibold')
            self.mode = ui.toggle([self.LIVE, self.SAVED], value=self.LIVE if self.sources else self.SAVED)
            with ui.row().classes('w-full gap-2 items-center'):
                self.kind = ui.select({}, label='DB 종류', clearable=True).props('outlined dense').classes('min-w-24 grow')
                self.profile = ui.select({}, label='연결 프로필', clearable=True).props('outlined dense').classes('min-w-32 grow')
            with ui.row().classes('w-full gap-2 items-center'):
                self.catalog_filter = ui.select({}, label='카탈로그', clearable=True).props('outlined dense').classes('min-w-24 grow')
                self.schema = ui.select({}, label='스키마', clearable=True).props('outlined dense').classes('min-w-24 grow')
                self.namespace_btn = ui.button('목록 갱신', icon='refresh', on_click=self.reload_facets).props('outline dense')
            with ui.row().classes('w-full gap-2 items-center'):
                self.schema_text = ui.input('스키마 직접 입력 (선택)').props('outlined dense maxlength=128').classes('w-full')
            with ui.row().classes('w-full gap-2 items-center'):
                self.term = ui.input('테이블명·설명 검색').props('outlined dense maxlength=128').classes('grow')
                self.search_btn = ui.button('조회', icon='search', on_click=self.search)
            self.table = ui.select({}, label='② 테이블 선택', with_input=True, clearable=True).props('outlined dense').classes('w-full')
            with ui.row().classes('w-full gap-2'):
                self.view_btn = ui.button('메타 보기', icon='table_view', on_click=self.view).props('outline dense')
                self.save_btn = ui.button('SQLite에 메타 저장', icon='save', on_click=self.save).props('outline dense')
            self.status = ui.label('').props('aria-live=polite').classes('text-sm text-gray-500')
        self.mode.on_value_change(lambda _: self._mode_changed())
        self.kind.on_value_change(lambda _: self._filters_changed('kind'))
        self.profile.on_value_change(lambda _: self._filters_changed('profile'))
        self.catalog_filter.on_value_change(lambda _: self._filters_changed('catalog'))
        self.schema.on_value_change(lambda _: self._clear())
        self.schema_text.on_value_change(lambda _: self._clear())
        self.table.on_value_change(self.choose)
        self.term.on('keydown.enter', self.search, js_handler='e => { if (!e.isComposing && e.keyCode !== 229) emit(); }')
        self._mode_changed(notify=False)

    @property
    def live(self):
        return self.mode.value == self.LIVE

    def _clear(self, *, keep_results=False, notify=True):
        if self._setting:
            return
        self.selected = self.current_source = None
        if not keep_results:
            self._setting = True
            try:
                self.results = []
                self.table.set_options({}, value=None)
            finally:
                self._setting = False
        if notify:
            self.on_change(None)
        self._controls()

    def clear_selection(self):
        self._clear(keep_results=False)

    def _filtered(self, include_kind=True, include_profile=True, include_catalog=True):
        return [
            row for row in self.facets
            if (not include_kind or self.kind.value is None or row[2] == self.kind.value)
            and (not include_profile or self.profile.value is None or row[0] == self.profile.value)
            and (not include_catalog or self.catalog_filter.value is None or row[3] == self.catalog_filter.value)
        ]

    def _filters_changed(self, changed):
        if self._setting:
            return
        if changed == 'profile' and self.live:
            self.facets = [(key, catalog_profile_label(key), source.dialect, '', '')
                           for key, source in self.sources.items()]
        self._update_filters()
        self._clear()

    def _update_filters(self):
        self._setting = True
        try:
            def opts(element, options, *, default=None):
                value = element.value if element.value in options else default
                element.set_options(options, value=value)

            opts(self.kind, {f[2]: f[2].upper() for f in self.facets})
            profiles = {f[0]: f[1] for f in self._filtered(include_profile=False, include_catalog=False)}
            default = next(iter(profiles)) if self.live and profiles else None
            opts(self.profile, profiles, default=default)
            opts(self.catalog_filter, {f[3]: f[3] or '(카탈로그 없음)'
                                       for f in self._filtered(include_catalog=False) if f[3] or not self.live})
            opts(self.schema, {f[4]: f[4] for f in self._filtered() if f[4]})
        finally:
            self._setting = False

    def _mode_changed(self, notify=True):
        self._setting = True
        try:
            for ctl in (self.kind, self.profile, self.catalog_filter, self.schema, self.schema_text):
                ctl.set_value(None if ctl is not self.schema_text else '')
        finally:
            self._setting = False
        self.schema_text.set_visibility(self.live)
        try:
            self.facets = ([(key, catalog_profile_label(key), source.dialect, '', '')
                            for key, source in self.sources.items()] if self.live else self.catalog.saved_facets())
        except (OSError, sqlite3.Error):
            self.facets = []
            self.status.set_text('로컬 메타 저장소를 열지 못했어요.')
            self._update_filters()
            self._clear(notify=notify)
            return
        self._update_filters()
        self._clear(notify=notify)
        self.status.set_text('조회할 테이블을 검색하세요.' if not self.live or self.sources
                             else '설정된 업무 DB가 없어요. 저장본을 선택하거나 연결 설정을 확인하세요.')

    def _controls(self):
        for ctl in (self.mode, self.kind, self.profile, self.catalog_filter, self.schema,
                    self.schema_text, self.namespace_btn, self.term, self.search_btn, self.table):
            ctl.set_enabled(not self.busy)
        self.view_btn.set_enabled(not self.busy and self.selected is not None)
        self.save_btn.set_enabled(not self.busy and self.current_source is not None)

    async def reload_facets(self):
        if self.busy:
            return
        self.busy = True
        self._controls()
        try:
            if self.live:
                key = self.profile.value
                source = self.sources.get(key)
                if source is None:
                    self.status.set_text('연결 프로필을 먼저 선택하세요.')
                    return
                rows = await run.io_bound(source.namespaces)
                self.facets = [row for row in self.facets if row[0] != key] + [
                    (key, catalog_profile_label(key), source.dialect, c, s) for c, s in rows
                ]
                if not rows:
                    self.facets.append((key, catalog_profile_label(key), source.dialect, '', ''))
            else:
                self.facets = await run.io_bound(self.catalog.saved_facets)
            self._update_filters()
            self._clear()
            self.status.set_text('카탈로그·스키마 목록을 갱신했어요.')
        except Exception:
            self.status.set_text('목록을 읽지 못했어요. 연결 또는 로컬 데이터 폴더를 확인하세요.')
        finally:
            self.busy = False
            self._controls()

    async def search(self):
        if self.busy:
            return
        self._clear()
        self.busy = True
        self._controls()
        self.status.set_text('테이블 조회 중…')
        try:
            term = self.term.value or ''
            if self.live:
                key = self.profile.value
                source = self.sources.get(key)
                if source is None:
                    self.status.set_text('업무 DB 연결 프로필을 선택하세요.')
                    return
                schema = (self.schema_text.value or '').strip() or self.schema.value or ''
                method = getattr(source, 'search_details', None)
                found = (await run.io_bound(method, term, schema, 50) if method else
                         [(row, '') for row in await run.io_bound(self.catalog.search, source, term, schema, limit=50)])
                self.results = [(key, row) for row, _ in found]
                labels = {i: f'{row.schema}.{row.name}' + (f' · {remarks}' if remarks else '')
                          for i, (row, remarks) in enumerate(found)}
            else:
                found = await run.io_bound(self.catalog.find_saved, term, source_key=self.profile.value,
                                           dialect=self.kind.value, catalog_name=self.catalog_filter.value,
                                           schema=self.schema.value, limit=50)
                self.results = found
                labels = {i: ' · '.join(filter(None, (r.snapshot.catalog_name,
                          f'{r.snapshot.table.schema}.{r.snapshot.table.name}', r.snapshot.remarks,
                          r.profile_label, r.snapshot.dialect.upper(), r.saved_at)))
                          for i, r in enumerate(found)}
            self.table.set_options(labels, value=None)
            self.status.set_text(f'{len(labels)}개 · 최대 50개 표시' if labels else
                                 '일치하는 테이블이 없어요.' if self.live else
                                 '일치하는 저장본이 없어요. 먼저 AI Chat 또는 업무 DB에서 메타를 저장하세요.')
        except Exception:
            self.status.set_text('테이블을 읽지 못했어요. 연결 또는 로컬 데이터 폴더를 확인하세요.')
        finally:
            self.busy = False
            self._controls()

    async def choose(self, event):
        if self._setting or self.busy:
            return
        i = event.value
        self._clear(keep_results=True)
        if not isinstance(i, int) or not 0 <= i < len(self.results):
            return
        self.busy = True
        self._controls()
        self.status.set_text('컬럼과 키 정보 읽는 중…')
        try:
            if self.live:
                key, table = self.results[i]
                source = self.sources[key]
                snapshot = await run.io_bound(self.catalog.load, source, table, refresh=True)
                if snapshot.warning:
                    raise CatalogError('업무 DB에서 최신 메타를 읽지 못했어요. 저장본 모드를 확인하세요.')
                if self.catalog_filter.value not in (None, snapshot.catalog_name):
                    raise CatalogError('선택한 카탈로그와 현재 연결이 달라요. 목록을 갱신하세요.')
                self.current_source = (source, catalog_profile_label(key))
            else:
                snapshot = self.results[i].snapshot
            self.selected = snapshot
            self.on_change(snapshot)
            self.status.set_text(f'{snapshot.table.schema}.{snapshot.table.name} · 컬럼 {len(snapshot.columns)}개'
                                 + (' · 업무 DB에 연결하지 않음' if not self.live else ' · 업무 DB 조회'))
        except CatalogError as exc:
            self.status.set_text(str(exc))
        except (OSError, TypeError, ValueError, sqlite3.Error):
            self.status.set_text('선택한 테이블의 메타를 표시하지 못했어요.')
        finally:
            self.busy = False
            self._controls()

    def _capture_save(self):
        if self.selected is None or self.current_source is None:
            return None
        snapshot = self.selected
        source, label = self.current_source
        return lambda: self.catalog.save_explicit(source, snapshot, label)

    def view(self):
        if self.selected is not None:
            open_metadata_dialog(self.selected, save_metadata=self._capture_save())

    async def save(self):
        action = self._capture_save()
        if action is None or self.busy:
            return
        self.busy = True
        self._controls()
        try:
            await run.io_bound(action)
            self.status.set_text('로컬 SQLite에 메타를 저장했어요.')
        except (CatalogError, OSError, sqlite3.Error):
            self.status.set_text('메타를 저장하지 못했어요. 연결 또는 데이터 폴더를 확인하세요.')
        finally:
            self.busy = False
            self._controls()
