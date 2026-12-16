"""Code Gen UI. Inject a CodeGenerator to connect the real service."""
from pathlib import PurePosixPath
import re

from nicegui import run, ui

from app.codegen.service import (
    CodeGenerator, GeneratedFile, GenerationRequest, PreviewGenerator, TARGETS, build_zip,
)
from app.codegen.local import LocalGenerator, configured_generator, snapshot_java_fields
from app.codegen.extra_vo import ExtraVo, VoField, render_extra_vo
from app.codegen.metadata_picker import MetadataPicker
from app.ai_chat.local_tools_ui import copy_button
from app.common.database import Database
from app.codegen.frontmatter import markdown_sources, read_work_item, saved_markdown_source, work_item_yaml
from app.common.document_tree import DocumentPicker


def render(db: Database, generator: CodeGenerator | None = None, *, local_tools=True):
    provider = generator if generator is not None else (configured_generator() if local_tools else None) or PreviewGenerator()
    local = isinstance(provider, LocalGenerator)
    files: list[GeneratedFile] = []
    selected_path = ''
    archive_name = 'code_gen.zip'
    md_sources = {}
    picker = None
    revision = 0
    extra_vos: list[ExtraVo] = []

    ui.label('JINJA2 · CODE GENERATOR').classes('eyebrow')
    ui.label('Code Gen').classes('page-title')
    ui.label('테이블과 서비스 정보를 입력하고 생성할 코드를 확인하세요.').classes('text-gray-500')

    def invalidate():
        nonlocal selected_path, revision
        revision += 1
        files.clear()
        selected_path = ''
        download_button.disable()
        file_list.refresh()
        preview.refresh()
        status.set_text('입력이 변경되었습니다. 코드 미리보기를 실행하세요.')

    def select_file(path: str):
        nonlocal selected_path
        selected_path = path
        file_list.refresh()
        preview.refresh()

    @ui.refreshable
    def file_list():
        file_count.set_text(f'{len(files)}개 파일')
        if not files:
            ui.label('미리보기 후 생성 파일이 표시됩니다.').classes('text-gray-500')
        for file in files:
            ui.button(PurePosixPath(file.path).name, icon='description',
                      on_click=lambda path=file.path: select_file(path)).props(
                          'flat no-caps align=left' if file.path != selected_path else 'no-caps align=left'
                      ).classes('w-full').mark('code-gen-file')

    @ui.refreshable
    def preview():
        file = next((f for f in files if f.path == selected_path), None)
        if file is None:
            ui.label('코드 미리보기').classes('text-lg font-semibold')
            ui.label('생성 정보를 입력하고 미리보기를 실행하세요.').classes('text-gray-500')
            return
        ui.label(PurePosixPath(file.path).name).classes('text-lg font-semibold break-all')
        ui.label(file.path).classes('text-xs text-gray-500 break-all')
        copy_button('파일 복사', file.content, 'outline dense no-caps')
        ui.code(file.content, language=file.language).classes('w-full')


    def table_selected(snapshot):
        if snapshot is not None:
            table_name.set_value(f'{snapshot.table.schema}.{snapshot.table.name}')
        elif local:
            table_name.set_value('')
        invalidate()

    @ui.refreshable
    def extra_vo_list():
        if not extra_vos:
            ui.label('추가 VO 없음').classes('text-sm text-gray-500')
        for item in extra_vos:
            with ui.row().classes('w-full items-center justify-between'):
                ui.label(f'{"공통" if item.kind == "common" else "서비스"} · {item.package_path}.{item.class_name}'
                         f' · 필드 {len(item.fields)}개').classes('text-sm break-all')
                ui.button(icon='delete_outline', on_click=lambda item=item: remove_vo(item)).props(
                    'flat dense round aria-label="추가 VO 제거"')
        with ui.row().classes('w-full items-center gap-2'):
            ui.button('공통 VO 추가', icon='add', on_click=lambda: edit_extra_vo('common')).props('outline dense')
            ui.button('서비스 VO 추가', icon='add', on_click=lambda: edit_extra_vo('service')).props('outline dense')

    def remove_vo(item):
        if generate_button.enabled:
            extra_vos.remove(item)
            extra_vo_list.refresh()
            invalidate()

    def edit_extra_vo(kind):
        if not generate_button.enabled:
            return
        try:
            fields = dict(snapshot_java_fields(picker.selected)) if picker is not None and picker.selected is not None else {}
        except ValueError:
            fields = {}
        package = (package_path.value or '').strip()
        proposed = (package + ('.common.vo' if kind == 'common' else '.vo')) if package else ''
        label = '공통' if kind == 'common' else '서비스'
        with ui.dialog() as dialog, ui.card().classes('w-full max-w-2xl'):
            ui.label(f'{label} VO 추가').classes('text-lg font-semibold')
            cls_name = ui.input('클래스명', placeholder='SearchRequestVo').props('outlined').classes('w-full')
            vo_package = ui.input('VO 패키지', value=proposed).props('outlined').classes('w-full')
            source_fields = ui.select({name: f'{name} · {jtype}' for name, jtype in fields.items()},
                                      label='테이블에서 가져올 필드', multiple=True, with_input=True,
                                      clearable=True).props('outlined use-chips').classes('w-full')
            if not fields:
                source_fields.disable()
            manual = ui.textarea('직접 추가할 필드 (줄마다 이름: Java타입)',
                                 placeholder='pageNumber: Integer\nrequestId: String').props('outlined').classes('w-full')
            error = ui.label('').props('aria-live=polite').classes('text-sm text-red-600')

            def add():
                try:
                    selected_names = set(source_fields.value or ())
                    vo_fields = [VoField(name, jtype) for name, jtype in fields.items() if name in selected_names]
                    for line in (manual.value or '').splitlines():
                        if not line.strip():
                            continue
                        name, sep, java_type = line.partition(':')
                        if not sep:
                            raise ValueError('직접 입력한 필드는 이름: Java타입 형식으로 입력하세요.')
                        vo_fields.append(VoField(name.strip(), java_type.strip()))
                    vo = ExtraVo(kind, (cls_name.value or '').strip(), (vo_package.value or '').strip(), tuple(vo_fields))
                    if any((e.package_path, e.class_name) == (vo.package_path, vo.class_name) for e in extra_vos):
                        raise ValueError('같은 패키지에 같은 이름의 VO가 이미 있어요.')
                    if len(extra_vos) >= 20:
                        raise ValueError('추가 VO는 한 번에 최대 20개까지 만들 수 있어요.')
                    render_extra_vo(vo, provider.template_dir if local else None)
                    extra_vos.append(vo)
                except ValueError as exc:
                    error.set_text(str(exc))
                    return
                dialog.close()
                extra_vo_list.refresh()
                invalidate()

            with ui.row().classes('w-full justify-end'):
                ui.button('취소', on_click=dialog.close).props('flat')
                ui.button('목록에 추가', on_click=add)
        dialog.on('hide', lambda: dialog.delete())
        dialog.open()

    def render_outputs(request, snapshot, additions):
        if request.targets:
            request.validate()
            if local and picker is not None:
                if snapshot is None:
                    raise ValueError('업무 DB나 로컬 SQLite 저장본에서 테이블을 먼저 선택하세요.')
                generated = provider.generate_from_snapshot(request, snapshot)
            else:
                generated = provider.generate(request)
        else:
            generated = []
        generated = list(generated) + [render_extra_vo(vo, provider.template_dir if local else None) for vo in additions]
        if not generated:
            raise ValueError('생성할 항목을 한 개 이상 선택하세요.')
        seen = set()
        for item in generated:
            if item.language != 'java':
                continue
            package = re.search(r'^\s*package\s+([\w.]+)\s*;', item.content, re.MULTILINE)
            qualified = (package.group(1) if package else '', PurePosixPath(item.path).stem)
            if qualified in seen:
                raise ValueError(f'이름이 겹치는 Java 파일이 있어요: {qualified[1]}')
            seen.add(qualified)
        build_zip(generated)  # Check paths before enabling download.
        return generated

    async def generate():
        nonlocal selected_path, archive_name
        request = GenerationRequest(
            table_name=(table_name.value or '').strip(),
            service_name=(service_name.value or '').strip(),
            service_korean_name=(korean_name.value or '').strip(),
            package_path=(package_path.value or '').strip(),
            targets=tuple(target for target, check in target_checks.items() if check.value),
            program_name=(program_name.value or "").strip().removesuffix(".xfdl").removesuffix(".XFDL"),
        )
        expected_revision = revision
        snapshot = picker.selected if picker is not None else None
        generate_button.disable()
        download_button.disable()
        try:
            generated = await run.io_bound(render_outputs, request, snapshot, tuple(extra_vos))
            if expected_revision != revision:
                return
            files[:] = generated
            selected_path = files[0].path
            archive_name = (f'{request.service_name}.zip' if request.targets else 'extra-vo.zip')
            status.set_text('샘플 미리보기 · 실제 생성 서비스 연결 전' if request.targets and isinstance(provider, PreviewGenerator)
                            else '코드 생성 완료')
            download_button.enable()
        except Exception as exc:
            if expected_revision != revision:
                return
            files.clear()
            selected_path = ''
            status.set_text(f'미리보기 실패: {exc}')
            ui.notify(str(exc), type='negative')
        finally:
            file_list.refresh()
            preview.refresh()
            generate_button.enable()

    def download_all():
        try:
            ui.download(build_zip(files), filename=archive_name, media_type='application/zip')
        except ValueError as exc:
            ui.notify(str(exc), type='warning')

    def apply_markdown(event):
        if not event.value:
            md_location.set_text('MD 선택 없음 · 현재 입력값을 유지합니다.')
            md_status.set_text('직접 입력할 수 있습니다.')
            md_yaml.set_content('')
            return
        document_picker.set_document(None)
        apply_source(md_sources.get(event.value))

    def choose_saved(item_id):
        if not generate_button.enabled:
            return False
        document = db.document(item_id)
        if document is None:
            document_picker.tree.refresh(document_picker.selected_id)
            ui.notify('저장 문서를 찾을 수 없습니다.', type='warning')
            return False
        md_select.set_value(None)
        document_picker.set_document(document)
        apply_source(saved_markdown_source(document))
        return True

    def apply_source(source):
        try:
            if source is None:
                raise ValueError('목록을 새로고침하고 MD를 다시 선택하세요.')
            values = read_work_item(source.read())
        except (OSError, UnicodeError, ValueError) as exc:
            md_status.set_text(f'자동 입력 실패: {exc}')
            md_location.set_text(source.location if source else '')
            md_yaml.set_content('')
            ui.notify(str(exc), type='warning')
            return
        # Parse all four inputs before changing any field.
        if picker is not None:
            selected = picker.selected
            if selected is None or f'{selected.table.schema}.{selected.table.name}' != values['table_name']:
                picker.clear_selection()
                schema_hint, dot, term = values['table_name'].rpartition('.')
                picker.term.set_value(term or values['table_name'])
                if picker.live:
                    picker.schema_text.set_value(schema_hint if dot else '')
                if local:
                    picker.status.set_text('MD의 테이블명을 읽었어요. 조회한 뒤 테이블을 선택하세요.')
        table_name.set_value(values['table_name'])
        service_name.set_value(values['service_name'])
        korean_name.set_value(values['service_korean_name'])
        package_path.set_value(values['package_path'])
        program_name.set_value(values.get('program_name', ''))
        invalidate()
        md_location.set_text(source.location)
        md_yaml.set_content(work_item_yaml(values))
        md_status.set_text(f'생성 정보 {len(values)}개를 자동 입력했습니다. 입력값은 직접 수정할 수 있습니다.')

    async def reload_markdown():
        refresh_md.disable()
        try:
            sources, warnings = await run.io_bound(markdown_sources, db, include_saved=False)
            md_sources.clear()
            md_sources.update({source.key: source for source in sources})
            md_select.set_value(None)
            md_select.set_options({source.key: source.label for source in sources})
            if document_picker.selected_id is None:
                md_status.set_text('저장 문서 또는 로컬 MD를 고르면 생성 정보를 자동 입력합니다.')
            if warnings:
                ui.notify('일부 폴더를 읽지 못했습니다: ' + '; '.join(warnings), type='warning')
        finally:
            refresh_md.enable()

    with ui.row().classes('w-full items-start gap-5 flex-wrap lg:flex-nowrap'):
        with ui.column().classes('w-full lg:w-2/5 min-w-0 gap-5'):
            if generator is None and local_tools:
                picker = MetadataPicker(table_selected)
            with ui.card().classes('w-full'):
                ui.label('MD에서 자동 입력').classes('text-lg font-semibold')
                document_picker = DocumentPicker(db, choose_saved)
                with ui.row().classes('w-full items-center gap-2'):
                    md_select = ui.select({}, label='로컬 프론트매터 MD 선택', with_input=True,
                                          clearable=True, on_change=apply_markdown).props('outlined').classes('grow min-w-0').mark('code-gen-md')
                    refresh_md = ui.button(icon='refresh', on_click=reload_markdown).props(
                        'flat round aria-label="MD 목록 새로고침"').tooltip('MD 목록 새로고침')
                md_location = ui.label('저장 문서 및 등록된 로컬 폴더의 하위 MD 파일').classes('text-xs text-gray-500 break-all')
                md_status = ui.label('MD 목록을 읽는 중입니다.').classes('text-sm text-gray-500')
                with ui.expansion('읽어온 프론트매터 보기', icon='data_object').classes('w-full'):
                    md_yaml = ui.code('', language='yaml').classes('w-full')

            # Disable inputs during service execution so a stale result cannot be downloaded.
            with ui.card().classes('w-full'):
                ui.label('생성 정보').classes('text-lg font-semibold')
                table_name = ui.input('테이블명 *', placeholder='DEMO.ORDERS', on_change=invalidate).props('outlined').classes('w-full')
                if local and picker is not None:
                    table_name.props('readonly')
                else:
                    ui.label('스키마.테이블 또는 테이블명').classes('text-xs text-gray-500')
                service_name = ui.input('서비스명 *', placeholder='CraInspection', on_change=invalidate).props('outlined').classes('w-full')
                korean_name = ui.input('서비스 한글명 *', placeholder='CRA 정기점검', on_change=invalidate).props('outlined').classes('w-full')
                package_path = ui.input('패키지 경로 *', placeholder='com.kaml.cra.inspection', on_change=invalidate).props('outlined').classes('w-full')
                program_name = ui.input('화면 파일명 (pgmNm)', on_change=invalidate).props('outlined').classes('w-full')
                ui.label('템플릿 세트 · 로컬 Jinja2' if local else '템플릿 세트 · Spring + MyBatis').classes('text-sm')
                ui.label('생성 대상').classes('font-semibold')
                with ui.row().classes('gap-2 flex-wrap'):
                    target_checks = {target: ui.checkbox('Mapper XML' if target == 'Mapper' else target,
                                                        value=(target != 'Service' or not local), on_change=invalidate)
                                     for target in (provider.available_targets if local else TARGETS)}
                if local and 'Service' not in provider.available_targets:
                    ui.label('Service는 로컬 service.java.j2가 있는 경우에만 선택할 수 있어요.').classes('text-xs text-gray-500')
                ui.separator()
                ui.label('추가 VO').classes('font-semibold')
                extra_vo_list()
                generate_button = ui.button('코드 미리보기', icon='code', on_click=generate).classes('w-full').mark('code-gen-preview')
                ui.label('선택한 원본 DB 종류와 기존 로컬 템플릿으로 생성합니다.' if local else '현재는 Jinja2 샘플 템플릿으로 표시합니다.').classes('text-xs text-gray-500')
        with ui.column().classes('w-full lg:w-3/5 min-w-0 gap-5'):
            with ui.card().classes('w-full'):
                with ui.row().classes('w-full items-center justify-between gap-2'):
                    ui.label('생성 파일').classes('text-lg font-semibold')
                    with ui.row().classes('items-center gap-2'):
                        file_count = ui.label('0개 파일').classes('text-sm text-gray-500')
                        download_button = ui.button(icon='download', on_click=download_all).props(
                            'flat round aria-label="전체 다운로드"').tooltip('전체 다운로드 (ZIP)').mark('code-gen-download')
                        download_button.disable()
                file_list()
            with ui.card().classes('w-full min-w-0'):
                preview()
                status = ui.label('미리보기 실행 전').classes('text-sm text-gray-500')

    # Bind after construction: changes at initialization must not reference later controls.
    for control in (table_name, service_name, korean_name, package_path, program_name, *target_checks.values()):
        control.bind_enabled_from(generate_button, 'enabled')
    document_picker.button.bind_enabled_from(generate_button, 'enabled')
    md_select.bind_enabled_from(generate_button, 'enabled')
    refresh_md.bind_enabled_from(generate_button, 'enabled')
    ui.timer(0.1, reload_markdown, once=True)
