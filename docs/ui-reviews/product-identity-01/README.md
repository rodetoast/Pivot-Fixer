# (2) Sprite Pivot · 제품명과 아이콘 적용

2026-12-10 KST. [사용자 승인 자료](../../design-references/product-identity-01/README.md), 설계 기준 `be13e6134d62ea18a8971b59c47301667372b903`. 제품은 기존 Pivot Fixer와 동일하다.

- 실제 Windows 소스 실행 캡처: [작업 공간(라이트)](workspace-light.png), [도움말(다크)](help-dark.png), [설정의 진단/정보(다크)](settings-dark.png).
- [ICO 다중 크기 비교](icon-sizes.png): 16, 24, 32, 48, 64, 128, 256px를 원래 표시 크기로 밝고 어두운 배경에 표시했다.

## 원본과 리소스

제공 기록의 1254×1254 RGBA 원본은 이 작업에서 확보하지 못했다. 등록된 승인 참고본은 원본을 축소·팔레트 양자화한 256×256 투명 PNG(SHA-256 `b49dda8f9194e3395495728f259f1b18540251b5af4153623ddda9008c86d60a`)이다. 색상 팔레트만 RGBA로 풀었으며, 256px에서 승인 참고본과 모든 RGBA 픽셀이 동일하다. 크롭·패딩·장식 추가 없이 ICO의 작은 프레임만 동일 디자인을 축소했다. 16px에서는 미세 디테일이 줄지만 캐릭터 실루엣은 구별된다.

| 대상 | 저장소 리소스 | SHA-256 |
| --- | --- | --- |
| **STL V2 런처용** | [`assets/product/sprite-pivot.png`](../../../assets/product/sprite-pivot.png) | `da71eef61c6a82fd1223336896520ca36d8055903f94f5f16b43b3c51234b893` |
| Qt 창과 향후 Windows EXE | [`assets/product/sprite-pivot.ico`](../../../assets/product/sprite-pivot.ico) | `860140ef4eb87fd8b8bfbf73f184d34da4061480f43362895b5dcd8d182efd69` |

새 표시명은 메인 헤더/제목, Qt 표시명, 초기 Aseprite 연결, 도움말, 설정, 진단/정보와 README에 적용했다. Tk 비교 실행 경로도 제목·도움말·기본 창 아이콘만 적용했다. Qt 앱/메인 창 아이콘은 보조 창에 상속된다. 기존 spec은 EXE 이름, 앱 진입점, 수집 폴더를 유지하면서 향후 패키징용 아이콘과 런타임 PNG만 참조한다.

## 검증

- Qt offscreen과 실제 Windows Qt 플러그인에서 각각 제품명, 아이콘 상속, 승인 이미지 픽셀/알파, ICO 크기 및 기존 설정 로딩을 확인했다. Windows에서는 메인·도움말·연결·설정·진단 창의 실제 HWND 제목과 WM_GETICON 아이콘 핸들을 확인했다. 위 캡처는 작업 영역이므로 OS 제목줄/셸은 포함하지 않는다.
- 로컬 PySide6의 보조 창과 구 설정 복원 관련 시험 및 Python 구문 검사가 통과했다. 처리 엔진/UX05의 유효한 기존 검증을 재사용했다. 작업 표시줄·Alt+Tab의 실제 셸 화면, Tk 창 실기동과 패키징 EXE 속성·아이콘은 별도 확인 범위다.

## STL V2 인계

후속 승인 시 **기존 `pivot-fixer` 항목**의 표시명과 제품 아이콘 PNG만 바꾼다. 새 항목을 만들거나 설치 경로·설정 파일(`pivot_fixer_settings.json`)·실행 파일명·Windows 그룹 식별자를 교체하지 않는다. 회사 공식 심볼과 저장소/브랜치 주소는 그대로다. 운영 v0.3.3, 운영 카탈로그, 빌드 및 정식 배포는 변경하지 않았다.
