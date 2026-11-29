# Python으로 ODS 템플릿에 내용과 스크린샷 넣기

미리 만든 `template.ods`를 읽고, JSON으로 정의한 텍스트와 스크린샷을 정해진 위치에 넣어 **별도의 `output/report.ods`**로 저장하는 예제입니다. 대시보드 서버를 실행할 필요 없이 독립적으로 사용할 수 있습니다.

## 1. 파일 구성

| 파일 | 역할 |
| --- | --- |
| `ods_report.py` | 템플릿 읽기, 마커 검증, 내용 치환, 이미지 내장, 결과 저장 |
| `create_demo.py` | 예제 입력 파일을 다시 만드는 파이썬 코드 |
| `template.ods` | 서식과 병합, 입력 위치가 정의된 예시 템플릿 |
| `report_data.json` | 넣을 내용, 이미지 경로, 이미지의 최대 크기 |
| `sample_screenshot.png` | 예제 코드로 만든 가상 테스트 결과 화면 |
| `output/report.ods` | 제공된 입력으로 실제 생성한 완성 예시 |
| `requirements.txt` | 이 예제에 필요한 패키지 |
| `test_ods_report.py` | 저장 결과와 이미지 내장, 오류 처리 검증 |

샘플 이미지와 성공 3건이라는 내용은 사용 방법을 보여주는 **가상 데이터**입니다. 실제 프로젝트의 테스트 결과나 실제 화면 캡처가 아닙니다.

## 2. 설치와 첫 실행

프로젝트 루트에서 PowerShell로 실행합니다. Python 3.11 이상을 권장합니다.

```powershell
Set-Location C:\kkk\Personal_Projects\dashboard

# 이 프로젝트의 기존 가상환경 사용
.\.venv\Scripts\python.exe -m pip install -r examples\ods_template\requirements.txt

# 제공된 완성 예시와 다른 이름으로 새 ODS 생성
.\.venv\Scripts\python.exe examples\ods_template\ods_report.py --output examples\ods_template\output\my_report.ods
```

이 예제 전용 패키지는 프로젝트의 `pyproject.toml` 대신 별도 `requirements.txt`로 관리합니다. 기존 가상환경이 없는 환경에서는 `python -m venv .venv`로 먼저 만드세요.

인자를 생략하면 스크립트가 있는 폴더의 `template.ods`, `report_data.json`을 읽고 `output/report.ods`로 저장합니다. 이미 제공된 결과 파일이 있으므로 같은 이름으로 다시 만들 때는 다음처럼 명시합니다.

```powershell
.\.venv\Scripts\python.exe examples\ods_template\ods_report.py --overwrite
```

실행 시 LibreOffice를 띄우거나 클립보드를 조작하지 않습니다. 생성된 ODS를 열어 확인할 때는 LibreOffice Calc 등 ODS를 지원하는 프로그램을 사용하세요.

## 3. 넣을 내용 정의하기

`report_data.json`의 `fields`를 수정합니다. 키는 템플릿 마커의 이름이며, 값은 모두 문자열입니다.

```json
{
  "fields": {
    "TITLE": "배포 확인 보고서",
    "PROJECT": "dashboard",
    "AUTHOR": "김담당",
    "REPORT_DATE": "2026-11-29",
    "RESULT": "로그인 및 조회 기능 확인 완료",
    "SUMMARY": "1. 로그인 페이지 접속\n2. 조회 버튼 클릭\n3. 결과 목록 확인",
    "NOTES": "테스트 환경에서 수행했습니다."
  },
  "images": {
    "SCREENSHOT": {
      "path": "screenshots/search_result.png",
      "max_width_cm": 17.6,
      "max_height_cm": 8.2
    }
  }
}
```

- JSON 문자열 안에서 `\n`은 셀 안의 줄바꿈입니다. 실제 줄바꿈은 각 ODF 문단으로 저장됩니다.
- JSON은 UTF-8로 저장합니다. Windows 편집기의 UTF-8 BOM도 읽을 수 있습니다.
- 이미지의 상대 경로는 **JSON 파일이 있는 폴더**를 기준으로 해석합니다. 실행한 터미널의 폴더 기준이 아닙니다.
- Windows 절대 경로도 가능합니다. JSON에서는 `"C:/captures/result.png"`처럼 `/`를 쓰거나 `"C:\\captures\\result.png"`처럼 역슬래시를 두 번 적습니다.
- PNG, JPEG 등 Pillow가 읽을 수 있는 이미지를 PNG로 변환해서 넣습니다. EXIF 회전 정보도 반영합니다.
- `max_width_cm`, `max_height_cm`는 이미지가 들어갈 상자의 최대 크기이며, 단위는 cm입니다. 생략하면 각각 17.6, 8.2입니다.
- 원본 가로세로 비율을 유지하며 두 제한을 모두 만족하도록 맞춥니다. 작은 이미지도 상자에 맞게 확대될 수 있고, 원본 픽셀을 늘리지는 않습니다.
- `REPORT_DATE`를 포함한 이 예제의 모든 필드는 보고서용 텍스트입니다. 날짜/숫자 계산이나 수식 입력 기능은 구현하지 않았습니다.

