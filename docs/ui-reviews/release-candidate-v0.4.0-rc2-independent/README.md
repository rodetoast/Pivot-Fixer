# (2) Sprite Pivot v0.4.0 RC2 독립 Windows 배포 검증

2026-12-10 KST. Windows 11 26H2 빌드 26300.10248, ko-KR. 시험용 설치, 설정 및 합성 파일을 분리했다. 화면 검증은 Windows 자동 클릭과 키 입력으로 수행했다.

**판정은 수정 후 재검증.** 패키지는 정상 실행·종료하고 작업 화면의 테마는 정상 반영·복원된다. 도움말 창이 열리지 않는다.

## 패키지와 독립 실행

- release_id `0.4.0-rc2-de8bb25`, 빌드 `de8bb2569de90c5a2924c0a93d9ce932256ef010`. [인계 문서](https://github.com/rodetoast/Pivot-Fixer/blob/eede2e5b4a0532e3313465070aada90a3a4c9b01/docs/RELEASE_CANDIDATE_v0.4.0_RC2.md)
- 기존 GitHub 인증으로 Draft 자산과 SHA256SUMS를 내려받았다. ZIP 58,945,684바이트, SHA-256 `15D7380E0718257D5D7742317F5D675274583489FCF47A8180A62B071946FCC1`. 내부 EXE SHA-256 `B68CA459D9A35BBA541D6D35BE897ACF155E0963615DF9561DFBD33DB64C0467`. 인계값과 일치했고 ZIP CRC 및 241개 파일을 확인했다.
- 추출한 실제 `Pivot_Fixer_v0.3.3/Pivot_Fixer_v0.3.3.exe`를 지정 작업 디렉터리에서 열었다. PE 제품명·파일 설명은 Sprite Pivot, 제품·파일 버전은 0.4.0이었다. 독립 실행과 재실행 후 정상 종료 로그의 종료 코드는 0이었다.

## 화면과 테마

- 깨끗한 미연결 프로필에 초기 연결 안내가 표시됐다. 실행 경로가 없을 때 자동 찾기·실행 파일 선택을 안내했고, ‘나중에 설정 · PNG 작업 시작’으로 합성 PNG를 열어 원본과 보정 예상을 표시했다. [미연결 안내](01-unconnected.jpg)
- PNG에서 다크→라이트 전환 시 원본 및 보정 예상의 외부 배경·체크무늬·경계·기준점이 갱신되고 표시 이미지와 16× 배율이 유지됐다. 저장·종료 후 다시 실행하자 라이트와 빈 미리보기 안내가 첫 화면부터 표시됐다. [다크](02-dark-png.jpg) · [라이트](03-light-png.jpg) · [재실행](04-light-restart.jpg)
- 실제 Steam Aseprite 1.3.18.6과 합성 1프레임 파일로 Aseprite 모드의 두 캔버스도 확인했다. 라이트→다크 전환 후 이미지, 11× 배율과 F1/1이 유지됐다. EXE 로그에서 호스트 CLI 결과 `HOST_OK`, 종료 코드 0을 확인했다. 다중 프레임 및 이동 위치의 보존은 미검증이다.
- Windows Alt+Tab 목록에서 제목 Sprite Pivot과 전용 아이콘을 확인했다. 작업 표시줄 자체의 제품명·아이콘은 미검증이다. 다른 앱이 포함된 Alt+Tab 원본 화면은 로컬 증거로 보관했다.

## 런처 업데이트와 설정

- 공개 Rod18에서 받은 실제 운영 v0.3.3 ZIP과 Draft의 RC2 ZIP으로 격리 환경을 만들었다. Southpaw Tools Launcher의 설치 엔진과 바로가기 실행 함수를 사용했다. 시험 카탈로그 두 개는 임시 키로 서명하고 독립 로컬 공급자로 전달했다. 원격 카탈로그, 정식 서명 경로, 배포 런처 GUI 및 기존 직원 Bootstrap 바로가기는 이 시험에서 사용하지 않았다. [런처 소스 기준](https://github.com/rodetoast/creative-group-launcher/commit/5115507c62b70ff6328052c88bd2e04b147a964d)
- v0.3.3 설치 뒤 RC2 Qt 필수 경로 12개로 업데이트했다. 활성 release_id와 실행 EXE 해시를 재검증했다. 갱신 전에 만든 동일 시험용 Windows `.lnk`로 두 버전을 실제 실행했고 바로가기 해시는 유지됐다. [갱신 전](05-shortcut-before.jpg) · [갱신 후](06-shortcut-after.jpg)
- 기존 사용자 JSON과 EXE 옆·`_internal`의 합성 레거시 JSON 두 개가 해시 기준으로 보존됐다. RC2에서 사용자 JSON의 라이트 테마가 상충하는 레거시 다크 값보다 우선했다. 사용자 JSON 부재 시 레거시 우선순위는 이번에 재시험하지 않았다.

## 결함 재현과 원인

1. 무결성을 확인한 RC2 EXE를 실행한다. 최초 안내가 뜨면 PNG 작업으로 계속한다.
2. 메인 창 우상단 ‘도움말’을 클릭한다.
3. 기대 결과는 현재 테마의 도움말 창과 예시다. 실제로는 라이트·다크 모두 버튼에 포커스만 이동하고 도움말 창이 생성되지 않았다. 메인 창은 계속 사용할 수 있었다.
4. 빌드 소스의 `show_help()`는 첫 페이지를 구성하면서 정적 메서드 `add_help_example(layout, index)`를 호출한다. 이 메서드의 `PixelCanvas(dark=self.dark_theme)`가 정의되지 않은 `self`를 참조한다. 실제 EXE에서 확인한 증상과 별도로, 빌드 소스에서 해당 메서드를 추출해 UI 인자만 대체한 단독 호출에서 `NameError: name 'self' is not defined`를 재현했다. [정적 메서드](https://github.com/rodetoast/Pivot-Fixer/blob/de8bb2569de90c5a2924c0a93d9ce932256ef010/pivot_qt.py#L3145) · [오류 위치](https://github.com/rodetoast/Pivot-Fixer/blob/de8bb2569de90c5a2924c0a93d9ce932256ef010/pivot_qt.py#L3203)

RC1의 처리 엔진, PNG/Aseprite 저장과 원본 보호, 기존 UI/UX 결과를 재사용했다. RC2 저장본 패널의 테마와 전체 회귀는 재실행하지 않았다. 제품 코드, 후보 바이너리 및 운영 배포에는 변경이 없다. [RC1 검증 기록](https://github.com/rodetoast/Pivot-Fixer/blob/eede2e5b4a0532e3313465070aada90a3a4c9b01/docs/RELEASE_CANDIDATE_v0.4.0.md)
