# (2) Pivot Fixer Qt 작업 공간 디자인·사용성 개선

2026-12-07 KST. 기준 소스 [517c09f](https://github.com/rodetoast/Pivot-Fixer/commit/517c09f7860039258d18aaed9be8ca0b00099fb0). 구현 [310ad9f](https://github.com/rodetoast/Pivot-Fixer/commit/310ad9fb9d39c50a6a04e2a0ab87208bf34bbe33). [승인 작업 공간](../../design-references/southpaw-workspace/README.md) · [기존 기능 대응표](../qt-workspace-parity/README.md) · [Southpaw Design System](https://github.com/rodetoast/southpaw-development-hub/tree/main/docs/design-system).

## 작업 공간과 동작

- 콤보·스핀·텍스트 입력의 공통 테두리, 높이, 라운딩을 정리했다. 스핀의 내부 편집기는 외곽 테두리를 공유하고 화살표는 패딩 영역 안에 배치한다. 체크 상태, 팝업 선택과 스크롤, 얇은 공통 스크롤바, 단색 파일 작업 아이콘과 접근성 이름을 적용했다. 라이트 모드에서 주 실행 버튼의 흰 글자도 유지한다.
- 닫힌 콤보와 스핀의 휠은 값에 반영하지 않고 필요한 옵션 스크롤 영역에 전달한다. 열린 목록의 휠은 목록만 스크롤한다. 명시적 키보드·버튼 변경과 Ctrl+휠 미리보기는 유지한다.
- PNG 옵션을 위치·여백, 이미지 변환, 저장으로 묶고, 선택 행 편집과 전체 적용을 구분한다. 저장 폴더는 바로 선택할 수 있고 취소하면 기존 저장 방식을 유지한다.
- Aseprite에 피벗/이동 모드 버튼과 X/Y 단위·방향을 표시했다. 넓은 창은 중앙 검사기, 좁은 창은 옵션과 레이어·태그를 전환하는 하단 분할 구역을 사용한다. 실행 버튼은 스크롤 밖에 유지한다. 검사기와 작업 공간 분할 크기를 방향별로 복원하고, 활성 파일·태그 및 레이어 체크·현재 프레임·옵션은 같은 위젯과 상태로 유지한다.
- 작업 모드와 보조 기능을 헤더에서 분리했다. 파일 검색은 모드마다 유지하며, 숨긴 파일도 기존 체크 상태에 따라 배치 대상에 포함된다. 파일 목록은 활성 파일과 전체/선택/체크 수를 따로 표시한다. 경로 확인과 문서 정보 확인을 구분한다.
- 원본, 빠른 예상, 정밀 이동량 적용 예상, 재열어 표시한 저장 복사본을 구분한다. 현재 물리 픽셀 배율과 피벗 기준선에 기능적 하늘색을 사용한다. 최근접 보간, 공통 배율, 1×, 맞춤, 팬 및 옵션 변경 시 결과 무효화는 기존 계약을 유지한다.

## 실제 구현 화면

Qt offscreen 소스 실행의 합성 픽셀 파일로 촬영했다. 개발 PC의 실제 모니터 DPI 전환이나 설치본 검증을 의미하지 않는다.

| 화면 | 상태 |
| --- | --- |
| [PNG 작업 공간](png-workspace.png) | 1120×700, 100%. 그룹화된 옵션, 공통 배율 미리보기, 체크 파일 저장 결과. |
| [Aseprite 작업 공간](aseprite-workspace.png) | 1120×700 논리, 200% 모사. 레이어·태그와 실제 저장된 복사본. |
| [Aseprite 좁은 옵션](aseprite-workspace-narrow.png) | 760×675 논리, 200% 모사. 검사기를 접고 X/Y 및 고정 실행 조작을 표시. 추가 옵션은 세로 스크롤. |
| [Aseprite 좁은 검사기 · 라이트](aseprite-inspector-light.png) | 760×675 논리, 200% 모사. 같은 파일의 보기/수정 체크와 태그·프레임으로 전환한 상태. |

## 검증과 인계

- 변경 관련 Qt 시험 7개 통과(100% 6개, 200% 실제 Aseprite 연동 1개). PySide6 6.11.0, Windows 개발 환경, Python 3.13.7.
- 양쪽 테마에서 콤보/스핀 하위 영역의 본체 내부 좌표, 닫힌 입력에서 값 고정 및 상위 스크롤, 열린 팝업의 목록 스크롤·미확정, 스핀 키보드 변경, Ctrl+휠 배율을 확인했다.
- 일반 PNG 옵션의 가로 스크롤 없음, 폴더 선택 취소, 선택·체크·실제 저장 수, 픽셀/Undo, 지연 미리보기 무효화 및 좁은/넓은 레이아웃 간 활성·프레임·체크·분할 비율을 확인했다.
- Aseprite 1.3.18.6 CLI에서 정밀 분석, 저장 결과 다시 열기, 체크 배치의 사전 점검 두 경로, 레이어 이동 복사 및 원본 해시를 확인했다. 좁은 검사기의 캔버스/안내와 태그/프레임 입력 비겹침을 좌표로 검증했다. 기존 엔진 시험 14개는 처리 코드가 같아 재사용했다.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_SCALE_FACTOR = '1'
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_png -k test_latest -k test_nested -k test_wheel -k test_folder
$env:PIVOT_TEST_ASEPRITE = 'C:\path\Aseprite.exe'
$env:QT_SCALE_FACTOR = '2'
python -m unittest discover -s tests -p test_qt_workspace.py -v -k test_ase
```

캡처 재현 시 `PIVOT_CAPTURE_DIR`에 출력 디렉터리를 설정한다. 물리 탐색기 드롭, 실제 모니터 간 DPI 이동, OS 고대비 및 보조기술, 네이티브 파일 탐색기, 설치·업데이트는 미검증이다. 앞으로 실제 Windows에서 작은 창의 세로 옵션 스크롤과 키보드/트랙패드 사용성을 확인한다. 앱 ID, Tk 비교 경로, 엔진, 사용자 설정 및 출시 계약은 유지했다. 제품명·아이콘 결정, 패키징 및 운영 배포는 수행하지 않았다.
