# PicoLink 수신 전용 Python 예제 (Windows)

Pi Outbox에 등록된 파일의 목록을 읽거나 파일 하나를 지정한 경로에 내려받습니다. PicoLink EXE/JAR 없이 기존 PL3와 Pico의 USB 데이터 COM을 씁니다. 별도 Python 3.9+ 및 `pyserial`이 필요합니다. 업로드·삭제·수신 파일 실행 기능은 없습니다.

## 1. ASCII 텍스트를 Python 파일로 변환

`picolink-receive.hex.txt`는 Python 소스의 각 ASCII 바이트를 16진수 두 자리로 적은 텍스트입니다. 같은 폴더에서 다음 명령을 실행하면 `picolink_receive.py`가 생깁니다. 변환은 기존 파일을 덮어쓰지 않고 생성한 코드를 자동 실행하지도 않습니다. 생성된 소스는 실행 전에 열어볼 수 있습니다.

```powershell
py -c "from pathlib import Path; data=bytes.fromhex(Path('picolink-receive.hex.txt').read_text(encoding='ascii')); data.decode('ascii'); Path('picolink_receive.py').open('xb').write(data)"
```

## 2. 목록 조회와 수신

다른 프로그램이 데이터 COM을 사용 중이라면 먼저 닫으세요. `COM4`와 파일 ID는 실제 값으로 바꾸세요.

```powershell
py picolink_receive.py COM4 list
py picolink_receive.py COM4 receive F0123456789AB -o ".\test.bin"
```

수신 중에는 임시 파일에만 쓰고, 길이·CRC32·종료 응답을 모두 확인한 뒤 지정한 이름으로 저장합니다. 기존 파일은 덮어쓰지 않습니다. 목록에서 비ASCII 파일명은 이스케이프된 표기로 보이며, 저장 이름은 `-o`로 직접 지정합니다.
