"""Application navigation and appearance controls."""
from nicegui import ui


def build_menu(*, app_theme, mermaid_theme, mermaid_themes,
               on_app_theme, on_mermaid_theme):
    with ui.header().classes('studio-header'):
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
    with ui.tabs().classes('studio-navigation w-full justify-start') as tabs:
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
    return tabs, md_tab, work_tab, test_tab, backup_tab, schedule_tab, code_gen_tab, mind_map_tab, query_tab, pyscript_tab, ai_tab


