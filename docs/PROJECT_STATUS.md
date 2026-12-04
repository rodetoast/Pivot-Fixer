# (2) Pivot Fixer 개발 현황

2026-12-04 (KST). 운영 v0.3.3 / `pivot-fixer`. 개발은 `codex/pivot-fixer-engine`, 기준 [c1300de4](https://github.com/rodetoast/Pivot-Fixer/commit/c1300de4b7b04d86b28bfa70e1a937aad736b5a0). 보존 개발 브랜치와 기존 로컬 사본은 유지한다.

PNG·Aseprite 엔진과 진단은 실제 Aseprite CLI 포함 14개 소스 시험과 Tk 창 생성으로 검증했다. 후속 [Qt Widgets 시제품](ui-reviews/qt-workspace/README.md)의 관련 자동 검증 3개와 대표 화면 2장을 추가했다. 구현은 `8b9fe20ab07a76a4cc28c6ce3ca2ef87b07fe518`에 있다. 실제 Windows DPI 전환·물리 드롭, 전체 기능 이식, 새 EXE/ZIP, 운영 공개는 미완료다. 제품명과 아이콘은 미확정이다.

[현재 구현·진단 사용법·검증 결과](modernization/02-engine-diagnostics.ko.md) · [기존 운영 기록](https://github.com/rodetoast/Pivot-Fixer/blob/53d73c473ddad728e8e21933a5a394cb7f3837b2/docs/PROJECT_STATUS.md)
