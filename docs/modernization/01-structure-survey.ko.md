# (2) Pivot Fixer 현대화 · 1차 개발 구조 조사

조사일 2026-12-04 (KST). 설계 제안 단계. 제품 이름 후보 **Sprite Pivot Tools**는 미확정이며 런처 식별자는 `pivot-fixer`로 유지한다.

## 1. 운영과 개발 기준

| 대상 | 확인 결과 |
| --- | --- |
| 운영 | Hub의 Rod 카탈로그 18 기준 0.3.3. 프로젝트 현황 기록의 배포 버전은 `0.3.3-team-80b84c9`, 폴더형 실행 경로는 `Pivot_Fixer_v0.3.3/Pivot_Fixer_v0.3.3.exe`. 이번에는 서명·자산 다운로드를 재검증하지 않았다. |
| 바탕화면 릴리즈 사본 | `main` / `80b84c99f6e9865beb26d8b184e8d400781e9d07`, origin은 `rodetoast/Pivot-Fixer`. 원격 main보다 한 커밋 뒤이며 미추적 AGENTS.md가 있다. 추적 제품 파일은 변경 없음. 로컬 설정·빌드·백업은 무시 규칙으로 보존된다. |
| 원격 main | `c1300de4b7b04d86b28bfa70e1a937aad736b5a0`. v0.3.3 태그 이후 AGENTS/README 인계만 추가. 제품 소스는 태그와 같다. |
| 과거 개발 사본 두 곳 | 개발 로컬 사본과 AI_WORK 사본 모두 `main` / `b6c4efb1d4d15dfd27aa21664fd25e0930516d4e`. 둘 다 main.py 수정, 미추적 spec·백업·설정 등이 있다. 설정 내용과 백업은 공개 자료에 포함하지 않는다. |
| 보존 개발 브랜치 | `codex/migration-checkpoint-20261117` / `53d73c473ddad728e8e21933a5a394cb7f3837b2`. 로컬 원격 추적 ref `172037c9` 이후 세 커밋은 문서 변경. 두 개발 사본의 main.py/spec Git blob이 원격 보존본과 일치한다. main.py 표시는 v0.3.1이고 spec 이름은 Pivot_Fixer다. |

