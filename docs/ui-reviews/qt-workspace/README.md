# (2) Pivot Fixer Qt Widgets 시제품

2026-12-04 (KST) · [구현 소스 8b9fe20](https://github.com/rodetoast/Pivot-Fixer/commit/8b9fe20ab07a76a4cc28c6ce3ca2ef87b07fe518) · [처리 엔진 기준 0e0152c](https://github.com/rodetoast/Pivot-Fixer/commit/0e0152c5c49f314172ddb8d16ce1424a7a1b8ec1)

시제품 실행은 `python -m pip install -r requirements-qt.txt` 후 `python pivot_qt.py`다. 기존 Tk 비교 실행은 `python main.py`를 사용한다. 두 실행 경로는 같은 처리 엔진과 진단 모듈을 사용한다.

## 실제 구현 화면

### PNG 저장 후 · 100%

1120 × 700 논리/물리 픽셀, DPR 1. PNG 두 장을 추가하고 한 장만 체크하여 실제 저장했다. 원본과 보정 결과는 같은 픽셀 배율이며, 가로 여백 최소화와 세로 오프셋 2가 적용됐다.

![PNG 작업 공간](png-workspace.png)

### Aseprite 복사본 저장 후 · 좁은 창 · 200% 배율 모사

760 × 675 논리 픽셀, 1520 × 1350 물리 픽셀, DPR 2. 실제 Aseprite CLI로 태그 Idle의 두 프레임을 분석하고 Character 레이어를 보정하여 복사본을 생성했다. 폭 900 미만에서 미리보기 아래에 옵션을 배치한다. 옵션은 스크롤하며 저장 버튼은 고정된다.

![Aseprite 좁은 작업 공간](aseprite-workspace-narrow.png)

두 캡처는 합성 픽셀 스프라이트만 사용한 Qt offscreen 소스 실행이다. Windows OS의 실제 DPI 전환 또는 설치 EXE 캡처와 구분한다.

## 구현 범위와 판단

- PNG 모드는 목록에서 선택한 한 파일의 원본과 옵션 적용 결과를 비교한다. 저장에는 체크된 파일과 공통 옵션 스냅샷을 사용한다. 가로/세로 오프셋, 가로 정렬, 여백 최소화, 회전 및 충돌 방지 복사본 저장을 연결했다.
- Aseprite 모드는 선택한 한 파일의 실제 프레임을 내보내고, 수정 레이어·태그/프레임 범위·축과 오프셋으로 분석 또는 피봇 복사본 생성을 실행한다. 보기 레이어 미리보기와 수정 체크의 역할을 구분한다. 저장 후 검증된 복사본을 원본 옆에 표시한다. 기존 설정을 읽으며, 시제품에서 실행 경로를 고르면 해당 세션에서만 적용한다.
- 호스트와 PNG 처리 모두 Qt 이벤트 루프 밖의 단일 작업자에서 실행한다. 대기 중인 미리보기 요청은 최신 요청 하나로 합치고, 작업 시작 시 선택과 옵션을 스냅샷으로 고정한다. 현재 실행이 끝나면 대기 중인 명시적 작업을 먼저 실행한다. 선택이나 모드가 바뀌면 기존 화면을 지우고, 요청 번호가 다른 결과는 버린다. 실행 중 호스트 강제 중단은 미구현이며, 저장/분석 중에는 창 닫기를 보류한다.
- 사용자 결과는 상태줄과 작업 기록에 표시한다. 작업 기록에는 세션 결과와 엔진의 회전 로그를 표시하며 복사와 로그 폴더 열기를 지원한다. 세션 기록에 표시된 로컬 파일 경로는 외부 공유 전에 검토한다.
- 참고한 실제 화면과 테마는 [PS2ASE 작업 공간](https://github.com/rodetoast/PS2ASE/blob/ac0d5d96c4f33859f18e191e3eef63cc280fd1f2/docs/ui-reviews/launcher-system/workspace-copied.png), [Aseprite Tag Tools 작업 공간](https://github.com/rodetoast/toasty/blob/9f9aa48c1a336ea21b7963c931a29045918f2fbc/docs/ui-reviews/user-feedback-20261202/100/workspace.png), [Tag Tools 스타일](https://github.com/rodetoast/toasty/blob/9f9aa48c1a336ea21b7963c931a29045918f2fbc/ui_theme.py)이다. 평평한 네이비 표면, 보라색 주 동작, 명확한 포커스와 Pretendard Variable을 적용했다. 폰트 원본과 OFL을 해당 프로젝트의 공개 자산에서 가져왔다. [중앙 UI 지침](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/TOOL_UI_DESIGN_GUIDE.md)

## 재현 및 검증

개발 Windows PC, Python 3.13.7, PySide6 6.11.0, Aseprite 1.3.18.6-x64. 엔진 코드를 변경하지 않아 기존 14개 엔진 검증을 재사용했다. Qt 관련 자동 검증 3개를 새로 통과했다.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PIVOT_TEST_ASEPRITE = 'C:\path\Aseprite.exe'
$env:PIVOT_CAPTURE_DIR = 'docs/ui-reviews/qt-workspace'
$env:QT_SCALE_FACTOR = '1'
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_png
$env:QT_SCALE_FACTOR = '2'
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_ase
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_latest
```

| 확인 항목 | 실제 결과 |
| --- | --- |
| PNG | Qt URL 드롭 이벤트, 중복 제거, 방향키 및 Space 체크, Ctrl+Enter 저장, 엔진과 비교한 RGBA 바이트·공통 배율, 체크 파일만 저장, 원본 해시, 작업 기록 다이얼로그 열기 |
| Aseprite | 혼합 드롭 후 Ctrl+2 전환, 실제 메타데이터·태그·수정 레이어·분석·복사본 및 저장 후 프레임 미리보기, 원본 해시 보존, 200% 모사에서 1× 픽셀 배율과 좁은 창 전환 |
| 요청 경합 | 이전 PNG 작업을 의도적으로 지연시켜, 선택 변경 직후 이전 화면이 지워지고 최신 파일만 표시됨을 확인 |
| 미검증 | 물리 탐색기 드롭, 실 Windows 다중 모니터 DPI 전환, 고대비·스크린리더, 호스트 타임아웃/종료 중 실제 사용성, 설치본 실행·업데이트 |

현대화 판단용으로 첫 대표 기능을 이식했다. PNG 뒤집기·파일별 옵션·Undo·원본 덮어쓰기, Aseprite 레이어 이동·체크 파일 배치 및 기존 피봇 고급 미리보기는 Tk에서 계속 비교할 수 있다. 후속 작업에서는 작은 창에서 보정 옵션의 우선 배치, 큰 이미지의 1× 탐색, 호스트 작업 취소와 파일 외부 변경 감지, 물리 드롭 및 Windows DPI 검증이 필요하다. 제품명·아이콘은 미확정이며, 앱 ID와 운영 v0.3.3은 유지한다.
