import os
from pathlib import Path
from dotenv import load_dotenv
from nicegui import ui, run as gui_run, app as nicegui_app
from app.common.database import Database
from app.common.markdown_viewer import MermaidRenderer
from app.common.pipelines import POLL_SECONDS, PipelineMonitor
from app.menu import build_menu
from app.theme import apply_theme
from app.runtime import DEFAULT_PORTABLE_PORT, workspace_root
from app.script_signals import ScriptSignals
from app.script_auto import run_pending_auto
from app.script_receipts import ReceiptImporter
from app.pages import markdown, work, ui_test, backup, schedule, code_gen, mind_map, query, scripts, ai_chat, work_telegram

load_dotenv()

IMAGE_DIR = workspace_root() / 'images'
IMAGE_DIR.mkdir(parents=True, exist_ok=True)
nicegui_app.add_static_files('/images', str(IMAGE_DIR))
BRANDING_DIR = Path(__file__).resolve().parent / 'branding'
nicegui_app.add_static_file(local_file=BRANDING_DIR / 'red-dash.svg', url_path='/assets/red-dash.svg')

db = Database(os.getenv('DASHBOARD_DB_PATH', 'data/dashboard.db'))
pipeline_monitor = None


@ui.page('/')
def index():
    apply_theme()
    handlers = {}
    theme = db.setting('mermaid_theme', 'default')
    tabs, md_tab, work_tab, test_tab, backup_tab, schedule_tab, code_gen_tab, mind_map_tab, query_tab, script_tab, ai_tab = build_menu(
        app_theme=db.setting('app_theme', 'light'),
        mermaid_theme=theme if theme in MermaidRenderer.THEMES else 'default',
        mermaid_themes=MermaidRenderer.THEMES,
        header_collapsed=db.setting('header_collapsed', '0') == '1',
        on_header_collapsed=lambda collapsed: db.set_setting('header_collapsed', '1' if collapsed else '0'),
        on_app_theme=lambda e: handlers['app_theme'](e) if handlers else None,
        on_mermaid_theme=lambda e: handlers['mermaid_theme'](e) if handlers else None,
    )
    request = ui.context.client.request
    local = (os.getenv('DASHBOARD_HOST', '127.0.0.1') in ('127.0.0.1', '::1', 'localhost')
             and request and request.client and request.client.host in ('127.0.0.1', '::1')
             and request.url.hostname in ('127.0.0.1', '::1', 'localhost'))
    open_telegram, close_telegram = work_telegram.render(db) if local else (None, None)
    if close_telegram:
        tabs.on_value_change(lambda event: close_telegram() if event.value != 'Work' else None)
    with ui.tab_panels(tabs, value=md_tab).classes('w-full bg-transparent'):
        with ui.tab_panel(md_tab).classes('p-0'):
            handlers.update(markdown.render(db))
        with ui.tab_panel(work_tab).classes('p-0'):
            work.render(db, pipeline_monitor, local_telegram=bool(local), open_telegram=open_telegram)
        with ui.tab_panel(schedule_tab).classes('p-0'):
            schedule.render(db)
        with ui.tab_panel(test_tab).classes('p-0'):
            load_ui_draft = ui_test.render(db)
        with ui.tab_panel(script_tab).classes('p-0'):
            scripts.render(db, local=bool(local))
        with ui.tab_panel(backup_tab).classes('p-0'):
            backup.render(db)
        with ui.tab_panel(code_gen_tab).classes('p-0'):
            code_gen.render(db, local_tools=bool(local))
        with ui.tab_panel(query_tab).classes('p-0'):
            query.render(db)
        with ui.tab_panel(mind_map_tab).classes('p-0'):
            mind_map.render(db)
        with ui.tab_panel(ai_tab).classes('p-0'):
            def stage_ui_draft(content):
                if not load_ui_draft(content):
                    return False
                tabs.set_value(test_tab)
                return True

            ai_chat.render(db, local=bool(local), stage_scenario=stage_ui_draft)


def run(*, native=False, native_port=DEFAULT_PORTABLE_PORT):
    global pipeline_monitor
    pipeline_monitor = PipelineMonitor(db)

    def start_pipeline_monitor():
        nicegui_app.timer(POLL_SECONDS, pipeline_monitor.poll)
        if os.getenv('DASHBOARD_HOST', '127.0.0.1') in ('127.0.0.1', '::1', 'localhost'):
            signals = ScriptSignals(db)
            importer = ReceiptImporter(signals)

            def import_and_auto_run():
                importer.poll()
                # Only bindings marked auto-run in the management screen run;
                # everything else stays pending for manual review.
                run_pending_auto(signals)

            async def import_script_receipts():
                await gui_run.io_bound(import_and_auto_run)

            nicegui_app.timer(4, import_script_receipts)

    nicegui_app.on_startup(start_pipeline_monitor)
    if native:
        # pywebview otherwise disables mouse selection of ordinary page text.
        nicegui_app.native.window_args['text_select'] = True
        nicegui_app.native.settings['ALLOW_DOWNLOADS'] = True
        nicegui_app.native.start_args['gui'] = 'edgechromium'
        ui.run(title='KJA Dashboard', host='127.0.0.1', port=native_port, native=True,
               window_size=(1350, 870), favicon=BRANDING_DIR / 'red-dash.ico', reload=False)
    else:
        ui.run(title='KJA_BOARD', host=os.getenv('DASHBOARD_HOST', '127.0.0.1'),
               port=int(os.getenv('DASHBOARD_PORT', '8080')), favicon=BRANDING_DIR / 'red-dash.svg', reload=False)


if __name__ == '__main__':
    run()