[허브 프로젝트 목록](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/PROJECTS.md) · [운영 기록](https://github.com/rodetoast/Pivot-Fixer/blob/53d73c473ddad728e8e21933a5a394cb7f3837b2/docs/PROJECT_STATUS.md) · [v0.3.3 릴리즈 기록](https://github.com/rodetoast/Pivot-Fixer/blob/80b84c99f6e9865beb26d8b184e8d400781e9d07/RELEASE_v0.3.3.md)

현대화 기준은 **`c1300de4b7b04d86b28bfa70e1a937aad736b5a0`**로 제안한다. 보존본 대비 운영 main.py는 1,271줄 추가·135줄 삭제이며 피봇 축 선택, 분석 결과 태그 미리보기, 배치 사전 점검·저장, 탭별 미리보기 및 혼합 드롭과 창 배치 보정이 운영 소스에 들어 있다. 두 개발 사본의 대표 제품 입력은 선별 보존본과 동일하므로 그 내용을 새 후속 릴리즈로 분류할 근거가 없다. 보존본과 예전 패치의 개별 의도는 후속 작업에서 필요한 경우 차이 단위로 검토한다. 전체 브랜치 병합은 기존 최신 기능을 잃을 수 있다.

릴리즈 사본의 main.py SHA-256 `89CE2C86B0F946712445AE1E753491294E7DFD2C1E4B44FC68DD3700C30FAFDB`, 로컬 ZIP `214C966925E9DEF3AEEBEB0245359E355606BF3627C47B29D956A78E5EC37361`는 릴리즈 기록과 일치했다. 로컬 ZIP과 운영 카탈로그 ZIP은 별개 식별자다. 릴리즈 문서의 수동 확인은 기존 증거이며 조사 중 새 기능 시험은 수행하지 않았다.

## 2. 실제 작업 흐름과 책임 분리

| 영역 | 현재 동작 | 재사용과 분리 |
| --- | --- | --- |
| PNG 편집 | 경로 드롭·파일/폴더 추가 → 선택한 파일의 옵션·미리보기 → 체크된 파일 배치 처리. 다중 선택 옵션 반영, 파일명 편집, 가로·세로 오프셋, 알파 bbox 정렬, 여백 최소화, 뒤집기·회전과 변환 순서 지원. | `process_image`와 Pillow 변환을 이미지+옵션 입력의 순수 함수로 분리 가능. 홀짝 캔버스, bbox 하단, 알파와 변환 순서를 기댓값으로 고정. |
| PNG 저장 | 원본 폴더 또는 단일 폴더 저장, 동일 결과 건너뜀, 원본 덮어쓰기 확인 및 `_pivotfix_backup`. 최근 되돌리기는 생성본 삭제이며 덮어쓰기 복구는 제외. | `run_batch`의 계획·저장·검증·결과를 위젯 갱신 및 메시지박스에서 분리. 출력 계획과 실제 쓰기를 구별. |
| Aseprite 상태 | 메인 드롭에서 PNG는 등록하고 Aseprite는 동의 후 별도 창으로 전달. 파일별 체크/활성 선택, 보기/수정 레이어, 태그, 대상 프레임, 이동·피봇 실행 옵션을 관리. | `show_aseprite_tools` 내부의 Tk 변수·Treeview·클로저 상태를 문서 모델과 선택 모델로 이동. 활성 행과 배치 체크의 의미를 유지. |
| Aseprite 미리보기 | Lua/CLI 메타데이터 및 PNG 내보내기. 태그·프레임 탐색, 체커보드·확대·가이드, 이동의 가상 표현. 빠른 피봇 예상은 보기 레이어 합성 bbox, 실제 분석·저장은 수정 레이어 기준. | 기존 내보내기와 Lua 입력/결과 형식 재사용. UI 렌더러·픽셀 배율과 분리. 캐시는 파일 식별/변경, 프레임, 보기 레이어로 구분하고 오래된 작업 결과는 폐기. |
| Aseprite 실행 | 선택/태그 범위에서 레이어 이동. 복사본 또는 `_aseprite_backup` 후 임시 출력으로 원본 교체. 피봇은 정밀 분석과 태그 예시, X/Y 보정 선택, 단일/체크 파일 복사본. 사전 점검 후 설정 완료만 또는 기본값 포함 실행. 클리핑된 파일은 피봇 복사본 저장 차단. | inspect/export/analyze/apply/move를 호스트 어댑터로 모으고 Lua 계산은 초기에 그대로 유지. 사전 점검 결과와 쓰기 실행을 분리하고 파일별 결과를 UI/CLI가 공유. |

근거: [PNG 처리](https://github.com/rodetoast/Pivot-Fixer/blob/c1300de4b7b04d86b28bfa70e1a937aad736b5a0/main.py#L853), [PNG 배치](https://github.com/rodetoast/Pivot-Fixer/blob/c1300de4b7b04d86b28bfa70e1a937aad736b5a0/main.py#L1105), [Aseprite 창](https://github.com/rodetoast/Pivot-Fixer/blob/c1300de4b7b04d86b28bfa70e1a937aad736b5a0/main.py#L2375), [배치 사전 점검](https://github.com/rodetoast/Pivot-Fixer/blob/c1300de4b7b04d86b28bfa70e1a937aad736b5a0/main.py#L4118).

**기술 부채와 확인 기준**

- Aseprite CLI는 GUI 콜백에서 동기 호출되고 시간 제한이 없다. 느린 호스트의 UI 정지 및 창 닫기/새 선택 후 결과 혼선은 코드 수준 위험이다. `after`와 sash 재설정은 창 초기화 타이밍에 의존한다.
- PNG 복사 저장은 기존 목적지를 검사하는 보호가 보이지 않고 저장 전에 Undo 목록에 경로를 추가한다. 덮어쓰기에 이름 변경이 결합되면 새 파일 저장 뒤 기존 파일을 삭제한다. 충돌·저장 실패·파일 외부 수정 후 Undo를 합성 파일에서 별도로 검증한다. Aseprite 레이어 이동도 CLI 종료 성공만으로 유효한 파일을 보장할 수 없다.
- 설정 예외를 무시하며 `__file__` 옆 JSON에 Aseprite 경로를 보관한다. frozen onedir의 설치 리소스 위치와 버전 교체가 설정 보존을 깨뜨릴 가능성이 있다. 파일별 옵션·선택은 메모리 상태이며 영구 작업 세션 복원은 확인되지 않았다.
- Aseprite Undo/Redo는 없다. 프레임 인덱스 후보 재시도, 임시 출력과 Lua/JSON 스키마, 한글·공백 경로, 잠금 및 잘못된 결과를 시험 대상으로 본다. 호스트 버전별 실동작이나 현장 장애 재현으로 확정한 항목은 없다.
- spec의 tkinterdnd2 절대 경로와 `run.bat`의 실행 시 의존성 설치는 환경 재현성을 낮춘다. 빌드 설정은 UI/엔진 검증 후 별도로 다룬다.

## 3. UI 기술과 작업 공간 제안

| 선택지 | 이점 | 비용과 조건 |
| --- | --- | --- |
| Tkinter/ttk 유지 | 기존 동작을 가장 작게 변경. 처리 분리와 회귀 기준 마련 중 기존 UI를 그대로 검증 가능. | 테이블·상태·분할 패널, DPI/테마 일관성, Canvas·DnD를 직접 관리해야 한다. 단기 개선 및 비교 기준에 적합. |
| **PySide6 Qt Widgets** | 모델/뷰 체크 목록, 분할 패널, 기본 드롭, 접근성·DPI, 작업 진행·신호, QImage 기반 픽셀 뷰에 적합. 런처·PS2ASE의 디자인 토큰을 적용하기 쉽다. | Tk UI 및 이벤트 재작성, Qt DLL/플러그인·배포 크기·시작 시간·라이선스 검토 필요. Pillow와 Aseprite CLI/Lua 및 실제 저장 계약 유지 가능. |
| PyQt6 Qt Widgets | 구조상 Qt Widgets의 장점과 실제 PS2ASE 사례를 활용 가능. | PyQt 라이선스는 GPLv3 또는 상용. Qt for Python도 선택 모듈과 재배포 의무를 확인해야 한다. 두 바인딩을 동시에 들이지 않는다. |
| Qt Quick/QML | 런처의 시각 언어를 참고하기 쉽고 반응형 패널 표현이 좋다. | 이 도구의 계층 레이어·태그 표, 키보드 조작, 파일 시스템과 Python 모델을 바인딩하는 비용이 더 크다. 1차 기본 선택으로 권장하지 않는다. |

우선 Tk에서 처리와 UI를 분리하고 기존 결과와 일치하는지 검증한다. 이후 **PySide6 Qt Widgets를 우선 검토**한다. 좁은 창과 고 DPI, 실제 Windows 드롭, 대형 이미지의 확대·이동, 키보드 탐색이 포함된 작은 시제품에서 기술 선택을 검토한다. 선택 모듈과 회사 배포에 대한 라이선스 적합성을 확인한다. [Qt for Python 라이선스](https://doc.qt.io/qtforpython-6/licenses.html) · [Riverbank PyQt](https://www.riverbankcomputing.com/software/pyqt/)

한 창에 공통 파일 목록·미리보기·작업 결과를 두되 PNG/Aseprite는 모드와 데이터 모델을 분리한다. 혼합 드롭은 형식별 큐에 표시하고 배치 실행 범위를 모드별로 명시한다. 기존 Aseprite 동의 흐름, 선택/체크, 보기/수정, 빠른 예상/정밀 분석, 복사/덮어쓰기 의미는 초기 이식에서 유지한다. 어떤 통합 동작을 기본값으로 둘지는 제품 검토 대상으로 남긴다.

Southpaw 공통 기준에서 글꼴과 역할 기반 팔레트, 주·보조 동작, 키보드 포커스, 성공·주의·실패의 비색상 표시, 길거나 좁은 레이아웃의 대응을 재사용한다. 미리보기 공간과 현재 실행 범위를 우선하고 최근접 보간, 라이트/다크와 Windows 고대비 동작을 검증한다.

## 4. 진단과 자동화

현재 재사용할 근거는 결과 팝업의 파일별 처리/클리핑/기본값 사용 내역, 로그 복사와 폴더 열기, CLI stdout/stderr·종료값, Lua JSON 분석 결과다. `run.bat` 콘솔과 `print`는 개발 실행에서 일부 실패를 보여 주지만 spec은 `console=False`이고 지속 로그가 없다. GUI 없는 제품 명령, 회귀 테스트·CI는 기준 트리에서 확인되지 않았다. [CLI 호출](https://github.com/rodetoast/Pivot-Fixer/blob/c1300de4b7b04d86b28bfa70e1a937aad736b5a0/main.py#L1285)

- 사용자 화면: 상태줄/결과 요약에서 완료·부분 성공·변경 없음·취소·실패·미확인을 구분하고 다음 행동을 제시한다. 작업 기록에서 상세 보기·복사·폴더 열기·정제 내보내기를 제공한다. GUI 기본 실행은 기존처럼 콘솔 없이 유지한다.
- 개발 진단: 쓰기 가능한 사용자 데이터 경로 아래 회전 로그. 시간대·빌드·app_id·작업 ID·단계·소요 시간·오류 코드·호스트 종료 상태·백업/저장/검증 결과를 기록한다. 제한된 stdout/stderr와 예외 상세는 선택적으로 활성화하고 민감 경로·파일명·이미지·인증정보를 제거한다. 자동 전송 없이, 로그 실패 자체와 작업 실패를 구분한다.
- GUI 없는 확인: 버전 조회 및 읽기 전용 `diagnostics --json`을 개발 명령이나 별도 진입점으로 제공한다. 호스트 실제 실행 확인은 명시적 시험에서만 수행한다. 작업 명령은 같은 처리 API를 호출하고 JSON 결과와 종료 코드 계약을 문서화한다. 예를 들어 0=완료/변경 없음(결과 필드로 구분), 2=실패, 3=부분 성공, 4=취소. 미확인 환경 검사 항목도 명시한다.
- 검증 층: PNG fixtures에서 디코딩한 RGBA·캔버스 크기·예상 좌표와 원본 해시를 비교. Aseprite mock에서는 명령/태그 범위 계약, timeout, 비정상 JSON, 빈 출력과 취소를 검증. 실제 Aseprite가 있는 승인된 Windows에서 합성 스프라이트로 결과를 재개방해 레이어/프레임/태그·픽셀·클리핑과 원본 보존을 확인한다. mock 결과는 실제 처리 성공 증거로 쓰지 않는다.
- 쓰기 검증: 읽기 전용 계획에서 충돌과 백업 목적지를 보여 주고, 같은 볼륨 임시 파일·검증·교체의 실패 시나리오를 시험한다. 새 파일 출력과 덮어쓰기, 백업 실패, 잠긴 경로, 고아 임시 파일, 다중 파일 일부 실패를 구분한다. 기존 JSON을 읽을 경로와 안전한 복사 이관을 정하고 사용자 데이터·새/구 설치를 격리해 검증한다.

## 5. 시각 근거

Pivot Fixer 기준 트리와 보존 트리에서 현재 UI 갤러리나 대표 화면 이미지가 확인되지 않았다. 소스에서 PNG 메인의 목록/설정/비교 미리보기, Aseprite 별도 창의 파일 목록/실행 탭/레이어·태그/미리보기 구성을 확인했다. 정적 구조 판정에 충분해 새 캡처와 Windows Use를 생략했다. 실제 Pivot Fixer 픽셀·DPI·사용성 판정은 미검증이다.

디자인 참고용 PS2ASE 고정 PNG는 픽셀을 직접 열람했다. 주요 실행 강조, 선택·완료 상태 분리, 미리보기 공간과 접힌 진단을 참고한다. 이 화면은 타 제품의 실제 UI이다. [PS2ASE 작업 공간 PNG](https://raw.githubusercontent.com/rodetoast/PS2ASE/ac0d5d96c4f33859f18e191e3eef63cc280fd1f2/docs/ui-reviews/launcher-system/workspace-copied.png)

## 6. 단계별 계획과 검토 경계

| 단계 | 예상 변경 범위 | 완료 기준 |
| --- | --- | --- |
| 1. 동작 고정 | 별도 개발 브랜치, 합성 입력·기존 동작 매트릭스, PNG 및 호스트 테스트 진입점 | 저장·클리핑·선택 의미·픽셀/좌표, 기존 기능별 기대 결과 기록. 미검증 호스트 항목 분리. |
| 2. 엔진·진단 분리 | 기존 main.py의 PNG 연산/저장 계획, Aseprite CLI/Lua 어댑터, 설정 저장소와 구조화 결과·로그. Tk UI에 연결 | GUI 없이 실제 저장 결과 검증, 실패·취소·시간 제한과 원본 보호 확인. UI 재설계 전에 기존 사용자 동작 대조. |
| 3. Qt 및 단일 작업 공간 검토 | 목록 모델, 큐/미리보기/모드 UI, Qt 바인딩 1종 시제품, 제한된 실제 Windows 확인 | 기존 기능 대응표, 좁은 창 100~200% DPI, 테마·키보드·드롭, UI 응답성 확인. 결과를 보고 프레임워크/통합 범위를 확정. |
| 4. 기능 이식·회귀 | 승인 UI, 호스트 작업 큐/취소, 설정 호환·필요 시 이관, 작업 기록 | PNG 및 Aseprite 모드의 비교 검증과 대표 기존/후속 캡처. 타입별 출력·백업·로그를 결과와 대조. |
| 5. 배포 후보 | 승인된 제품명/아이콘, spec과 산출물, 런처 전달 계약 | 앱 ID·실행 상대 경로·바로가기 및 기존 자료 보존을 업데이트/재시작으로 확인. 이전 산출물 보존. 별도 승인 후 런처 게시 담당에 인계. |

제품명·아이콘·프레임워크·통합 UX 기본값·설정 경로 변경은 후속 검토 사항이다. `pivot-fixer`, 기존 설치 연결과 경로, 작업 파일, 사용자 설정, 저장 기본동작을 호환성 기준으로 삼는다. 이번 조사에서 Windows 실기동, 제품 코드 변경, 빌드, 패키징, 운영 게시를 수행하지 않았다.

## 조사 지침

[AI_START_HERE](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/AI_START_HERE.md) · [DEVELOPMENT_RULES](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/DEVELOPMENT_RULES.md) · [TOOL_UI_DESIGN_GUIDE](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/TOOL_UI_DESIGN_GUIDE.md) · [DIAGNOSTICS_GUIDE](https://github.com/rodetoast/southpaw-development-hub/blob/main/docs/DIAGNOSTICS_GUIDE.md). GitHub 연결로 최신 원문을 조회했다. 허브의 현재 프로젝트 라벨 열린 안건은 조회 결과 0건이다.