## 4. 템플릿이 입력 위치를 정의하는 방법

LibreOffice Calc에서 `template.ods`를 열면 입력용 셀에 다음과 같은 마커가 있습니다.

| 템플릿 위치 | 마커 | 설정 |
| --- | --- | --- |
| A2:H2 | `{{TITLE}}` | `fields.TITLE` |
| C4:H4 | `{{PROJECT}}` | `fields.PROJECT` |
| C5:H5 | `{{AUTHOR}}` | `fields.AUTHOR` |
| C6:H6 | `{{REPORT_DATE}}` | `fields.REPORT_DATE` |
| C7:H7 | `{{RESULT}}` | `fields.RESULT` |
| A10:H10 | `{{SUMMARY}}` | `fields.SUMMARY` |
| A13:H13 | `{{SCREENSHOT}}` | `images.SCREENSHOT` |
| A16:H16 | `{{NOTES}}` | `fields.NOTES` |

표의 범위는 가로로 병합된 셀입니다. 마커는 병합 영역의 왼쪽 위 셀에 들어갑니다. 코드는 A2 같은 좌표 대신 마커를 찾아 처리하므로 행을 추가하거나 셀을 옮겨도 이름이 유지되면 입력 위치를 찾습니다.

직접 만든 ODS도 다음 규칙을 지키면 사용할 수 있습니다.

1. 셀 전체에 `{{NAME}}`만 넣습니다. `제목: {{TITLE}}`처럼 고정 문장과 섞지 말고, 제목 라벨과 입력 셀을 나눠주세요.
2. 이름은 영문 대문자로 시작하며, 대문자/숫자/밑줄만 사용합니다. 예: `{{SCREENSHOT_2}}`.
3. 마커 이름은 파일 전체에서 유일해야 합니다. 같은 문구를 두 곳에 넣으려면 서로 다른 키 두 개를 정의하세요.
4. 모든 마커에 대응하는 JSON 항목을 준비합니다. 오타, 누락, 불필요한 항목은 오류로 알려줍니다.
5. 이미지가 들어갈 셀의 가로 병합과 행 높이를 충분히 확보합니다. 예시는 A13:H13의 행 높이 8.7cm에 이미지를 최대 높이 8.2cm로 넣습니다.
6. 이미지가 두 장이면 다른 셀에 `{{SCREENSHOT_2}}`를 추가하고 JSON의 `images`에도 같은 이름의 설정을 추가합니다. 페이지와 인쇄 영역은 Calc에서 함께 조정하세요.

일반 텍스트와 표 서식, 셀 스타일, 가로 병합을 유지하면서 마커 셀의 내용을 교체합니다. 마커가 `text:span` 여러 개로 나뉘어 저장되어도 인식합니다. 교체할 때 셀 안의 기존 마커 문단을 새 문단으로 만들므로 **마커 글자 일부에 적용한 인라인 서식은 이어받지 않습니다.** 셀 스타일과 첫 문단 스타일을 사용하세요.

Calc의 반복 행/반복 셀 속성으로 압축된 위치에 마커가 있으면 오류로 중단합니다. 해당 마커를 개별 셀로 만들어야 합니다. 암호화된 파일, 매크로, 외부 링크, 복잡한 차트 같은 기능을 포함한 임의의 ODS가 완전히 보존된다고 보장하지 않으며, 그런 파일은 별도 호환성 확인이 필요합니다.

## 5. 파이썬 코드가 실제로 하는 일

### ① 템플릿과 설정 읽기

`generate_report()`가 경로를 절대 경로로 정리하고 JSON을 읽은 후 `odf.opendocument.load()`로 기존 ODS를 엽니다. 원본 템플릿 경로를 출력 경로로 지정하면 거부합니다.

ODS는 여러 XML 파일과 이미지가 들어 있는 ZIP 패키지입니다. `odfpy`를 사용하면 ZIP/XML을 직접 조립하지 않고 셀과 그림 요소를 다룰 수 있습니다.

### ② 마커 찾기 및 입력 검증

`marker_cells()`가 스프레드시트의 셀을 훑으며 셀의 전체 문자열이 `{{NAME}}`인지 검사합니다. 마커와 JSON 키가 정확히 대응하는지, 중복이 있는지 검사합니다. 이미지도 모두 먼저 열어 잘못된 경로나 크기를 저장 전에 확인합니다.

