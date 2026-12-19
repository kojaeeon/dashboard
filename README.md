# Dashboard

NiceGUI 기반 개인 개발자 대시보드입니다. Python 3.11 이상을 사용합니다.

## 실행

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
# Windows PowerShell: Copy-Item .env.example .env
python -m app.main
```

브라우저에서 http://127.0.0.1:8080 으로 접속합니다.

## Windows x64 포터블

ZIP을 폴더째 풀고 `Dashboard.exe`를 실행합니다. 기존 브라우저 실행은 위와 같습니다.
기존 데이터·Chromium·PicoLink 경로 설정은 [포터블 안내서](portable/README.md)를 참고하세요.
Windows 빌드는 GitHub Actions의 **Dashboard Windows portable**에서 실행됩니다.

## 메뉴

- **MD 보기**: 로컬 폴더의 MD 열기·편집·원본 저장, SQLite 문서 저장·삭제, UTF-8 MD 불러오기(2MB), Mermaid 포함 미리보기. 새로고침하면 마지막으로 연 저장 문서 또는 등록 폴더의 MD를 다시 엽니다.
- **ODT 내보내기**: 편집 중인 Markdown 본문을 다운로드합니다. `#`~`###` 제목에 개요 번호를 적용하고, Mermaid와 삽입 이미지는 문서 안에 그림으로, 코드 블록은 복사 가능한 서식 텍스트로 넣습니다. Base64 이미지와 원본 MD 폴더 안의 상대경로 이미지(PNG·JPEG·GIF·WebP·BMP)를 지원합니다. 웹 이미지는 브라우저에서 다운로드할 수 있는 경우에만 삽입합니다(CORS 허용, 로그인 불필요). 불러올 수 없거나 크기 제한을 넘은 이미지는 본문에 위치를 표시합니다.
- SQLite 문서는 제목에 `[그룹/하위그룹] 문서 제목`을 넣어 저장하면 왼쪽 트리에 정리됩니다. 접두어가 없으면 미분류이며, 같은 문서의 접두어를 바꾸면 새 문서를 만들지 않고 이동합니다. 로컬 폴더는 기존 목록을 유지합니다.
- **새 문서**: MD 보기의 왼쪽 목록에서 `새 문서`를 누르고 오른쪽에서 템플릿, 제목, 저장 그룹(`그룹/하위그룹`, 선택)을 입력합니다. 저장하면 새 SQLite 문서가 생성되고 해당 트리 위치가 열립니다.
- 템플릿은 `app/docs/templates/default.md`, `ui-test.md`, `sql.md`에서 선택할 때마다 UTF-8로 읽습니다. 파일의 프론트매터와 본문을 초안으로 복사하며, `빈 문서`는 파일을 읽지 않습니다. 템플릿을 수정해도 기존 문서는 바뀌지 않습니다. 편집 설치가 아닌 경우 앱이 설치된 위치의 파일을 읽습니다.
- UI Test, 백업, 쿼리조회, 코드 생성에서 같은 저장 문서 트리를 읽기 전용으로 사용합니다. UI Test·백업에서 마지막 저장 문서는 제목 대신 고유 ID로 복원합니다. 파일 편집·이동은 MD 보기에서 합니다.
- MD 화면에 저장 위치를 표시합니다. 등록 폴더에서 연 파일은 원본 MD에 저장하며 UTF-8 BOM과 기존 줄바꿈을 유지합니다. 업로드로 불러온 문서와 기본 문서는 SQLite에 저장합니다. 원본이 외부에서 변경되면 덮어쓰지 않고 다시 열도록 안내합니다.
- Mermaid의 전체화면 아이콘으로 크게 볼 수 있습니다. 확대·축소(10~800%), 100% 초기화, 화면 맞춤은 전체화면 안에서만 제공합니다. 큰 다이어그램은 마우스 왼쪽 버튼으로 잡아 끌어 이동하며, 휠·스크롤바·키보드 스크롤도 사용할 수 있습니다. Ctrl+휠은 확대·축소, Esc 또는 닫기는 문서 복귀입니다.
- **Work**: ADO 파이프라인 감시 목록을 관리하고 단계별 실행 결과, 실패 로그, Windows 알림을 확인합니다.
- **UI_TEST**에서 Markdown 시나리오를 실행합니다. [액션과 속성 가이드](docs/ui-test-actions.md)에서 JavaScript 실행과 전체 액션의 YAML 예시를 볼 수 있습니다.
- **Script**: 신뢰하는 로컬 Python·BAT·CMD·PowerShell 파일을 `app/script/`에 두고 실행할 수 있습니다. 기존 `app/pyscript/`의 Python 파일도 그대로 표시됩니다. Windows 실행 정책은 바꾸지 않습니다.
- **쿼리조회** — DB2 조회 SQL 입력, 최대 9,999행을 한 그리드에 표시, Markdown 표·CSV 클립보드 복사.
- **ADO WIQL**: Work의 접기/펼치기 영역에서 Flat WIQL을 실행하고 공통 AG Grid에 결과를 표시합니다(최대 200건).
- 화면 테마(light/dark)와 Mermaid 테마(default/dark/forest/neutral/base)는 별도로 선택하고 SQLite에 저장합니다. MD 수정 후 '미리보기 갱신'을 누르세요.

