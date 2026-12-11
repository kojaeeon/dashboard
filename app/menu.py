"""Application navigation and appearance controls."""
from nicegui import ui


def build_menu(*, app_theme, mermaid_theme, mermaid_themes,
               on_app_theme, on_mermaid_theme, header_collapsed=False,
               on_header_collapsed=lambda _: None):
    def set_header(collapsed):
        on_header_collapsed(collapsed)
        header.value = not collapsed
        expand.set_visibility(collapsed)
        target = expand if collapsed else collapse
        ui.run_javascript(
            f'requestAnimationFrame(() => document.getElementById("c{target.id}")?.focus({{preventScroll: true}}))'
        )

    with ui.header(value=not header_collapsed).classes('studio-header') as header:
        with ui.row().classes('items-center gap-3'):
            ui.element('img').props('src=/assets/red-dash.svg alt=""').classes('brand-symbol')
            with ui.column().classes('gap-0'):
                ui.label('KJA_BOARD').classes('brand-name')
                ui.label('PERSONAL WORKSPACE').classes('brand-caption')
        with ui.row().classes('appearance-controls items-center gap-4'):
            ui.select({'light': '라이트', 'dark': '다크'}, value=app_theme,
                      label='화면 테마', on_change=on_app_theme).props('dense outlined')
            ui.select(list(mermaid_themes), value=mermaid_theme,
                      label='Mermaid 테마', on_change=on_mermaid_theme).props('dense outlined')
            collapse = ui.button(icon='unfold_less', on_click=lambda: set_header(True)).props(
                f'flat dense aria-label="헤더 접기" aria-expanded=true aria-controls=c{header.id}'
            ).classes('studio-header-toggle studio-collapse-header').tooltip('헤더 접기')
    with ui.row(wrap=False).classes('studio-navigation-row w-full items-center'):
        with ui.tabs().classes('studio-navigation justify-start') as tabs:
            md_tab = ui.tab('MD 보기', icon='description')
            work_tab = ui.tab('Work', icon='task_alt')
            schedule_tab = ui.tab('일정', icon='calendar_month')
            test_tab = ui.tab('UI_TEST', icon='science')
            pyscript_tab = ui.tab('PyScript', icon='terminal')
            backup_tab = ui.tab('백업', icon='archive')
            code_gen_tab = ui.tab('code_gen', icon='code')
            query_tab = ui.tab('쿼리조회', icon='storage')
            mind_map_tab = ui.tab('마인드맵', icon='account_tree')
            ai_tab = ui.tab('AI Chat', icon='chat')
        expand = ui.button(icon='unfold_more', on_click=lambda: set_header(False)).props(
            f'flat dense aria-label="헤더 펼치기" aria-expanded=false aria-controls=c{header.id}'
        ).classes('studio-header-toggle studio-expand-header').tooltip('헤더 펼치기')
        expand.set_visibility(header_collapsed)
    return tabs, md_tab, work_tab, test_tab, backup_tab, schedule_tab, code_gen_tab, mind_map_tab, query_tab, pyscript_tab, ai_tab


