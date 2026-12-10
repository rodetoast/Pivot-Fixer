# Sprite Pivot v0.4.0 RC2

2026-12-10 KST. 독립 Windows 검증용 후보. **운영 v0.3.3 유지.** 기존 RC1 ZIP과 EXE는 각각 기록된 SHA-256과 동일하다.

| 항목 | 값 |
| --- | --- |
| 승인 기준 | [미리보기 테마 명세 및 SVG](https://github.com/rodetoast/Pivot-Fixer/tree/8ae243086bee94794ad99535602266b79d57c28d/docs/design-references/preview-theme-rc2) |
| 빌드 소스 | [de8bb2569de90c5a2924c0a93d9ce932256ef010](https://github.com/rodetoast/Pivot-Fixer/commit/de8bb2569de90c5a2924c0a93d9ce932256ef010) |
| 표시명 및 버전 | Sprite Pivot · v0.4.0 |
| app_id / release_id | `pivot-fixer` / `0.4.0-rc2-de8bb25` |
| ZIP | `pivot-fixer--0.4.0-rc2-de8bb25.zip` · 58,945,684 bytes |
| ZIP SHA-256 | `15D7380E0718257D5D7742317F5D675274583489FCF47A8180A62B071946FCC1` |
| ZIP 내 EXE SHA-256 | `B68CA459D9A35BBA541D6D35BE897ACF155E0963615DF9561DFBD33DB64C0467` |
| EXE 상대 경로 | `Pivot_Fixer_v0.3.3/Pivot_Fixer_v0.3.3.exe` |
| 작업 디렉터리 | `Pivot_Fixer_v0.3.3` |
| 온디스크 형식 | Windows x64 `onedir` · 241개 파일 |
| 사용자 자료 | [v0.4.0 릴리스 노트](https://github.com/rodetoast/Pivot-Fixer/blob/de8bb2569de90c5a2924c0a93d9ce932256ef010/docs/release-notes/v0.4.0.md) · [런처용 PNG](https://github.com/rodetoast/Pivot-Fixer/blob/de8bb2569de90c5a2924c0a93d9ce932256ef010/assets/product/sprite-pivot.png) |

## 변경 및 제작 범위

`PixelCanvas`의 외부 배경, 체크무늬, 경계, 기준점 및 빈 문구를 시작 시 불러오는 테마와 실행 중 테마 전환에 연결했다. 도움말에서 새로 생성한 캔버스도 현재 테마로 초기화한다. 다크 팔레트, 원본 픽셀, 배율·팬·프레임, 처리 엔진, 저장과 설정 포맷은 변경하지 않았다.

같은 `Sprite_Pivot_Qt.spec`으로 출력 경로만 `dist/qt-v040-rc2`, `build/qt-v040-rc2`로 바꿔 제작했다. 필수 경로와 보존 경로는 [RC1 계약](RELEASE_CANDIDATE_v0.4.0.md#빌드-및-호환성)과 같다. 후보 빌드, ZIP CRC, 실제 EXE와 ZIP 내 EXE 해시, PE의 Sprite Pivot 0.4.0 값을 확인했다. RC1의 실행·PNG/Aseprite·원본/설정 검증을 재사용했으며 RC2의 새 기능 시험, 전체 회귀, GUI 실행과 추가 캡처는 수행하지 않았다.

## 인증 제한 운송

시험 저장소 `rodetoast/creative-group-trial-releases` (ID 1452413703)의 [운송 전용 Draft](https://github.com/rodetoast/creative-group-trial-releases/releases/tag/untagged-199050c210736b77def8) ID `476232199`. [ZIP 자산 API](https://api.github.com/repos/rodetoast/creative-group-trial-releases/releases/assets/858911139)와 [SHA256SUMS.txt 자산 API](https://api.github.com/repos/rodetoast/creative-group-trial-releases/releases/assets/858911344)를 이용할 수 있는 기존 인증 계정이 필요하다. 비인증 ZIP API 응답은 404였다. 인증 재다운로드 ZIP 크기·SHA-256 및 내부 EXE SHA-256이 모두 일치했다. 시험 Latest는 작업 전후 `trial-catalog-000011` (ID 448334904). 시험/운영 카탈로그, 운영 Latest, 태그 및 직원 PC는 수정하지 않았다.

## 독립 Windows PC 인계

1. 인증 계정으로 Draft 자산을 받고 위 크기와 ZIP·EXE SHA-256을 확인한다. 별도 폴더에 압축을 풀고 작업 디렉터리에서 후보 EXE를 실행한다. 실제 직원 설정은 쓰지 않고 시험 환경이나 복제 데이터를 사용한다.
2. 라이트 테마에서 PNG/Aseprite의 원본·보정 예상·저장본과 도움말 예시를 확인한다. 배경과 두 체크 타일이 밝고, 경계·기준점·빈 안내가 구분되어야 한다. 다크로 전환하면 기존 색이 복원되고 이미지·배율·이동 위치·선택 프레임은 유지되어야 한다. 라이트로 저장하고 재실행해 첫 표시를 확인한다.
3. [RC1 인계의 남은 검증](RELEASE_CANDIDATE_v0.4.0.md#windows-후보-검증-및-독립-pc-인계)에 따라 격리된 v0.3.3 설치에서 기존 바로가기·설정 보존 및 후보로의 업데이트, 작업 표시줄과 Alt+Tab을 확인한다. 독립 시험 결과를 남기고 운영 승인을 대체하지 않는다.