## AI Chat (COM)

Pico가 USB로 연결된 Windows PC에서 대시보드를 기본 로컬 주소로 실행합니다.
**AI Chat → 연결 설정**에서 포트와 pico-link.exe 0.5.1 경로를 저장하고 연결을 확인하세요.
기본 EXE 위치는 프로젝트의 tools/pico-link/pico-link.exe입니다. **모델 목록 새로고침**은 Pi를 통해 OpenRouter에 조회하며, 성공한 결과와 갱신 시각만 SQLite에 저장합니다.

질문은 최대 20,000자(4,000자 초과 사용에는 PicoLink 0.5.2 및 업데이트된 Pi 서버·Pico 펌웨어 필요)이며, 초과 입력은 잘리지 않고 전송만 막습니다. 첨부는 Ctrl+V 또는 파일 선택으로 PNG/JPG/WebP 한 장(최대 5 MiB)입니다.
질문 입력란에서 **Enter**를 누르거나 **보내기**를 클릭하면 외부로 전송합니다. **Shift+Enter**는 줄바꿈이며, 한글 조합 중 Enter는 전송하지 않습니다. **중단** 후 입력은 남고 자동 재전송하지 않습니다. 이미 OpenRouter에 도착한 요청은 회수할 수 없습니다. 완료된 질문·답변 원문은 PC의 SQLite에만 보관하며 이미지 파일은 기록하지 않습니다.
**새 대화**를 눌러 주제를 분리하세요. **최근 대화**에는 최근 답변이 저장된 순으로 최대 10개가
표시됩니다. **이전 대화 검색** 팝업에서는 전체 저장 대화의 제목·질문·답변을 부분일치로 검색합니다.
검색 결과는 대화당 한 건으로 최신순에 표시되며, 본문 결과를 누르면 해당 메시지로 이동합니다.
검색어와 미리보기는 PC 내부에서만 처리합니다.
**모델 선택** 팝업에서는 모델명 또는 ID의 일부로 검색할 수 있습니다.
**이전 맥락 포함**이 켜져 있을 때는 다음 질문을 보낼 때만 열린 대화의 최근 질문·답변 텍스트를 붙입니다.
이전 맥락의 UTF-8 JSON이 1,000,000바이트를 넘으면 오래된 질문·답변 쌍부터 제외합니다.
모델 입력 한도에 따라 Pi는 더 적은 맥락을 사용할 수 있습니다. 이전 이미지는 보내지 않고 이번에 첨부한 이미지만 전송합니다. 답변의 Markdown 코드 블록은 문법을 강조하고, 코드만 복사하거나 답변 원문 전체를 복사할 수 있습니다. Mermaid 블록은 기본적으로 원본 코드로 표시되며, 블록의 **렌더**를 누르면 로컬에서 다이어그램으로 전환합니다. **텍스트**로 돌아갈 수 있고, 새 답변과 이전 답변에서 모두 사용할 수 있습니다.
Pi에서 승인된 Wi-Fi 환경, AI 기능을 활성화한 pico-outbox와 새 Pico 펌웨어가 필요합니다. API 키는 Pi에만 둡니다. 파일 전송이 COM 포트를 사용 중이면 AI 요청을 동시에 실행할 수 없습니다.

### AI Chat · 로컬 도구

