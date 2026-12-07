# (2) Pivot Fixer 고정 옵션 최소 크기 검증

2026-12-07 KST · [구현 8f2248b](https://github.com/rodetoast/Pivot-Fixer/commit/8f2248b72d115fafd00f685c3698163da6c2ca9e) · [이전 작업 공간 검증](../qt-workspace-polish/README.md)

PNG와 Aseprite 보정·저장·실행은 일반 Qt 레이아웃에 놓인다. 현재 페이지의 위젯과 글꼴·여백·스타일의 최소 크기를 옵션 패널과 창에 전달하고 스플리터가 그 경계 아래로 패널을 줄이지 못하게 한다. 좁은 PNG는 보정과 저장을 두 열로 나누고 Aseprite는 기존 옵션/검사기 전환을 유지한다. 고정 입력의 화살표가 이미 차지하는 공간을 다시 차감하던 여백을 정리해 최소 상태에서도 전체 숫자와 선택 항목이 보인다. 파일·레이어·태그 등의 가변 데이터에는 기존 스크롤을 유지한다.

| 실제 실행 캡처 | 상태 |
| --- | --- |
| [PNG 최소 창](png-minimum.png) | 698×663 논리 px, DPR 1. 합성 입력을 저장한 후 맞춤 미리보기와 고정 옵션 전체. |
| [Aseprite 최소 창](aseprite-minimum.png) | 640×639 논리 px, DPR 2 모사. 실제 Aseprite로 보정 복사본을 저장하고 다시 연 상태. |

해당 치수는 검증 환경에서 관찰한 값이다. 글꼴·테마·모드·호스트 안내 여부에 따라 창의 최소 치수가 달라지며, 최소 높이에서는 더 많은 공간을 옵션에 배분하므로 미리보기가 작아진다.

Windows 개발 환경 Python 3.13.7 / PySide6 6.11 / Aseprite CLI 1.3.18.6. 100% Qt 시험 7개, 200% 모사 시험 2개 통과(최소 크기 시험 1개 중복). 다크/라이트, 좁은/넓은 창, 최소 창 요청과 내부·외부 스플리터 끝까지 축소에서 컨트롤의 가시 영역을 확인했다. 최대 폭 숫자와 전체 콤보 항목이 입력 영역에 들어가고, 목록의 데이터 스크롤과 팝업 휠은 유지됨을 확인했다. 실제 Aseprite 저장·원본 해시 보존과 PNG 저장·Undo 회귀를 수행했다.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1'
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_png -k test_latest -k test_nested -k test_wheel -k test_folder -k test_fixed
$env:QT_SCALE_FACTOR = '2'
$env:PIVOT_TEST_ASEPRITE = 'C:\path\Aseprite.exe'
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_fixed -k test_ase
```

모니터 간 실제 DPI 전환과 OS 작업 영역 경계는 미검증이다. 처리 엔진, Tk 실행, 앱 ID, 설정·배포 계약은 변경하지 않았다.
