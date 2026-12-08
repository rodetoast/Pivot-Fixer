# (2) Pivot Fixer 개발 현황

2026-12-07 (KST). 운영 v0.3.3 / `pivot-fixer`. 개발 브랜치 `codex/pivot-fixer-engine`. 처리 엔진 기준 [c1300de4](https://github.com/rodetoast/Pivot-Fixer/commit/c1300de4b7b04d86b28bfa70e1a937aad736b5a0). 보존 개발 브랜치와 기존 로컬 사본은 유지한다.

기존 [Qt 기능 대응표](ui-reviews/qt-workspace-parity/README.md)에 이어 [작업 공간 마감 및 검증](ui-reviews/qt-workspace-polish/README.md)을 시행했다. 구현 `310ad9fb9d39c50a6a04e2a0ab87208bf34bbe33`. 콤보/스핀·팝업·휠, PNG 옵션 그룹, Aseprite 좁은 옵션/검사 전환을 개선했다. Qt 7개 시험 통과와 대표 캡처 4장, 기존 엔진 14개 검증 재사용. 물리 드롭·실제 모니터 간 DPI, 설치·업데이트와 운영 배포는 미실시. Tk 비교 경로와 앱 ID는 유지하고 제품명·아이콘은 미확정이다.

[고정 옵션 최소 크기 검증](ui-reviews/qt-fixed-options/README.md)을 추가했다. 구현 `8f2248b72d115fafd00f685c3698163da6c2ca9e`. 현재 옵션 페이지의 최소 크기를 스플리터와 창에 반영하고, 좁은 PNG를 두 열로 재배치했다. Qt 100% 7개 및 200% 모사 2개 통과(최소 크기 시험 중복). 실제 Windows 모니터 DPI 전환은 미검증이다.

[중앙 검토 후 최종 UI 마감](ui-reviews/qt-final-polish/README.md) 구현 `a38c644c1201693f605cce49674db4ae426f7b5c`. 현재 파일/체크 배치 구분, 검색으로 숨긴 체크 범위, 취합 경로 및 좁은 검사기를 마감했다. 관련 Qt 고유 6개 시험 통과. 물리 드롭·Windows DPI·네이티브 저장 위치와 주요 작업 흐름은 배포 전 실사용 검증으로 남긴다.

[처리 엔진·진단 기록](modernization/02-engine-diagnostics.ko.md) · [기존 운영 기록](https://github.com/rodetoast/Pivot-Fixer/blob/53d73c473ddad728e8e21933a5a394cb7f3837b2/docs/PROJECT_STATUS.md)

[실사용 피드백 UX 2차](ui-reviews/pivot-ux-02/README.md)는 사용자 승인 설계 `7eaee86bb258885a54ad8428a602966c77a98f5c`를 기준으로 미리보기/프레임, 작업 대상·저장, 분석/일괄 확인, 환경 설정과 도움말, 편집·파일 이력을 개선했다. 실제 Aseprite CLI와 합성 파일, Qt offscreen 및 200% 배율 모사 검증을 구분해 기록했다. PNG 이름 변경을 수반하는 덮어쓰기의 파일 Undo/Redo와 실제 Windows 제목 표시줄·물리 드롭·모니터 DPI는 미검증/미지원 범위를 참조한다. 운영 v0.3.3, 앱 ID, Tk 비교 경로, 기존 설정·런처 계약은 유지했다. 패키징과 운영 배포는 하지 않았다.

[UX 2차 검토 후 보완](ui-reviews/pivot-ux-02-followup/README.md): 시각 예시, 파일 이력 바로가기·한도 안내, 좁은 창의 파일 패널 접기와 스플리터 복원을 보강했다. 관련 시험과 이전에 없던 설정·도움말·분석·일괄 확인 화면을 등록했다. 운영 배포 상태는 그대로다.

2026-12-08: [작업 공간 균형 복원](ui-reviews/workspace-balance-03/README.md). 승인된 일반/좁은 SVG와 실제 Qt 화면을 대조하고, 96프레임 합성 Aseprite 파일로 적용 범위 조작과 표 가시 행을 측정했다. 1440×900에서 9/8행, 1360×860에서 8/7행, 842×770 파일 패널 접힘에서 7/6행 확보(레이어/태그). 엔진·파일 이력·운영 배포는 변경하지 않았다.

2026-12-08: [실사용 피드백 04](ui-reviews/real-use-04/README.md). 실제 프레임 시간과 제한된 블록 재생, 세 상태 전체 체크, 하단 불투명도, 공통 Aseprite 연결 카드, 이번 저장의 결과와 경로를 추가했다. 실제 호스트·Qt 모사·Mock 검증을 구분하며 기존 표 가시 행과 설정/저장 보호 계약을 유지했다. 패키징·운영 배포 없음.

2026-12-08: [UX05 구현·요구사항 대응·검토 화면](ui-reviews/ux-finishing-05/README.md). 구현 `20798cd9050d4b1e07eb7e43f16e6082023164f2`. 저장 결과와 안전 차단, Aseprite 초기 연결, 옵션·툴팁, 미리보기 집중, 예정 출력 경로, 보조 화면과 파일 이력을 마감했다. 관련 Qt 시험 8개 및 대표 실제 Aseprite CLI를 확인했다. 842×770에서 복원 후 레이어/태그 7/6행을 유지하고, 집중 미리보기 폭은 375 논리 px다. 실제 네이티브 UI·물리 드롭·모니터 DPI 이동과 독립 배포 검증은 미확인이다. 운영 v0.3.3, `pivot-fixer`, Tk 비교 경로와 기존 저장 보호 계약을 유지한다. 제품명·아이콘, 패키징, 배포는 별도 승인 범위다.