**AI Chat → 로컬 도구**의 DB CRUD 예시와 문서찾기는 PicoLink나 모델 연결 없이 사용합니다.
`/crud` 또는 `/문서찾기 검색어`를 입력하고 Enter를 눌러도 열립니다. 이 두 도구의 결과는
AI 대화 기록·외부 모델 요청에 포함하지 않습니다. **UI 시나리오 만들기**는 [별도 Pi Toolkit 연결](#ai-chat-로컬-도구-pi-ui-시나리오-만들기)을 사용합니다.

- **DB CRUD 예시**: DB2는 기존 `DASHBOARD_CODEGEN_DB2_CONNECT` 또는
  `DASHBOARD_DB2_CONNECT` 연결 함수를 재사용합니다. 같은 함수가 환경에 따라 다른
  DB에 연결되면 `DASHBOARD_LOCAL_TOOLS_DB2_PROFILE`에 환경별 별칭을 지정해 저장본을 분리하세요.
  SQLite는 `DASHBOARD_LOCAL_TOOLS_SQLITE`에 읽을 파일 경로(절대경로 또는 프로젝트 기준)를
  지정하고 재시작합니다. DB2 카탈로그와 SQLite 스키마 정보만 조회합니다.
  메타 조회 결과는 컬럼명·설명·타입·길이/정밀도·스케일·문자 단위·NOT NULL·PK·기본값·자동 생성 여부를 표로 보여줍니다.
  컬럼명·설명 필터를 쓸 수 있고 컬럼명 복사, 표 복사(TSV), CSV(Excel용 UTF-8 BOM), Markdown을 지원합니다.
  복사·다운로드는 필터와 관계없이 전체 컬럼을 포함하며, DB2 설명은 카탈로그에 등록된 경우에만 표시됩니다.
  이전 저장본의 설명·길이 항목은 새로고침으로 갱신할 수 있습니다. DB2에서는 테이블 및 컬럼 설명을 카탈로그 코멘트에서 읽고, SQLite에서는 설명이 비어 있습니다.
  메타를 한 번 읽으면 로컬에 저장되며 **저장본만**을 켜면 DB에 연결하지 않습니다.
  최신 상태가 필요할 때는 **새로고침**을 누르세요.
  SQL은 탭별로 미리보고 복사만 할 수 있습니다. PK가 없으면 UPDATE/DELETE를 만들지 않습니다.
- **문서찾기**: MD 보기에 저장한 문서와 등록 폴더 바로 아래의 `.md`/`.markdown`만
  검색합니다. 제목·그룹·본문 부분일치와 읽기 전용 미리보기를 제공하고, 한두 글자도 찾을 수
  있습니다. 문서찾기를 열거나 **지금 갱신**을 누르면 바뀐 문서만 색인에 반영합니다.
  본문 색인은 문서당 앞부분 최대 512 KiB 범위를 사용합니다(파일 기준). 등록 폴더는 기본
  **제목만**이며 **본문까지** 또는 **색인 제외**로 바꿀 수 있습니다.
  **색인 비우기**는 검색용 사본만 지웁니다.

색인과 메타 저장본은 대시보드 데이터 폴더의 `local-tools/`에 있으며 ZIP 백업과 SFTP 복사
대상에서 제외됩니다. 문서 본문 색인을 사용할 때는 PC의 디스크 보호 정책을 따르세요.

## Script · 로컬 실행 및 신호 대기함

- Script는 로컬 Dashboard에서만 노출됩니다. Python은 기존과 같이 인자 없는 `run()`을 호출하며 BAT/CMD와 PS1은 Windows에서만 실행됩니다. 실행 출력과 종료 상태는 화면에 표시됩니다.
- Pi 웹 서비스 환경변수 `KJA_TELEGRAM_SCRIPT_ALIASES`에 **공개 작업키**(예: `ods.prepare,daily.report`)를 설정하면 텔레그램 `/list`에 이 작업키만 표시됩니다. `/run ods.prepare`는 실행을 하지 않고 요청을 보냅니다. PC에서 PicoLink 0.6.2 이상 명령 수신 및 `telegram-watch`가 켜져 있으면 Dashboard가 요청을 정해진 로컬 폴더에서 읽어 SQLite에 추가합니다.
- 기본은 **신호 대기함 → 실행 검토**에서 로컬 파일을 선택하고 **확인 후 실행**해야 실행됩니다. 작업키에 파일을 연결해도 다음부터 선택값만 미리 채우며 자동 실행하지 않습니다. 같은 신호는 한 번만 등록되고 파일 경로나 인수는 원격에서 받지 않습니다.
- **신호 대기함 → 관리**에서 작업키별로 **자동실행**을 켤 수 있습니다. 켜진 작업키는 신호가 도착하면 연결된 로컬 파일을 확인 없이 바로 실행하고, 결과는 신호 대기함에 기록됩니다. 대기 중인 신호도 켠 뒤 곧 실행되므로, 켜기 전에 대기함을 확인하세요. 연결을 해제하면 자동실행 설정도 함께 지워집니다.

### Script · 영향도분석 ODS

`app/pyscript/impact_analysis_ods.py`의 `SOURCE_MD`를 사용할 MD의 절대경로로 지정합니다.
기본값은 저장소의 `examples/backup.md`입니다. 기존 백업 MD의 프론트메터에서 설명을 붙일
`source` 아래에 선택 항목인 `description`을 추가하세요.

```yaml
files:
  - source: src/main/java/demo/Hello.java
    description: 인사 메시지 출력 로직 수정
```

**Script → 영향도분석 ODS 생성 → 실행**을 누르면 `app/scenario/template/impact_analysis.ods`에
정의된 영향도분석·상세 시트를 채워 `data/pyscript/`에 저장합니다. 저장 경로는 실행 로그에
표시됩니다. 파일은 MD에 적은 순서대로 출력되며, 구분은 `수정`이고 설명을 생략하면 빈칸입니다.

## 쿼리조회 · 기존 DB2 연결 클래스 연동

기존 클래스가 DB-API 연결을 반환하도록 로컬 어댑터를 추가합니다. 아래 모듈명과
클래스·메서드 이름은 실제 환경에 맞게 바꾸세요.

```python
# local_db2.py
from your_db2_module import Db2Client


def connect():
    return Db2Client().connect()
```

```dotenv
DASHBOARD_DB2_CONNECT=local_db2:connect
```

대시보드를 재시작한 뒤 **쿼리조회 → 조회 실행**을 누릅니다. 연결 함수는 인자 없이
호출되며 조회용 계정으로 새 DB-API 연결을 반환해야 합니다. 대시보드는 조회가 끝나면
커서와 연결을 닫습니다. 어댑터에서 기존 JDBC 드라이버와 연결 설정을 그대로 사용하세요.

한 번에 SELECT, WITH, VALUES 조회문 한 개를 실행할 수 있습니다. 페이징 없이 최대
9,999행을 표시하며 결과가 더 있으면 건수 옆에 표시합니다. **MD 표 복사**와 **CSV 복사**는
컬럼 헤더와 화면에 표시된 행을 복사합니다. 클립보드는 localhost 또는 HTTPS 접속에서
사용할 수 있습니다.

## 공통 구조

```text
app/main.py                    메뉴와 화면
app/common/markdown_viewer.py   MarkdownViewer / MermaidRenderer
app/common/ado_client.py        AdoConfig / AdoClient
app/common/database.py          SQLite 연결·스키마·CRUD
```

`MermaidRenderer`는 NiceGUI에 번들된 Mermaid JS를 래핑합니다. CDN, 별도 JS 서버 없이 동작하며 MD 코드 펜스에서 공통 클래스를 호출합니다. 다이어그램은 strict 보안 모드로 표시합니다.

```python
from app.common.markdown_viewer import MarkdownViewer, MermaidRenderer
MarkdownViewer.render(markdown_text, theme='dark')
MermaidRenderer.render('flowchart TD\n A --> B', theme='forest')
```

ADO 설정은 `.env` 또는 OS 환경변수에서 읽습니다. `ADO_BASE_URL`은 조직 URL 또는 온프레미스 collection URL, `ADO_PROJECT`는 프로젝트명입니다. Server 버전에 맞춰 `ADO_API_VERSION`을 지정하세요. PAT에는 사용하는 조회 API의 읽기 권한이 필요합니다. PAT와 `.env`는 커밋하거나 SQLite에 저장하지 않습니다.

```python
from app.common.ado_client import AdoClient

async def load_work():
    async with AdoClient() as ado:
        result = await ado.query_wiql('SELECT [System.Id] FROM WorkItems')
        return await ado.get_work_items([w['id'] for w in result['workItems']])
```

추가 공통 메서드: `list_repositories()`, `compare_commits(repository, base, target)` (커밋 SHA 비교). 화면에서의 네트워크 호출은 비동기이며 타임아웃과 오류 처리를 공통화합니다.
WIQL과 작업 항목 상세 조회는 `requests`를 `asyncio.to_thread()`로 실행합니다.
두 조회의 URL은 `ADO_BASE_URL + /_apis/wit/...`이며 프로젝트 경로를 자동으로 붙이지 않습니다. `ADO_BASE_URL`에 정상 동작하는 경로를 지정하세요.
이 두 조회는 사내 환경에 맞춰 인증서 검증을 비활성화(`verify=False`)하며 요청 제한시간은 30초입니다.
상세 조회는 200건씩 나누며 `fields`, `asOf`, 설정된 API 버전을 전달합니다.


### Code Gen · 업무 DB / 로컬 저장본

- **AI Chat → 로컬 도구 → DB CRUD 예시 → 메타 보기 → 메타 저장** 또는
  **Code Gen → 업무 DB 연결 → 테이블 선택 → SQLite에 메타 저장**으로 등록합니다.
  기존 자동 조회 캐시와 별개이므로 메타를 보는 것만으로 Code Gen 저장본에 등록되지 않습니다.
- **Code Gen → 로컬 SQLite 저장본**을 고르고 조회하세요. 연결 프로필, DB 종류, 카탈로그,
  스키마로 범위를 좁히고, 테이블명 또는 설명의 일부로 찾을 수 있습니다. 테이블을 고르면
  같은 메타 팝업을 열 수 있습니다. 저장본은 업무 DB에 접속하지 않고 생성에 사용합니다.
- 저장소는 `data/local-tools/catalog.sqlite3`입니다. 원본 연결 ID·별칭·DB 종류·카탈로그·
  스키마·테이블명·설명·컬럼·키·시각을 저장하되 비밀번호나 업무 데이터 행은 저장하지
  않습니다. DB2의 카탈로그는 연결의 `CURRENT SERVER`입니다. 카탈로그가 없는 경우는
  비워 둡니다. 원본 DB 종류에 맞춰 SQL을 만듭니다.
- 여러 DB2 경로가 필요하면 `.env`에
  `DASHBOARD_LOCAL_TOOLS_DB2_PROFILES='{"업무 개발":"dev_db:connect","업무 검증":"qa_db:connect"}'`처럼
  프로필별 읽기 연결 함수를 등록하고 재시작하세요. 기존 단일 연결 설정도 그대로 사용합니다.
- MD 프론트매터의 화면 파일명 `workItem.pgmNm`과 서비스·패키지 입력은 유지됩니다.
  MD의 테이블명은 검색어를 채워 주며, 실제 생성용 메타는 조회 결과에서 선택하세요.
  VO·Mapper XML·Controller는 기존 Jinja 템플릿을 사용합니다. Service는 같은 폴더에
  `service.java.j2`가 있을 때에만 실제 대상에 나타납니다.
- 공통 VO와 서비스 VO는 테이블 필드 선택 또는 `필드이름: Java타입`의 줄별 입력으로
  여러 개를 추가할 수 있습니다. 필요하면 템플릿 폴더에 `extraVo.java.j2`를 두어
  추가 VO 템플릿을 바꿀 수 있습니다. 미리보기와 ZIP에서만 출력하며 프로젝트 파일은
  덮어쓰지 않습니다. 메타 선택과 실제 로컬 템플릿 사용은 이 PC에서만 가능합니다.


### Work 파이프라인 감시

- Work에서 ADO의 `Definition ID`와 표시 이름을 등록하세요. 브랜치를 비워두면 전체를 감시하고, `develop` 또는 `release/*`로 범위를 좁힐 수 있습니다.
- 기존 ADO 설정을 사용하며 PAT에 **Build (Read)** 권한이 필요합니다. Build API는 프로젝트 경로를 붙입니다. Work 파이프라인 감시(실행 목록, 단계, 로그)는 기본적으로 HTTPS 인증서를 검증하지 않으므로 신뢰할 수 있는 사내 ADO에만 연결하세요. `.env`에 `ADO_PIPELINE_VERIFY_TLS=1`을 넣고 재시작하면 검증을 다시 켭니다. 검증을 켜면 Windows 시스템 인증서 저장소 또는 `SSL_CERT_FILE`에 지정한 PEM 번들을 사용합니다. 이 설정은 다른 ADO 기능에는 적용되지 않습니다.
- 대시보드 프로세스가 실행되는 동안 15초마다 결과를 확인합니다. Work 탭을 닫아도 감시는 계속됩니다. **웹페이지 열기**는 등록한 URL 또는 ADO 파이프라인을 새 탭에 엽니다.
- Windows 사용자 세션에서 대시보드를 실행하면 `hotkeys.exe notify`로 알림을 띄웁니다. 실행 파일이 PATH에 없으면 `DASHBOARD_HOTKEYS_EXE`에 절대 경로를 지정하세요. 새 완료 건에 대해 선택한 결과만 알리고, 알림 이력을 SQLite에 저장합니다.

#### 텔레그램 알림 (Windows 로컬)

1. Pi 웹에서 PL5 텔레그램 중계를 연결·활성화합니다. Dashboard에는 봇 토큰이나 채팅 ID를 입력하지 않습니다. 기존 Pi·Pico PL5를 그대로 쓰지만 Windows의 **PicoLink 0.6.1 이상 EXE**가 필요합니다.
2. PicoLink EXE는 `DASHBOARD_TELEGRAM_PICO_LINK_EXE` 환경변수로 절대 경로를 지정할 수 있습니다. 없으면 포터블 `pico_link_exe`, AI Chat의 EXE 경로, `tools/pico-link/pico-link.exe` 순으로 확인합니다. 이 기능은 Java JAR에 연결되지 않습니다.
3. **Work → 파이프라인 모니터 → 알림 설정**에서 데이터 COM을 저장한 뒤, **테스트 발송**으로 고정 테스트 문구가 도착하는지 확인하세요. Windows에서 PicoLink 명령 수신이나 `telegram-watch`는 켤 필요가 없습니다.
4. 외부로 보낼 권한이 있는 표시 이름·감시 대상만 선택하고 **자동 발송**을 켜세요. 기본 OFF, 기본 알림 조건은 실패입니다. 메시지는 등록한 이름·실행 시작 시각(KST)·상태만 넣고, 브랜치·링크·실행 번호·로그·PAT는 포함하지 않습니다. 시작 시각이 없으면 `미확인`으로 표시합니다.

선택한 채널에서만 새 완료 건을 알리고, 동일 빌드는 반복 발송하지 않습니다. 설정 변경은 기존 대기 건을 취소하며 켜기 전에 종료된 빌드는 소급 발송하지 않습니다. 최근 텔레그램 알림의 **Pi 접수**는 큐 등록이며 텔레그램 최종 도착을 뜻하지 않습니다. COM 사용 중 또는 타임아웃 등 접수 미확인은 자동 재발송하지 않습니다. 기존 Windows 알림과 일시정지 기능은 그대로입니다.

#### Work 텔레그램 대화창

- Windows 로컬 Dashboard에서 **Work → 텔레그램 열기**를 누르면 오른쪽 대화창이 열립니다. 처음 열 때와 **새로고침**을 누를 때만 연결된 1:1 봇의 최근 100건을 읽습니다. 닫거나 다른 탭으로 가면 진행 중인 조회도 중단합니다.
- Pi 웹 서비스에 `KJA_TELEGRAM_CHAT_HISTORY=1`을 추가하고 텔레그램 중계를 켭니다. 기능을 켠 뒤 Pi가 받은 일반 텍스트와 대화창에서 직접 보낸 메시지만 기록합니다. 과거 Telegram 대화, 명령, 파일·이미지, 파이프라인 자동 알림은 이 목록에 포함되지 않습니다. 최대 100건을 Pi에 보관하며 Dashboard DB에는 본문을 저장하지 않습니다.
- **PicoLink 0.6.3 Windows EXE**와 `PL5 CHAT`을 지원하는 Pico의 `usb_outbox.py`가 필요합니다. 기존 파일·AI 설정, 데이터 COM과 Python/Java AI Chat은 그대로 사용할 수 있습니다. 대화창은 Work 알림 설정의 저장된 COM을 우선 사용하며, 없으면 AI Chat 연결 설정의 COM을 사용합니다. EXE 경로 우선순위도 Work 텔레그램 알림과 같습니다. PC 명령 수신을 켜거나 감시 CLI를 실행할 필요는 없습니다.
- **보내기**를 누른 텍스트만 전송합니다. `Pi 접수`는 전송 대기열 등록이며 최종 도착과 다릅니다. 새로고침에서 발송 상태를 확인하세요. 접수 여부가 불확실할 때 자동 재전송하지 않습니다. Windows 네트워크나 봇 토큰을 Dashboard에 추가할 필요는 없습니다.

SQLite 기본 경로는 `data/dashboard.db`이며 문서 본문, 파이프라인 감시 설정과 이력, 전역 테마 설정을 저장합니다. 재시작해도 유지됩니다. 단일 사용자용이며 인증은 포함하지 않습니다. 기본 바인딩은 로컬(127.0.0.1)입니다. 다른 PC 접속이 필요하면 인증 프록시 등 접근 제어를 구성한 뒤 바인딩을 변경하세요. 백업은 앱 종료 후 DB 파일을 복사하세요.

## 폐쇄망 설치

인터넷 연결 환경에서 대상 OS/Python과 같은 환경으로 wheel을 준비합니다.

```bash
pip download . -d wheels
# 대상 PC에서 소스 폴더와 wheels를 함께 복사한 후
pip install --no-index --find-links=wheels .
```

## 검증

```bash
pytest -q
```

ADO는 MockTransport로 테스트하며 실제 사내 ADO 연결은 `.env` 구성 후 검증해야 합니다.


## UI_TEST · 프론트메터 기반 테스트

메뉴별 화면은 `app/pages/markdown.py`, `app/pages/work.py`, `app/pages/ui_test.py`에 있습니다.
`app/menu.py`는 메뉴 구성을, `app/main.py`는 화면 연결을 담당합니다.

최초 설치 때 Chromium을 준비합니다. 이후 실행에는 CDN이나 인터넷 패키지 다운로드가 필요하지 않습니다.
대상 웹사이트 자체의 네트워크 접근은 별개입니다.

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

UI_TEST의 **SQLite 저장 문서**에서 그룹 트리의 문서를 선택합니다. 등록 폴더의 MD나 기본 예시는 별도의 **시나리오 선택**에서 고릅니다.
MD를 직접 업로드할 수도 있습니다. 시나리오 문서 미리보기에는 프론트매터의 `browser`, 시작 URL 후보, `step`을 읽기 전용으로 표시합니다.
문서를 불러온 뒤 **단계 확인 → 테스트 실행**을 누르세요.
실행 전 시작 URL과 브라우저 표시 여부를 변경할 수 있습니다.
`dev_url`, `test_url`처럼 `_url`로 끝나는 주소를 시나리오 MD의 `browser` 아래 또는 프론트매터 최상위에 추가하면 **시작 URL 선택**에 표시됩니다.
마지막으로 불러온 브라우저 MD 설정은 SQLite에 저장되어 새로고침 후 복원됩니다. 브라우저 MD 선택을 지우면 시나리오의 `browser` 설정을 사용합니다.

기본 예시는 `examples/ui-test-smoke.md`입니다. 기존 `workItem` / `step` 형식을 사용합니다.

```yaml
---
workItem:
  serviceNm: 고객 조회
browser:
  base_url: http://127.0.0.1:8080
  dev_url: https://dev.example.test/app/
  test_url: https://qa.example.test/app/
  timeout: 10000
  headless: false
step:
  - action: menu
    role: tab
    name: Work
  - action: assert_visible
    role: button
    name: 작업 추가
  - action: screenshot
---
```

지원 동작과 요소 찾기 규칙은 예시 MD 본문에 설명되어 있습니다.
`text`는 입력, `menu`는 클릭의 별칭입니다. 실행 가능한 동작만 허용하며 임의 Python/JS 실행은 지원하지 않습니다.
명시적인 selector/id/attr/syscode/role을 먼저 사용하고, 그렇지 않으면 label/텍스트로 찾습니다.
보이는 대상이 여러 개면 정확한 selector 또는 `nth`를 지정하세요.

공통 클래스 `app/common/ui_accelerator.py::PlaywrightAccelerator`가 페이지와 프레임 조작을 담당합니다.
`app/testing/scenario.py`는 프론트메터 검증, `runner.py`는 실행 프로세스 관리,
`worker.py`는 순서대로 실행·중지·캡처·추적을 담당합니다. Windows에서도 대시보드 이벤트 루프와 독립적으로 동작합니다.

결과는 `data/ui_tests/<실행 ID>/`에 보관합니다.
`result.json`에 단계 결과, 실패 이유, 소요 시간, 요소 찾기 방식이 기록됩니다.
실패하면 후속 단계를 건너뛰고 `failure.png`를 남깁니다.
성공 시 `final.png`, screenshot 단계에는 별도 PNG를 남기며 `trace.zip`도 저장합니다. 단계·성공·실패 스크린샷의 상단에는 캡처 당시 보고 있는 탭(팝업 포함)의 주소를 표시합니다. URL의 사용자 인증 정보와 알려진 토큰 파라미터는 가리며, 페이지 본문은 변경하지 않습니다.
화면에서 결과 파일을 다운로드할 수 있고 중지 버튼은 실행 브라우저를 정리합니다.

```powershell
# UI 없이 같은 공통 엔진으로 실행
.\.venv\Scripts\python.exe -m app.testing.worker --scenario examples/ui-test-smoke.md --output data/ui_tests/manual --headless
# 로컬 추적 보기
.\.venv\Scripts\python.exe -m playwright show-trace data/ui_tests/manual/trace.zip
```

폐쇄망 배포 시에는 wheel뿐 아니라 같은 OS용 Playwright 브라우저 캐시도 함께 준비해야 합니다.


## 백업 · 프로젝트별 프론트메터

화면은 `app/pages/backup.py`, 공통 엔진은 `app/backup/`에 있습니다.
설정 예시는 `examples/backup.md`를 확인하세요.
새로고침하면 마지막으로 불러온 SQLite 저장 문서 또는 등록 폴더의 백업 MD와 문서의 기준 폴더를 복원합니다.

1. MD를 선택하거나 불러오고 **설정 기준 폴더**를 확인합니다.
2. 프론트메터 수정 후 **설정 적용**을 누릅니다.
3. 프로젝트 전체·지정 파일·유형별 전체 중 백업 범위를 선택합니다.
4. **계획 만들기**에서 파일 목록, 크기, SHA256과 백업 폴더를 확인합니다.
5. **ZIP 백업 실행**을 누르고 백업 ZIP과 실행 결과 JSON을 받습니다.

모든 범위에서 프로젝트 상대 경로를 유지합니다. 지정 파일은 `files.source`,
유형별은 선택한 `rules`의 root/include/exclude로 파일을 수집합니다.
기존 MD의 `deploy` 및 target 설정은 무시하므로 문서를 그대로 불러와 백업할 수 있습니다.
**FTP COPY** 버튼은 프론트메터의 `sftp` 접속 정보로 연결하여
`files.source`를 `files.target` 원격 경로에 복사합니다. 백업 범위와 관계없이 지정 파일만 전송하며
원격 상위 폴더를 자동 생성하고 기존 파일은 덮어씁니다. 오류 시 후속 파일 전송을 중단합니다.
비밀번호·개인 키 인증과 known_hosts 검증을 지원합니다. 설정 예시는 `examples/backup.md` 본문을 참고하세요.

각 실행은 한국 시간 기준 `title_YYYYMMDD_HHMMSS_ffffff.zip`을 생성하며 기존 ZIP을 덮어쓰지 않습니다.
계획 이후 원본이 바뀌면 실패한 ZIP을 삭제하므로 계획을 다시 만들어야 합니다.
백업 폴더와 실행 결과 폴더는 수집에서 제외하며 프로젝트 밖으로 연결되는 링크는 수집하지 않습니다.
완료·실패 결과는 `data/backup_runs/<실행 ID>/result.json`에 저장됩니다.

## 공통 그리드 · WIQL 결과

`app/common/grid.py`의 `GridColumn`, `CommonGrid`를 여러 화면에서 재사용합니다.
데이터 조회는 호출하는 화면이 담당하며, 공통 그리드는 표시와 사용자 조작을 담당합니다.

```python
from app.common.grid import CommonGrid, GridColumn

grid = CommonGrid(
    grid_id='tasks',
    columns=[
        GridColumn('id', 'ID', width=100, type='number'),
        GridColumn('title', '제목', width=400),
    ],
    selection='multiple',  # 또는 single
    on_row_double_click=lambda row: print(row),
)
grid.set_rows([{'id': 1, 'title': '정기점검 화면 개발'}])
selected = await grid.get_selected_rows()  # async 이벤트 함수 안에서 호출
```

- 정렬, 컬럼별 필터, 결과 내 검색, 페이지 이동, 컬럼 이동·너비 조절을 지원합니다.
- 체크박스 행 선택, 선택 건수, 선택 해제, 필터 초기화, CSV 다운로드를 제공합니다.
- CSV는 현재 필터·정렬을 반영한 전체 페이지를 내보냅니다. 선택한 행만 내보내는 방식은 아닙니다.
- CSV의 수식으로 해석될 수 있는 문자열 앞에는 작은따옴표를 붙입니다.
- `on_row_click`, `on_row_double_click` 콜백에는 행 데이터 dict를 전달합니다. 비동기 콜백도 지원합니다.
- `set_columns(columns)`는 컬럼을 교체하고 기존 데이터를 지웁니다. 이어서 `set_rows(rows)`를 호출하세요.
- `clear()`는 행만 지웁니다. 편집과 SQLite 컬럼 설정 저장은 포함하지 않습니다.

WIQL 화면은 응답의 `columns`에서 `referenceName`, `name`과 순서를 읽습니다.
`SELECT`에 사용자 정의 필드를 추가하면 해당 컬럼도 표시합니다.
기본은 접힌 상태이며 헤더 클릭으로 입력창과 결과를 펼칩니다. 실행 버튼은 펼친 영역 오른쪽 위에 있습니다.
상세 조회는 `GET wit/workitems?ids=...`를 사용합니다. 선택 필드와 WIQL 응답의 `asOf`를 전달하고, WIQL의 ID 순서로 행을 배치합니다.
사용자 객체는 표시명으로, 설명·인수 조건·재현 단계 HTML은 일반 텍스트로 표시합니다.
행을 더블클릭하면 조회한 컬럼의 상세 내용이 열립니다.
Flat 쿼리만 지원하며, 최대 200건 표시 제한과 환경변수 기반 ADO 설정은 유지합니다.


## 일정

`일정` 메뉴에서 월·주·일 달력을 볼 수 있습니다.

- 날짜 클릭 또는 **일정 추가**: 제목, 분류, 날짜/시간, 종일 여부, 메모 등록
- 일정 클릭: 수정 및 확인 후 삭제
- 드래그 이동 및 크기 조절: 변경된 시작·종료 시간을 SQLite에 저장
- 업무·개인·회의·마감 분류별 색상, 현재 조회 기간의 일정 목록
- **새로고침**: 다른 브라우저에서 변경한 일정 다시 조회

시간은 브라우저·서버의 시간대와 무관하게 `Asia/Seoul` 기준입니다.
종일 일정의 입력 종료일은 마지막 일정일이며, DB/FullCalendar 이벤트의
`end`는 그 다음 날짜(포함하지 않는 경계)입니다. 예: 11월 9일 하루 일정은
`start=2026-11-09`, `end=2026-11-10`으로 저장됩니다.

기존 `DASHBOARD_DB_PATH` DB에 `schedule_events` 테이블을 자동 생성합니다.
일정은 이 대시보드 DB를 사용하는 사용자끼리 공유됩니다.
FullCalendar Standard 6.1.19와 Luxon은 로컬에 포함되므로 일정표를 위해
CDN 연결이나 npm 설치를 할 필요가 없습니다. 기본 CRUD에는 추가 Python
의존성도 필요 없습니다. 반복 일정·외부 캘린더 동기화·알림은 포함하지 않습니다.

공통 캘린더는 `app/common/calendar.py` / `calendar.js`, 데이터 처리는
`app/scheduling/repository.py` / `service.py`, 화면은 `app/pages/schedule.py`에 있습니다.

### 마인드맵

마인드맵 메뉴에서 노드·관계·사용자 정의 유형을 편집하고 SQLite에 저장합니다. 전체화면, 확대·축소, 마우스 이동과 DOT·Mermaid·JSON 가져오기/내보내기를 지원합니다. 변환 범위와 단축키는 [마인드맵 안내](docs/mindmap-design.md)를 참고하세요.


### AI Chat 로컬 도구: Pi UI 시나리오 만들기

1. Pi Toolkit을 설치하고 Pi 자체 기본 모델을 연결하세요. **AI Chat → 로컬 도구 → UI 시나리오 만들기**에서 Windows 단독 실행 파일 **pi.exe**의 전체 경로를 저장할 수 있습니다. 비우면 환경 변수 **DASHBOARD_PI_EXE** 또는 PATH에서 찾습니다. PicoLink/OpenRouter 연결 설정과 별도입니다.
2. 테스트 목적과 테스트 시작 URL을 입력하고 **화면 요소 확인**을 누릅니다. 기존 UI_TEST 브라우저 MD의 엔진·실행 파일 설정으로 새 브라우저를 열어 확인 가능한 역할과 이름만 읽습니다. 이 단계에서는 모델을 호출하거나 클릭·입력·로그인하지 않습니다. 리다이렉트 없이 바로 열리는 테스트 URL을 사용하세요. 따라서 첫 화면에서 아직 보이지 않는 후속 조작은 초안의 확인 사항으로 남습니다. 목적이나 통과 기준이 모호하면 Pi가 보충 질문을 표시하며 시나리오를 임의로 불러오지 않습니다.
3. 목록을 검토하고 **Pi로 초안 생성**을 누릅니다. 입력한 목적과 확인한 역할·이름만 기존 Pi 기본 모델에 넘깁니다. URL·스크린샷·입력값·대화 이력은 넘기지 않습니다. 외부 모델을 쓴다면 역할·이름도 외부로 전송되므로 승인된 테스트 화면만 사용하세요. `/시나리오 목적`은 입력창을 열 뿐 생성하거나 접속하지 않습니다.
4. **MD 다운로드** 또는 **UI_TEST에 불러오기**를 선택하세요. 생성된 단계는 기존 형식으로 검증하고, JavaScript나 임의 URL 이동은 초안에서 허용하지 않습니다. 불러오기만으로는 테스트가 실행되지 않습니다. 실제 검증·반복 실행은 기존 UI_TEST의 시작 URL과 단계를 확인한 뒤 **테스트 실행**을 누릅니다.

[Pi RPC 문서](https://docs.pi.dev/latest/rpc) 기준의 최신 Pi CLI가 필요합니다. 시나리오 생성에는 셸·파일 편집·MCP·컴퓨터 유즈를 쓰지 않으며, Pi 세션 및 AI Chat 이력에 초안을 자동 저장하지 않습니다.
