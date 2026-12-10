# (2) Sprite Pivot — v0.4.0 배포 준비 1단계

2026-12-10 KST. 사용자 확정 제품명 Sprite Pivot, 신규 표시 버전 v0.4.0. 실제 운영은 v0.3.3 유지. 사용자는 UX05 이후 수동 테스트에서 특이사항을 발견하지 못했다고 보고했다. 현재 기준 제품 소스 `12a25c598548ff7f43dd488ee64d75417e3fa98b`. 운영 배포, 정식 카탈로그 변경 및 직원 환경 변경 승인 아님.

## 승인 아이콘 원본 재확인

사용자 재첨부 1254×1254 RGBA WebP와 기존 승인 1254×1254 RGBA PNG 원본을 확인했다. 기존 PNG 해시는 product-identity-01/README.md의 원본 해시와 일치하며 두 파일의 알파 채널은 동일하다. 추가적인 손실 압축을 피하기 위해 기존 PNG를 마스터로 선택했다. 디자인, 비율, 여백을 바꾸지 않고 Lanczos로 크기를 축소하고 PNG에 팔레트 양자화를 사용하지 않았다. ICO는 동일 마스터로부터 16/24/32/48/64/128/256px를 생성했다. 256px ICO 프레임과 PNG의 RGBA 픽셀 일치 및 7개 크기를 로컬에서 검증했다.

| 파일 | 바이트 | SHA-256 |
| --- | ---: | --- |
| sprite-pivot-master.png | 1525336 | `6d2619f4b93097a84a2d578183e224fee919d4e13ea3d9b6fc3fa8a3a3e3d000` |
| sprite-pivot.png | 70507 | `7f2c63197ddf613aa4ecebd07a823c031152134fb35a858b816f993e16a9fe7b` |
| sprite-pivot.ico | 114504 | `b7ab24742e7ff77be91375c487ead690f382d42bd59670f436a64a7aad296128` |

기준 명세 커밋에는 바이너리가 없었으나, 이후 사용자가 전달한 ZIP에서 위 세 리소스를 모두 검증하고 등록했다. 마스터는 [설계 자료](design-references/product-identity-01/sprite-pivot-master.png), 재사용할 제품용 PNG와 ICO는 기존 `assets/product/`에 있다. 회사 공식 심볼과 승인 디자인은 그대로다.

## 1단계 구현

- 개발 브랜치 최신 상태와 기존 작업을 보호한다.
- 원본 아이콘 및 제품 리소스 교체, 표시 버전 v0.4.0 반영. app_id `pivot-fixer`, 설정 및 Windows 식별자, 기존 설치/업데이트 계약 유지.
- [사용자용 릴리스 노트 초안](release-notes/v0.4.0.md)은 기존 UX 및 처리 검증을 근거로 작성했다. 실제 후보와 일치하는지 확인하며 검증되지 않은 설치·업데이트 성공을 주장하지 않는다.
- 변경 관련 아이콘·버전·기존 설정 로딩 확인만 수행하고 원격 리소스/커밋과 상태 문서 및 Hub를 갱신한다.
- 기존 `Pivot_Fixer.spec`와 `run.bat`은 main.py(Tkinter)를 실행한다. 다음 후보 패키징에서 실제 Qt 진입점 pivot_qt.py, Qt/Pillow/폰트/아이콘 등 리소스와 기존 설치·바로가기 계약을 반영해야 한다. 고정 로컬 의존성 경로도 점검한다. 기존 Tk 비교 경로는 보존한다.
- 이번 준비 작업에서 EXE 빌드·패키지 배포·운영 카탈로그 변경은 하지 않는다. 다음 후보 제작 및 독립 검증은 별도 작업 범위로 구분한다.

## 1단계 완료 · 최종 아이콘 적용

개발 소스의 공통 표시 버전과 Qt 애플리케이션 버전을 v0.4.0으로 맞췄다. Qt 정보 화면, Tk 비교 소스, CLI/진단은 같은 버전 상수를 사용한다. 릴리스 노트를 기존 구현과 대조했으며 v0.3.3에도 있던 레이어/태그 선택을 순수 신규 기능으로 표기하지 않도록 정리했다. 운영 설치본은 v0.3.3 그대로다.

처음에는 아이콘 전달을 기다렸으나, 다운로드에서 전달 ZIP을 찾아 CRC와 위 세 파일의 크기 및 SHA-256을 모두 검증한 뒤 기존 참고본 기반 리소스를 교체했다. 전달 ZIP SHA-256은 `3449bfb3c793610f9408ba787c6cdbb6c44d8f113e72fdbcbb15ffc02df57964`이다. 최종 [런처용 PNG](../assets/product/sprite-pivot.png), [ICO](../assets/product/sprite-pivot.ico), [7개 크기 비교와 검증](ui-reviews/product-identity-01/README.md#v040-최종-아이콘). 1단계는 완료했으며 후보 패키징은 별도 작업이다.

### 직접 검증

- Qt offscreen과 실제 Windows Qt 플러그인에서 제품명·v0.4.0·격리된 기존 설정 로딩 및 현재 아이콘 리소스 시험을 각각 2개 통과했다. Windows에서 소스 실행 창 제목과 아이콘 핸들을 확인했다. `py_compile` 통과.
- `python pivot_cli.py --version` → `pivot-fixer v0.4.0`. `python pivot_cli.py diagnostics`에서 동일 앱 ID/버전과 기존 설정 로딩을 확인. CLI 진단은 호스트 실제 실행을 확인하지 않는다.
- 최종 아이콘 적용 시 마스터와 PNG 픽셀 관계, ICO 7개 프레임 및 256px PNG 일치, Qt offscreen 로딩 시험 2개와 Windows 메인/보조 창 아이콘 핸들 시험 1개를 확인했다. 버전·설정·기능 검증은 반복하지 않았다.

### Qt 패키징 인계

- 정식 후보의 진입점은 `pivot_qt.py`. 현재 `Pivot_Fixer.spec`와 `run.bat`은 그대로 둔 Tk 비교용이다. 기존 spec의 개발 PC 전용 `tkinterdnd2` 절대경로를 Qt 후보로 가져가지 않는다. Qt 소스는 PySide6·Pillow를 쓰며 Tk 드롭 모듈 없이 Qt 자체로 파일 드롭을 처리한다.
- Qt용 빌드 구성은 Windows 플랫폼 및 SVG/ICO 로딩 관련 Qt 플러그인, Pillow와 `assets/qt/` SVG, `assets/fonts/` Pretendard 및 라이선스, 런타임 `assets/product/` PNG/ICO를 포함해야 한다. 아이콘을 EXE 리소스로도 지정하고, 번들 안에서 각 모듈의 상대경로가 실제로 풀리는지 검사한다.
- Aseprite는 사용자의 설치 파일을 설정에서 연결한다. 호스트 EXE·개인 설정·로그는 패키지에 넣지 않는다. 동결 모드의 `pivot_fixer_settings.json` 사용자 데이터 경로와 레거시 읽기 경로를 유지한다.
- 실제 후보 제작 시 기존 `pivot-fixer` 설치 경로, 바로가기 실행 경로, Windows 식별자와 업데이트 연속성을 별도 검증한다. 파일명과 운영 카탈로그는 이번에 변경하지 않았다.
