# (2) Sprite Pivot v0.4.0 RC3 독립 Windows 재검증

**도움말 수정 검증 통과.** 2026-12-10 KST, Windows 11 26H2 (26300.10248), ko-KR. RC2 시험 프로필 설정과 합성 PNG를 RC3 시험 폴더에 복제했다. 실제 배포 EXE를 별도 작업 디렉터리와 사용자 데이터 경로에서 실행했고 Windows 자동 클릭·키 입력으로 확인했다.

## 패키지

- 빌드 `04fb65845f1249b785d28ad955144e432b36f26a`, release_id `0.4.0-rc3-04fb658`, 인증 Draft ID `476261864`. [RC3 인계 문서](https://github.com/rodetoast/Pivot-Fixer/blob/ba1d66044480cbfbcad34ba36ab9d476509425bf/docs/RELEASE_CANDIDATE_v0.4.0_RC3.md)
- 다운로드 ZIP 58,946,317바이트, SHA-256 `319C275393D3715CD9D1CF9E932BAEA067DF6E42C4B8627E59E06C4060D94ED5`. Draft의 SHA256SUMS.txt 및 인계값과 일치. ZIP CRC와 241개 파일을 확인했다.
- 내부 EXE SHA-256 `DBB96BD934D5B2964B873F3C97B3E7E955E462890A092878A3FBBB73BD4C19B4`. 인계값과 일치. PE 제품명 Sprite Pivot, 제품·파일 버전 0.4.0. 실제 기동 및 정상 종료를 확인했고 로그에 `qt.start`, `qt.exit`와 종료 코드 0이 남았다.

## 실제 도움말

메인 창의 ‘도움말’ 버튼을 라이트와 다크에서 각각 한 번 눌렀다. 두 테마 모두 창이 열리고 아래 다섯 탭을 선택할 수 있었으며, 닫기 버튼으로 메인 창에 복귀했다. [Hub 이슈 #7](https://github.com/rodetoast/southpaw-development-hub/issues/7)

| 탭 | 라이트 | 다크 |
| --- | --- | --- |
| 시작하기 | 밝은 캔버스와 체크무늬. 원본, 피봇 예시 및 기준점 표시 | 어두운 캔버스와 체크무늬. 같은 예시와 기준점 표시 |
| 피봇 · 위치 이동 | 원본·피봇·오른쪽 5px 이동의 세 그림과 밝은 캔버스 표시 | 같은 세 그림과 어두운 캔버스 표시 |
| 레이어 · 프레임 | 레이어·태그 표, 선택 표시, 프레임 슬라이더와 설명 표시 | 다크 테마로 같은 표·슬라이더·설명 표시 |
| 저장 · 이력 | 보정 예상과 저장된 결과 예시, 이력 카드 및 설명 표시 | 같은 예시가 어두운 캔버스에 표시되고 이력 카드와 설명을 확인 |
| 단축키 · 진단 | 단축키, Aseprite 연결 및 진단 안내 표시 | 다크 테마로 같은 안내 표시 |

대표 화면은 [시작하기 라이트](light-start.jpg) · [시작하기 다크](dark-start.jpg) · [저장·이력 라이트](light-save-help.jpg) · [저장·이력 다크](dark-save-help.jpg).

## 추가 확인과 재사용 범위

- 합성 PNG 복사본 한 개를 만들고 ‘저장된 결과 · 파일에서 읽음’ 상태로 표시했다. 라이트에서 다크로 바꾸자 바깥 배경과 체크무늬가 함께 바뀌었고, 읽어 온 이미지와 16× 배율이 유지됐다. 원본 SHA-256은 시험 전후 동일했다. [실제 저장본 라이트](light-saved-result.jpg) · [실제 저장본 다크](dark-saved-result.jpg)
- Windows 작업 표시줄에서 실행 중인 Sprite Pivot의 전용 아이콘을 눈으로 확인했다. 계정 정보와 최근 항목이 함께 표시되는 화면은 검증 자료에서 제외했다.
- 처리 기능, 설치 엔진, 업데이트, 시험용 바로가기 및 설정 보존은 RC1·RC2 결과를 재사용했다. Aseprite 저장본 패널, 배포 런처 GUI 및 직원용 Bootstrap 바로가기 실사용, 전체 회귀 및 운영 배포는 이번 검증 범위 밖이다. [RC1 기록](https://github.com/rodetoast/Pivot-Fixer/blob/eede2e5b4a0532e3313465070aada90a3a4c9b01/docs/RELEASE_CANDIDATE_v0.4.0.md) · [RC2 독립 검증](https://github.com/rodetoast/Pivot-Fixer/blob/cbcad25997edb8dee5d9ba069420a6c36aa0c46b/docs/ui-reviews/release-candidate-v0.4.0-rc2-independent/README.md)

STL V2 최종 배포 검수에 인계한다. 운영 버전은 v0.3.3이다.
