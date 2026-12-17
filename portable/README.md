# Dashboard Windows x64 포터블

1. ZIP을 폴더째 풀고 `Dashboard.exe`를 실행합니다. 별도 Python 설치가 필요 없습니다.
2. Microsoft Edge WebView2 Runtime이 설치된 Windows에서 동작합니다. 설치돼 있지 않으면 회사에서 승인한 설치본을 사용하세요. 자동으로 다운로드하거나 설치하지 않습니다.
3. 기존 대시보드를 이어 쓰려면 먼저 기존 앱을 종료하고 `config.toml`의 `workspace_dir`에 기존 프로젝트 폴더를 지정합니다. 그 폴더의 `.env`, `images`, `app/pyscript`와 기본 `data/dashboard.db`를 그대로 사용합니다. `.env`에 `DASHBOARD_DB_PATH`가 있으면 그 DB를 그대로 사용합니다.
4. 데이터 폴더만 따로 지정하려면 `data_dir`을 사용합니다. 별도 `DASHBOARD_DB_PATH`가 없으면 그 위치에서 `dashboard.db`를 읽고, UI Test/백업 실행 기록도 그 폴더에 저장합니다. 설정이 없으면 EXE 옆 `data/`에 저장합니다. 기존 데이터는 복사/이동하지 않습니다.
5. UI Test Chromium은 기존 브라우저 MD에 넣거나 `chromium_exe`를 지정합니다. AI Chat은 기존 연결 설정의 PicoLink 경로를 쓰고, `pico_link_exe`를 지정하면 그 경로를 우선 사용합니다. 두 실행 파일은 이 ZIP에 포함되지 않습니다. Script는 기존 `app/pyscript/`와 새 `app/script/` 스크립트를 열지만 외부 패키지나 별도 DB 드라이버가 필요한 사용자 스크립트는 포터블 환경에서도 의존성을 준비해야 합니다.

업데이트: 앱을 닫은 뒤 `Dashboard.exe`와 `runtime/`을 교체합니다. `config.toml`, `data/`와 기존 프로젝트는 덮어쓰지 않습니다. 기본 템플릿은 `runtime/app/docs/templates/`에 있으므로 수정했다면 업데이트 전에 따로 보관합니다. 시작 로그는 데이터 폴더의 `dashboard-portable.log`에 있습니다. 지원 요청에 첨부하기 전에 업무 주소와 민감 정보를 가리세요.

AI Chat의 질문·답변은 마우스로 원하는 영역을 선택하고 Ctrl+C로 복사할 수 있습니다. 기존 전체 답변 및 코드 복사 버튼도 유지합니다.

포터블은 기본적으로 `http://127.0.0.1:8000`에서 열립니다. 주소를 바꾸려면 `config.toml`에 `port = 8765`처럼 정수로 넣고 앱을 재시작합니다. 포트가 이미 사용 중이면 다른 포트를 자동으로 고르지 않고 안내합니다. 앱이 열린 동안 같은 PC의 브라우저에서도 접속할 수 있습니다.

브라우저 방식(`python -m app.main`)은 기존 소스 설치에서 그대로 실행할 수 있습니다. 포터블 앱의 로컬 서버는 `127.0.0.1`에만 열립니다.

탐색기와 Windows 앱 창, 대시보드 상단 KJA_BOARD에 Red Dash 아이콘을 사용합니다.

Work의 텔레그램 알림은 **PicoLink 0.6.1 이상 EXE**와 Pi 웹 중계가 필요합니다. Dashboard ZIP에 PicoLink는 포함되지 않으며, 포터블 `pico_link_exe` 또는 `DASHBOARD_TELEGRAM_PICO_LINK_EXE`로 연결하세요.

Work 텔레그램 대화창은 별도로 **PicoLink 0.6.3 이상 EXE**와 대화 기록을 활성화한 Pi/Pico가 필요합니다. 기존 파이프라인 알림만 사용한다면 기존의 0.6.1 요구 사항은 변경되지 않습니다.
