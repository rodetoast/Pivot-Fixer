# (2) Pivot Fixer 개발 현황

2026-12-04 (KST). 운영 v0.3.3 / `pivot-fixer`. 개발은 `codex/pivot-fixer-engine`, 기준 [c1300de4](https://github.com/rodetoast/Pivot-Fixer/commit/c1300de4b7b04d86b28bfa70e1a937aad736b5a0). 보존 개발 브랜치와 기존 로컬 사본은 유지한다.

PNG·Aseprite 엔진과 진단은 실제 Aseprite CLI 포함 14개 소스 시험과 Tk 창 생성으로 검증했다. 승인된 디자인 기준의 [Qt 작업 공간·기능 대응표](ui-reviews/qt-workspace-parity/README.md)는 구현 `234fe879bccc2f46de1d7421cee282480a38425b`에 있다. Qt 자동 검증 5개 및 대표 캡처 3장을 추가했다. 실제 Windows DPI 전환·물리 드롭, 새 EXE/ZIP 및 운영 공개는 미실시다. 기존 Tk 실행 경로를 보존한다. 제품명과 아이콘은 미확정이다.

[현재 구현·진단 사용법·검증 결과](modernization/02-engine-diagnostics.ko.md) · [기존 운영 기록](https://github.com/rodetoast/Pivot-Fixer/blob/53d73c473ddad728e8e21933a5a394cb7f3837b2/docs/PROJECT_STATUS.md)