### ③ 정의한 텍스트 넣기

`set_cell_text()`가 마커 문단을 지우고 JSON 문자열을 새 문단으로 넣습니다. 셀의 스타일과 병합 속성은 유지합니다. `&`, `<` 등의 문자는 XML 라이브러리가 이스케이프하며, 연속 공백과 탭은 `teletype.addTextToElement()`로 저장합니다. `=SUM(...)` 같은 문자열을 넣어도 수식이 아니라 텍스트로 기록합니다.

### ④ 스크린샷 넣기

`prepare_image()`가 이미지의 픽셀 크기를 읽고 아래 비율로 표시 크기를 계산합니다.

```python
scale = min(max_width_cm / width_px, max_height_cm / height_px)
width_cm = width_px * scale
height_cm = height_px * scale
```

이후 `document.addPictureFromString()`으로 PNG를 ODS 내부에 추가합니다. `draw:frame`에 표시 크기를 지정하고, 내부 이미지 경로를 참조하는 `draw:image`를 넣은 뒤 마커 셀의 자식으로 추가합니다. 이미지가 외부 파일 링크가 아닌 ODS 내부의 `Pictures/...`에 들어가므로 **원본 이미지를 삭제해도 생성된 ODS의 그림은 남습니다.**

이 과정은 파일 기반 이미지 삽입입니다. 클립보드 붙여넣기나 자동 화면 캡처는 하지 않습니다. 실제 스크린샷을 준비한 다음 JSON에 파일 경로를 넣으면 됩니다.

### ⑤ 새로운 ODS로 저장

출력 폴더를 만들고 같은 폴더의 임시 ODS에 먼저 저장합니다. 저장이 완료되면 최종 경로로 옮깁니다. `--overwrite`가 없으면 기존 결과를 덮어쓰지 않습니다. 이미지 읽기 등에 실패하면 기존 결과를 유지하고 임시 파일은 정리합니다.

## 6. 다른 경로와 기존 코드에서 실행하기

```powershell
.\.venv\Scripts\python.exe examples\ods_template\ods_report.py `
  --template "C:\reports\templates\inspection.ods" `
  --data "C:\reports\inputs\inspection.json" `
  --output "C:\reports\outputs\inspection_done.ods"
```

명령행의 상대 경로 인자는 현재 작업 폴더 기준입니다. 이미지 상대 경로의 기준은 앞서 설명한 대로 JSON 폴더입니다.

저장소 루트에서 파이썬 함수로 직접 호출할 수도 있습니다.

```python
from pathlib import Path
from examples.ods_template.ods_report import generate_report

result = generate_report(
    template=Path("examples/ods_template/template.ods"),
    config=Path("examples/ods_template/report_data.json"),
    output=Path("examples/ods_template/output/from_python.ods"),
)
print(result)
```

이미 존재하는 결과를 교체하려면 함수에 `overwrite=True`를 전달합니다.

## 7. 샘플 재생성과 검증

```powershell
# 주의: 직접 수정한 샘플 템플릿, JSON, PNG도 기본 예제로 되돌립니다.
.\.venv\Scripts\python.exe examples\ods_template\create_demo.py --force

# 완성 예시 다시 생성
.\.venv\Scripts\python.exe examples\ods_template\ods_report.py --overwrite

# 임시 폴더에서 자동 검증. 제공된 입력/출력 파일은 수정하지 않습니다.
.\.venv\Scripts\python.exe -m unittest discover -s examples\ods_template -v
```

검증 항목은 한글/줄바꿈/특수문자, 셀 스타일과 병합 유지, 템플릿 원본 유지, 이미지 종횡비, ZIP 무결성, 내부 PNG와 manifest 등록, 이미지 원본 삭제 후 결과 읽기, 기존 결과 보호, 누락/오타/중복 마커, 분할된 마커 및 주변 수식 보존, 잘못된 이미지 크기입니다.

생성/재읽기와 패키지 구조 검증은 자동으로 수행할 수 있습니다. 실제 Calc의 화면 표시와 인쇄는 설치된 프로그램에서 최종 확인하세요. 이 예제를 만든 환경에는 LibreOffice가 없어 Calc 렌더링과 인쇄 결과까지 검증하지는 않았습니다. 문장이 길어지면 행 높이와 인쇄 영역을 조절해야 하며, 코드는 내용 길이에 따라 레이아웃을 자동 확장하지 않습니다.

## 참고 문서

- [odfpy 공식 저장소와 문서](https://github.com/eea/odfpy): ODF 파일 읽기/쓰기와 draw/table 요소 API.
- [Pillow Image 공식 문서](https://pillow.readthedocs.io/en/stable/reference/Image.html): 이미지 열기, 크기 읽기, PNG 저장 API.
