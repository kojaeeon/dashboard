"""AI Chat: manual, local-console access to the Pi's existing AI service."""
import base64
from datetime import datetime
import json
from io import BytesIO
import sqlite3
from PIL import Image
from nicegui import ui

from app.ai_chat.client import (Link, MAX_GOAL, MAX_IMAGE, PORT, Settings, image_type, load_catalog,
                                request_bytes, save_catalog)
from app.ai_chat.archive import archive_dialog
from app.ai_chat.history import History, PAGE
from app.ai_chat.local_tools_ui import tools_panel
from app.ai_chat.markdown import ANSWER_CSS, COPY_CODE, DIAGRAM_PREVIEW, render_answer
from app.ai_chat.picker import search_dialog
from app.ai_chat.roles import ROLE_CSS, question_preview


def render(db, *, local=False, stage_scenario=None):
    if not local:
        ui.label('AI Chat은 Pico가 연결된 Windows PC의 로컬 대시보드에서만 사용할 수 있어요.')
        return

    settings = Settings.load(db)
    models, updated = load_catalog(db)
    img = b''
    filename = ''
    active = None
    answer_raw = ''
    history = History(db)
    thread = None
    visible = []
    search_target = (None, None)
    draft_revision = 0
    picked_model = None
    ui.add_css(ANSWER_CSS + ROLE_CSS + """
        .ai-question-input { border: 1px solid #8b95a799; border-radius: .35rem;
            background: transparent; color: inherit; font: inherit; padding: .75rem;
            min-height: 7rem; resize: vertical; }
        .ai-question-input:focus { outline: 2px solid var(--q-primary, #1976d2); }
        .ai-question-input:read-only { opacity: .7; }
    """)

    async def perform(operation, payload=b'', *, draft=None):
        nonlocal active, models, updated, answer_raw
        if active is not None:
            return
        asking = operation in ('ai-ask', 'ai-ask-context')
        answer_raw = '' if asking else answer_raw
        try:
            command = (draft or settings).command(operation)
            active = Link()
            busy(True, asking)
            if operation != 'list':
                set_status('연결 확인 중…' if operation == 'ai-check' else
                           '모델 목록 조회 중…' if operation == 'ai-models' else '전송 준비 중…')
            terminal = False
            ports = []
            async for event in active.events(command, payload, cancelable=asking):
                kind = event.get('type')
                if kind == 'port':
                    ports.append(event['port'])
                elif kind == 'link':
                    connection.set_text('PC↔Pico 연결됨 · Pi 확인 중')
                elif kind == 'ready':
                    connection.set_text(f'{settings.port} · PC↔Pico 및 Pi AI 연결됨')
                    set_status('연결 확인 완료')
                    terminal = True
                elif kind == 'progress':
                    count = min(len(payload), max(0, int(event.get('sent', 0))))
                    progress.set_value(count / max(1, len(payload)))
                    set_status(f'요청 전송 중 · {count / 1000:.0f} / {len(payload) / 1000:.0f} KB')
                elif kind == 'waiting':
                    progress.set_visibility(False)
                    set_status('답변 생성 중…')
                elif kind == 'models':
                    models, updated = save_catalog(db, event)
                    apply_models()
                    show_updated()
                    set_status('모델 목록을 저장했어요.')
                    terminal = True
                elif kind == 'reply':
                    if not active.cancel_requested:
                        answer_raw = str(event['text'])
                        answer.set_content(render_answer(answer_raw))
                        live_answer.set_visibility(True)
                        set_status('답변 완료')
                    terminal = True
                elif kind == 'cancelled':
                    set_status('중단했어요. 질문과 첨부는 그대로 남겼어요.')
                    terminal = True
                elif kind == 'error' and not active.cancel_requested:
                    message = str(event.get('message', 'Pico 또는 Pi 응답 오류'))
                    if operation == 'ai-ask-context':
                        message += ' (맥락 전송: pico-link 0.5.1 이상과 호환 Pi·Pico 필요)'
                    raise ValueError(message)
            if operation == 'list':
                # The address is never changed automatically.
                port_field.set_options(sorted(set(ports + [settings.port])), value=settings.port)
                set_status(f'COM 포트 {len(ports)}개를 찾았어요.' if ports else 'COM 포트를 찾지 못했어요.')
            elif active.cancel_requested:
                set_status('중단했어요. 질문과 첨부는 그대로 남겼어요.')
            elif not terminal:
                raise ValueError('응답이 끝나지 않았습니다. pico-link와 Pi 버전을 확인하세요.')
        except (OSError, TimeoutError, ValueError, KeyError, TypeError) as exc:
            if operation == 'ai-check':
                connection.set_text('연결 확인 실패')
            set_status('실패: ' + (str(exc) or '응답 시간 초과'))
        finally:
            active = None
            busy(False)

    def set_status(value):
        status.set_text(value)
        dialog_status.set_text(value)

    def show_updated():
        try:
            stamp = datetime.fromisoformat(updated).astimezone().strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            stamp = '없음'
        refreshed.set_text('마지막 갱신: '+stamp)

    def available_models():
        return [(m['id'], m['name'], m['id']) for m in models if not img or m['image']]

    def apply_models():
        nonlocal picked_model
        match = next((item for item in available_models() if item[0] == settings.model), None)
        picked_model = match[0] if match else None
        model_name.set_text(match[1] if match else ('이미지 지원 모델을 선택하세요' if img else '모델 미선택'))
        send_button.set_enabled(active is None and bool(picked_model))

    def choose_model(value):
        if active is None and any(key == value for key, _, _ in available_models()):
            settings.model = value
            settings.save(db)
            apply_models()

    def refresh_recent():
        recent = history.threads(limit=10)
        previous.set_options(recent, value=thread if thread in recent else None)

    def save():
        port = str(port_field.value or '').upper().strip()
        if not PORT.fullmatch(port):
            set_status('COM4 형식으로 포트를 지정하세요.')
            return
        settings.port, settings.executable = port, path_field.value.strip()
        settings.java_path = java_field.value.strip() or 'java'
        settings.save(db)
        connection.set_text(f'{port} · 연결 확인 필요')
        dialog.close()

    async def load_ports():
        await perform('list', draft=Settings(settings.port, path_field.value.strip(), java_path=java_field.value.strip() or 'java'))

    async def refresh():
        await perform('ai-models')

    async def check():
        await perform('ai-check')

    def attach(data, name):
        nonlocal img, filename
        if active is not None:
            return
        try:
            if img:
                raise ValueError('이미지는 한 장만 첨부할 수 있어요. 기존 첨부를 먼저 제거하세요.')
            image_type(data)
            # Keep oversized pixel dimensions off the browser and avoid a
            # multi-megabyte websocket preview payload.
            with Image.open(BytesIO(data)) as source:
                if source.width * source.height > 16_000_000:
                    raise ValueError('이미지 해상도는 최대 1,600만 픽셀까지 지원해요.')
                source.thumbnail((320, 200))
                thumb = BytesIO()
                source.convert('RGB').save(thumb, format='JPEG', quality=80)
            img, filename = data, (name or '붙여넣은 이미지')[:180]
            preview.set_source('data:image/jpeg;base64,' + base64.b64encode(thumb.getvalue()).decode())
            file_label.set_text(filename)
            attachment.set_visibility(True)
            apply_models()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            set_status('이미지를 열 수 없어요: ' + str(exc))

    async def upload(event):
        revision = draft_revision
        try:
            file = event.file
            if file.size() > MAX_IMAGE:
                raise ValueError('이미지 한 장은 최대 5 MiB까지 첨부할 수 있어요.')
            data = await file.read()
            if revision == draft_revision:
                attach(data, file.name)
        except (OSError, ValueError) as exc:
            set_status(str(exc))
        finally:
            upload_input.reset()

    def question_card(text, *, show_full=False, attachment_name=''):
        with ui.column().classes('ai-role-card ai-role-question') as card:
            ui.label('내 질문').classes('ai-role-badge')
            if (preview_text := question_preview(text)) is not None:
                ui.label(preview_text).classes('ai-role-text')
                with ui.element('details').classes('ai-role-fold') as details:
                    if show_full:
                        details.props('open')
                    with ui.element('summary'):
                        ui.label(f'전체 질문 보기 · {len(text.splitlines()):,}줄')
                    ui.label(text).classes('ai-role-text')
            else:
                ui.label(text).classes('ai-role-text')
            if attachment_name:
                ui.label(f'첨부: {attachment_name}').classes('ai-role-text text-sm')
        return card

    def answer_card(model, text='', *, copy_action):
        with ui.column().classes('ai-role-card ai-role-answer') as card:
            with ui.row().classes('ai-role-head'):
                ui.label('AI 답변').classes('ai-role-badge')
                model_label = ui.label(model).classes('ai-role-model flex-1')
                copy_button = ui.button('답변 복사', icon='content_copy',
                                        on_click=copy_action).props('flat dense')
            block = ui.html(render_answer(text) if text else '', sanitize=True).classes('ai-md-answer w-full')
            block.on('click', js_handler=COPY_CODE)
            block.on('click', js_handler=DIAGRAM_PREVIEW)
        return card, block, model_label, copy_button

    def show_history(*, jump=False):
        transcript.clear()
        target_element = None
        with transcript:
            if visible and history.page(thread, visible[-1]['id'], 1):
                ui.button('더 오래된 메시지', on_click=load_older).props('flat')
            for row in reversed(visible):
                matched = row['id'] == search_target[0]
                match_question = matched and search_target[1] == 'question'
                with ui.column().classes('ai-turn w-full'):
                    question = question_card(row['question'], show_full=match_question)
                    card, _, _, _ = answer_card(
                        row['model'], row['answer'],
                        copy_action=lambda _, value=row['answer']: ui.clipboard.write(value),
                    )
                if matched:
                    target_element = question if match_question else card
                    target_element.classes('outline outline-2 outline-blue-500 scroll-mt-24')
                    target_element.props('data-ai-search-target')
            if visible and history.newer(thread, visible[0]['id'], 1):
                ui.button('더 최근 메시지', on_click=load_newer).props('flat')
        if jump and target_element is not None:
            ui.run_javascript(
                f"""{{ let tries = 0;
                const jump = () => {{
                    const el = document.getElementById("c{target_element.id}");
                    if (el) el.scrollIntoView({{block: "center"}});
                    else if (++tries < 30) requestAnimationFrame(jump);
                }};
                requestAnimationFrame(jump); }}"""
            )

    def load_older():
        if visible and active is None:
            visible.extend(history.page(thread, visible[-1]['id']))
            show_history()

    def load_newer():
        if visible and active is None:
            visible[:0] = history.newer(thread, visible[0]['id'])
            show_history()

    def describe_context(context=None):
        data, count = history.context(thread) if context is None and include_history.value else (
            context if context is not None else (b'', 0))
        context_note.set_text(f'이전 맥락 {count}턴 · 텍스트만 · {len(data):,} / 1,000,000 바이트')

    def switch_thread(value, target_id=None, kind=None):
        nonlocal thread, visible, answer_raw, draft_revision, search_target
        if active is not None or (value == thread and not target_id):
            return
        if value != thread:
            draft_revision += 1
            thread = value
            reset_draft()
            clear()
            answer_raw = ''
            answer.set_content('')
            live_answer.set_visibility(False)
            submitted.set_visibility(False)
            reply_copy.set_visibility(False)
            thread_title.set_text(history.title(thread) or '새 대화')
            refresh_recent()
            describe_context()
        search_target = (target_id, kind)
        if target_id:
            visible = history.newer(thread, target_id, PAGE // 2) + history.page(thread, target_id + 1)
        else:
            visible = history.page(thread)
        show_history(jump=bool(target_id))

    def new_thread():
        nonlocal thread
        if active is not None:
            return
        # Also reset an unsent draft in an already empty chat.
        thread = -1 if thread is None else thread
        switch_thread(None)
        set_status('새 대화예요. 이전 대화는 목록에 남아 있어요.')

    def clear():
        nonlocal img, filename
        img, filename = b'', ''
        attachment.set_visibility(False)
        preview.set_source('')
        apply_models()

    def reset_draft():
        ui.run_javascript(
            f'{{ const box = document.getElementById("c{goal.id}"); '
            'if (box) { box.value = ""; delete box.dataset.composing; box.dispatchEvent(new Event("input")); } }'
        )

    async def launch_local(event):
        if active is not None or not isinstance(event.args, str):
            return
        command = event.args.partition(' ')[0]
        if command in ('/문서찾기', '/docs', '/crud', '/시나리오'):
            reset_draft()
            await open_tools(event.args)

    async def ask(event):
        nonlocal answer_raw, thread, visible, draft_revision
        if active:
            return
        try:
            if not isinstance(event.args, str) or not event.args.strip():
                set_status('질문을 입력하세요.')
                return
            if event.args.partition(' ')[0] in ('/문서찾기', '/docs', '/crud', '/시나리오'):
                await launch_local(event)
                return
            question, picked = event.args.strip(), picked_model or ''
            context, count = history.context(thread) if include_history.value else (b'', 0)
            payload = request_bytes(event.args, picked, img, context)
        except (ValueError, sqlite3.Error) as exc:
            set_status(str(exc))
            return
        describe_context((context, count))
        submitted.clear()
        with submitted:
            question_card(question, attachment_name=filename if img else '')
        live_model.set_text(picked)
        live_answer.set_visibility(False)
        submitted.set_visibility(True)
        answer_raw = ''
        answer.set_content('')
        reply_copy.set_visibility(False)
        progress.set_value(0)
        progress.set_visibility(bool(img or context))
        await perform('ai-ask-context' if context else 'ai-ask', payload)
        progress.set_visibility(False)
        if not answer_raw:
            return
        try:
            thread = history.append(thread, question, answer_raw, picked)
        except sqlite3.Error:
            reply_copy.set_visibility(True)
            set_status('답변은 받았지만 SQLite에 저장하지 못했어요. 화면에서 복사할 수 있어요.')
            return
        refresh_recent()
        thread_title.set_text(history.title(thread))
        visible = history.page(thread)
        show_history()
        submitted.set_visibility(False)
        live_answer.set_visibility(False)
        answer.set_content('')
        draft_revision += 1
        reset_draft()
        clear()
        describe_context()

    async def cancel():
        if active:
            set_status('중단 요청 중…')
            cancel_button.disable()
            await active.cancel()

    def busy(value, can_cancel=False):
        goal.props('readonly' if value else None, remove=None if value else 'readonly')
        for el in (model_button, upload_input, remove, settings_button, check_button, refresh_button,
                   ports_button, save_button, previous, archive_button, fresh, include_history):
            el.set_enabled(not value)
        send_button.set_enabled(not value and bool(picked_model))
        cancel_button.set_visibility(value and can_cancel)
        cancel_button.set_enabled(value and can_cancel)

    with ui.card().classes('w-full gap-4 p-4'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label('AI Chat').classes('text-2xl font-bold')
            fresh = ui.button('새 대화', icon='add', on_click=new_thread).props('outline')
            previous = ui.select(history.threads(limit=10), label='최근 대화',
                                 on_change=lambda event: switch_thread(event.value)
                                 if event.value is not None else None).classes('w-56').props('outlined dense')
            archive_button = ui.button('이전 대화 검색', icon='search',
                                       on_click=lambda: open_archive()).props('outline')
            settings_button = ui.button('연결 설정', icon='settings', on_click=lambda: dialog.open()).props('outline')
        with ui.row().classes('w-full items-center gap-4'):
            connection = ui.label(f'{settings.port} · 연결 확인 필요')
            check_button = ui.button('연결 확인', on_click=check).props('flat')
            model_button = ui.button('모델 선택', icon='search',
                                     on_click=lambda: open_models()).props('outline')
            model_name = ui.label('').classes('grow break-all')
        ui.label('AI 질문은 선택한 OpenRouter 모델 사용 · 문서찾기와 CRUD 조회는 로컬 · 시나리오 생성은 Pi 설정 모델 사용').classes('rounded p-2 bg-blue-50 text-blue-900 w-full')
        thread_title = ui.label('새 대화').classes('font-bold')
        transcript = ui.column().classes('ai-chat-transcript w-full')
        submitted = ui.column().classes('ai-turn w-full')
        submitted.set_visibility(False)
        live_answer, answer, live_model, reply_copy = answer_card(
            '', copy_action=lambda: ui.clipboard.write(answer_raw),
        )
        live_answer.set_visibility(False)
        reply_copy.set_visibility(False)
        with ui.row().classes('w-full items-center gap-2'):
            include_history = ui.switch('이전 맥락 포함', value=True, on_change=lambda _: describe_context())
            context_note = ui.label('').classes('text-sm')
        # Let the browser own the draft; never mirror an in-progress IME value.
        async def open_tool_menu():
            await open_tools('/crud')
        ui.button('로컬 도구', icon='build', on_click=open_tool_menu).props('outline dense')
        open_tools = tools_panel(db, stage_scenario=stage_scenario)
        goal = ui.element('textarea').props(
            'rows=4 aria-label="질문 입력" placeholder="질문을 입력하세요"'
        ).classes('ai-question-input w-full')
        counter = ui.label(f'0 / {MAX_GOAL:,}자').props('aria-live=polite').classes('text-xs text-gray-500')
        goal.on('input', js_handler="""event => {
            const count = Array.from(event.currentTarget.value).length;
            const label = document.getElementById(COUNTER_ID);
            if (!label) return;
            label.textContent = count.toLocaleString('ko-KR') + ' / ' +
                (LIMIT).toLocaleString('ko-KR') + '자' + (count > LIMIT ? ' · 전송 한도 초과' : '');
            label.classList.toggle('text-red-700', count > LIMIT);
            label.classList.toggle('text-gray-500', count <= LIMIT);
        }""".replace('COUNTER_ID', json.dumps(f'c{counter.id}')).replace('LIMIT', str(MAX_GOAL)))
        goal.on('compositionstart', js_handler="e => { e.currentTarget.dataset.composing = 'true'; }")
        goal.on('compositionend', js_handler="e => { delete e.currentTarget.dataset.composing; }")
        upload_input = ui.upload(label='이미지 첨부 · Ctrl+V · 1장, 최대 5 MiB', on_upload=upload,
                                 on_rejected=lambda: set_status('PNG, JPG, WebP 한 장(최대 5 MiB)을 선택하세요.'),
                                 auto_upload=True, max_file_size=MAX_IMAGE).props('accept="image/png,image/jpeg,image/webp"').classes('w-full')
        # Clipboard images use the same local multipart endpoint as the
        # picker, not the smaller Socket.IO event channel.
        upload_url = json.dumps(upload_input.props['url'])
        goal.on('paste', lambda: set_status('이미지 한 장(최대 5 MiB)만 붙여넣을 수 있어요.'), js_handler="""async event => {
          const items = [...(event.clipboardData?.items || [])];
          const images = items.filter(a => a.kind === 'file' && a.type.startsWith('image/'));
          if (!images.length) return;
          event.preventDefault();
          const image = images[0].getAsFile();
          if (images.length !== 1 || !image || image.size > 5*1024*1024 || !image.size) { emit(); return; }
          const body = new FormData();
          body.append('file', image, '붙여넣은 이미지');
          try {
            const response = await fetch(UPLOAD_URL, {method:'POST', body, credentials:'same-origin'});
            if (!response.ok) emit();
          } catch { emit(); }
        }""".replace('UPLOAD_URL', upload_url))
        with ui.row().classes('items-center') as attachment:
            preview = ui.image('').classes('w-28')
            file_label = ui.label('')
            remove = ui.button('제거', on_click=clear).props('flat')
        attachment.set_visibility(False)
        with ui.row().classes('items-center w-full'):
            status = ui.label('연결을 확인한 뒤 질문을 보내세요.').classes('flex-1')
            cancel_button = ui.button('중단', color='negative', on_click=cancel)
            send_button = ui.button('보내기', icon='send')
            send_button.on('click', ask, js_handler="""() => {
                const box = document.getElementById(GOAL_ID);
                if (box && !box.readOnly && !box.dataset.composing) emit(box.value);
            }""".replace('GOAL_ID', json.dumps(f'c{goal.id}')))
        goal.on('keydown', launch_local, js_handler="""event => {
            if (event.key !== 'Enter' || event.shiftKey || event.ctrlKey || event.altKey ||
                event.metaKey || event.isComposing || event.keyCode === 229 ||
                event.currentTarget.dataset.composing) return;
            event.preventDefault();
            if (event.repeat || event.currentTarget.readOnly) return;
            const draft = event.currentTarget.value;
            if (['/문서찾기', '/docs', '/crud', '/시나리오'].includes(draft.split(' ')[0])) {
                emit(draft);
                return;
            }
            document.getElementById(SEND_ID)?.click();
        }""".replace('SEND_ID', json.dumps(f'c{send_button.id}')))
        ui.label('Enter 보내기 · Shift+Enter 줄바꿈 · /문서찾기 · /crud · /시나리오').classes('text-xs text-gray-500')
        progress = ui.linear_progress(value=0, show_value=False).classes('w-full')
        progress.set_visibility(False)

        # Match the document viewer controls without changing chat selection or paging.
        def jump_button(icon, label, target, end):
            button = ui.button(icon=icon).props(f'flat round aria-label="{label}"').tooltip(label)
            button.on('click', js_handler=f"""() => {{
                const node = document.getElementById('c{target.id}');
                node?.scrollIntoView({{behavior: 'instant', block: '{'end' if end else 'start'}'}});
            }}""")

        thread_title.style('scroll-margin-top: 140px')
        progress_anchor = ui.element('div').classes('w-full').style('scroll-margin-bottom: 24px')
        with ui.column().classes('document-jump-widget gap-1').props(
                'role="navigation" aria-label="대화 처음과 끝으로 이동"'):
            jump_button('vertical_align_top', '대화 맨 위로 이동', thread_title, False)
            ui.separator()
            jump_button('vertical_align_bottom', '대화 맨 아래로 이동', progress_anchor, True)
    with ui.dialog() as dialog, ui.card().classes('w-full max-w-xl gap-3'):
        ui.label('AI Chat 연결 설정').classes('text-lg font-bold')
        path_field = ui.input('PicoLink EXE/JAR 전체 경로', value=settings.executable,
                              on_change=lambda e: java_field.set_visibility(str(e.value or '').strip().lower().endswith('.jar')),
                              placeholder=r'기본: tools\pico-link\pico-link.exe').classes('w-full')
        java_field = ui.input('Java 실행 경로', value=settings.java_path,
                              placeholder='java 또는 java.exe 전체 경로').classes('w-full')
        java_field.set_visibility(settings.executable.strip().lower().endswith('.jar'))
        with ui.row().classes('items-center'):
            port_field = ui.select([settings.port], value=settings.port, label='COM 포트', with_input=True,
                                   new_value_mode='add-unique').classes('min-w-36')
            ports_button = ui.button('포트 검색', on_click=load_ports).props('flat')
        ui.label('모델 목록은 저장된 연결로 조회해요. 연결을 변경했다면 먼저 저장하세요.').classes('text-xs text-gray-500')
        refreshed = ui.label('')
        dialog_status = ui.label('')
        with ui.row().classes('items-center'):
            refresh_button = ui.button('모델 목록 새로고침', on_click=refresh).props('outline')
            save_button = ui.button('설정 저장', on_click=save)
    open_models = search_dialog('모델 선택', '모델명 또는 ID 검색', available_models,
                                lambda: picked_model, choose_model, '연결 설정에서 모델 목록을 새로고침하세요.')
    open_archive = archive_dialog(db, switch_thread)
    show_updated()
    apply_models()
    describe_context()
    busy(False)
