# (2) Pivot Fixer 처리 엔진 및 진단 체계

2026-12-04 (KST). 개발 브랜치 `codex/pivot-fixer-engine`의 소스 검증 기록. 기준 제품 소스는 [c1300de4](https://github.com/rodetoast/Pivot-Fixer/commit/c1300de4b7b04d86b28bfa70e1a937aad736b5a0)이고, 운영은 v0.3.3이다. [1차 조사](https://github.com/rodetoast/Pivot-Fixer/blob/899de23e31e3002a73203eda739feeffc3676ef0/docs/modernization/01-structure-survey.ko.md) · [공통 진단 지침](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/DIAGNOSTICS_GUIDE.md)

## 구현

- `pivot_png.py`는 Pillow 변환과 파일별 저장 API를 제공한다. Tk 미리보기와 실제 저장이 같은 픽셀 함수를 사용한다. 동일성 검사에 RGBA 네 채널을 사용해 알파가 같아도 색이 바뀐 결과를 건너뛰지 않는다.
- `pivot_aseprite.py`는 inspect, 보기 레이어 내보내기, 정밀 분석, 피봇 복사, 레이어 이동을 제공한다. 기존 Lua 좌표 계산·대상 레이어·태그 범위·축 선택·클리핑 규칙은 유지한다. 호출당 기본 60초 제한과 종료 상태를 제공하며, 결과를 재개방하여 검증한 뒤 복사본 또는 덮어쓰기 결과를 게시한다.
- PNG 및 Aseprite 복사본 충돌은 `_001` 등으로 피하며 최종 게시에서도 기존 이름을 보호한다. 명시적 PNG 덮어쓰기에 이름 변경이 결합되면 기존 목적지를 보존하고 충돌로 보고한다. 원본 백업을 만든 뒤 교체하며, 이름 변경 후 기존 파일 삭제 실패는 부분 성공으로 보고한다. Undo는 성공한 PNG 복사본의 파일 식별 정보와 해시를 확인하고 삭제하며, 외부에서 수정되거나 다른 파일로 교체된 결과는 보존한다.
- `pivot_settings.py`는 소스 실행의 JSON 경로를 유지한다. frozen 실행은 사용자 데이터의 JSON을 먼저 읽고, 없으면 동일 배치의 모듈/EXE 옆 기존 JSON을 읽어 유효한 Aseprite 설정을 사용자 데이터에 이관한다. 기존 JSON은 보존한다. 읽을 수 없는 설정을 조용히 덮어쓰지 않으며, 저장은 임시 파일을 거쳐 교체한다. 런처가 이전 설치 폴더를 먼저 제거한 경우의 설정 이관은 후보 설치 시험에서 별도로 검증한다.
- `main.py`는 선택·체크·보기/수정 레이어·사전 점검·사용자 확인을 계속 담당한다. 파일별 저장 결과를 기존 결과 UI에 연결했다. 버전, 앱 ID, 기존 실행/설치 규약은 유지한다.

## 소스 진단 사용법

프로젝트 루트에서 기존 requirements를 설치한 Python으로 실행한다. 실제 저장 명령에는 실습용 복사본을 사용한다.

```powershell
python pivot_cli.py --version
python pivot_cli.py diagnostics
python pivot_cli.py png .\sample.png --x 2 --trim-x
python pivot_cli.py ase-inspect .\sample.aseprite --aseprite 'C:\path\Aseprite.exe'
python pivot_cli.py ase-analyze .\sample.aseprite --aseprite 'C:\path\Aseprite.exe' --layer Body --frames 1:3 --axis x
python pivot_cli.py ase-pivot .\sample.aseprite --aseprite 'C:\path\Aseprite.exe' --layer Body --axis x
python pivot_cli.py ase-move .\sample.aseprite --aseprite 'C:\path\Aseprite.exe' --layer Body --x 2
```

`diagnostics`는 JSON으로 버전, 의존성 발견 여부, 설정 읽기 상태, 저장된 호스트 경로의 적합 여부와 로그 존재를 보고한다. 설정을 쓰거나 호스트를 시작하지 않으며 호스트 실제 실행 여부는 미검증으로 표시한다. 처리 명령은 GUI와 동일한 엔진을 호출하고 결과 JSON을 출력한다. Aseprite 명령의 `--frames`는 1부터 시작하는 포함 범위이고 반복 지정할 수 있다. 쓰기 CLI는 복사본만 지원한다. 종료 코드 0은 정상 결과 또는 PNG 변경 없음, 2는 명령 오류·처리 실패·클리핑 차단, 3은 PNG 부분 성공을 뜻한다.

GUI의 **도움말 → 진단 / 작업 기록**에서 최근 로그 복사와 폴더 열기를 지원한다. Windows 로그 위치는 `%LOCALAPPDATA%\Southpaw Games\pivot-fixer\logs\events.jsonl`이다. 512 KiB 단위로 2개 이전 파일을 보관한다. 시간, 앱, 버전, 세션/작업 식별자, 단계, 결과, 소요 시간과 CLI 종료값을 기록한다. 파일 경로·명령 인자·원문 stderr·이미지 내용은 구조화 로그에 저장하지 않는다. 명시적으로 실행한 CLI의 결과 JSON에는 로컬 출력 경로나 호스트 오류가 포함될 수 있으므로 외부 공유 전 확인한다.

## 검증

Windows 개발 PC에서 Python 3.13.7, Pillow 11.3.0, Aseprite 1.3.18.6-x64로 실행했다. 실제 직원 자료 대신 임시 합성 입력을 사용했다.

```powershell
python -m unittest discover -s tests -v
$env:PIVOT_TEST_ASEPRITE = 'C:\path\Aseprite.exe'
python -m unittest discover -s tests -v
```

| 범위 | 확인 결과 |
| --- | --- |
| 실제 Pillow/파일 시스템 | 기준 커밋과 192가지 RGBA 바이트·크기 비교, 동일 결과 건너뜀, 출력 충돌, 복사 Undo 및 외부 수정 보존, 백업/쓰기 실패, CLI 출력 재로드 확인 |
| 실제 Aseprite CLI | 합성 2프레임·1태그 입력, 기존 Lua 분석 결과와 비교, X축 한정 복사와 태그 범위 외 프레임 보존, 생성 파일 재개방 픽셀·태그 검증, 클리핑 차단, 레이어 이동 복사·덮어쓰기와 백업/원본 해시 확인 |
| Mock | 타임아웃·안전한 로그 필드, 빈 출력의 성공 거부, 비정상 결과 JSON에서 복사본 미게시 |
| 설정/진단 | 기존 JSON 원본 보존 및 읽기 우선순위, 손상 설정 보존, 읽기 전용 CLI가 사용자 데이터 폴더를 만들지 않음 |
| Tk 소스 확인 | 메인과 Aseprite 창 생성 자동 확인. 실제 드롭 입력, 시각·DPI, 장시간 작업의 UX는 미검증 |

Aseprite 포함 **14개 통과**. 호스트 없이 실행하면 실제 Aseprite 시험 2개는 건너뛴다. 구버전 호스트, 파일 시스템 경합/강제 종료 중 복구, frozen 레거시 위치와 실제 런처 업데이트는 후속 후보 검증 대상이다. 정식 빌드·패키징·운영 배포 없음.

## Qt 이식 시

동일 엔진의 명시적 입력과 파일별 결과를 재사용하고, 현재 동기 Tk 호출은 Qt 작업 큐로 옮긴다. 진행 알림·작업 취소·선택 변경 시 오래된 미리보기 무효화는 여기서 검증한다. 현재 CLI 제한은 호출 단위이고 여러 파일의 총 시간이나 UI 응답성을 보장하지 않는다. 저장 충돌·백업과 런처 설정 이관, DPI·드롭·키보드·최근접 미리보기는 Windows에서 비교한다. Sprite Pivot Tools는 후보명이며 기존 앱 ID는 `pivot-fixer`이다.
