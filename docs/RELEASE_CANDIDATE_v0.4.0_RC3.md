# Sprite Pivot v0.4.0 RC3

2026-12-10 KST. 도움말 결함의 독립 Windows 재검증용 후보. 운영 버전은 v0.3.3이다. [Hub 이슈 #7](https://github.com/rodetoast/southpaw-development-hub/issues/7)은 독립 재검증 전까지 열어 둔다.

| 항목 | 값 |
| --- | --- |
| 빌드 소스 | [04fb65845f1249b785d28ad955144e432b36f26a](https://github.com/rodetoast/Pivot-Fixer/commit/04fb65845f1249b785d28ad955144e432b36f26a) |
| 표시명 및 버전 | Sprite Pivot · v0.4.0 |
| app_id / release_id | `pivot-fixer` / `0.4.0-rc3-04fb658` |
| ZIP | `pivot-fixer--0.4.0-rc3-04fb658.zip` · 58,946,317 bytes |
| ZIP SHA-256 | `319C275393D3715CD9D1CF9E932BAEA067DF6E42C4B8627E59E06C4060D94ED5` |
| EXE SHA-256 | `DBB96BD934D5B2964B873F3C97B3E7E955E462890A092878A3FBBB73BD4C19B4` |
| EXE / 작업 디렉터리 | `Pivot_Fixer_v0.3.3/Pivot_Fixer_v0.3.3.exe` / `Pivot_Fixer_v0.3.3` |
| 패키지 | Windows x64 `onedir` · 241개 파일 · [기존 필수/보존 경로](RELEASE_CANDIDATE_v0.4.0.md#빌드-및-호환성) |

## 수정 및 검증

- RC2의 정적 `add_help_example()`이 정의되지 않은 `self.dark_theme`를 참조하던 문제를 인스턴스 메서드로 바꿨다. 기존 연결, [승인 팔레트](design-references/preview-theme-rc2/README.md), 레이아웃, 앱 식별자, 버전, 설정과 저장 코드는 그대로다.
- 수정 전 Qt 버튼 시험에서 양쪽 테마 모두 `NameError`와 대화상자 미표시가 재현됐다. 수정 후 개발 PC의 Windows Qt 백엔드에서 동일한 도움말 버튼으로 라이트·다크 각각 5개 탭의 표시를 확인했다. 두 테마에서 예시 캔버스 7개의 실제 렌더링 배경과 체크무늬, 경계·기준점·빈 문구 팔레트가 일치했다. 실행: `python -m unittest discover -s tests -p test_qt_workspace.py -k help_button_opens_all_tabs_in_both_themes -v`.
- 기존 `Sprite_Pivot_Qt.spec`으로 빌드했다. ZIP CRC, ZIP 내 EXE 해시, PE 제품명·버전 확인. 로컬 RC1·RC2 ZIP과 EXE 4개 모두 기존 해시와 같고 RC2 원격 Draft도 유지했다. RC1의 처리·저장·원본 보호와 [RC2 독립 검증의 설치 엔진·설정 보존 결과](https://github.com/rodetoast/Pivot-Fixer/blob/cbcad25997edb8dee5d9ba069420a6c36aa0c46b/docs/ui-reviews/release-candidate-v0.4.0-rc2-independent/README.md)를 재사용했다. 전체 회귀 및 화면 캡처는 하지 않았다. **실제 패키징된 RC3 EXE의 도움말은 독립 PC 재검증 대기 중이다.**

## 인증 제한 운송

[시험 운송 전용 Draft](https://github.com/rodetoast/creative-group-trial-releases/releases/tag/untagged-6041f1ceb18193be9790) ID `476261864`. [ZIP 자산](https://api.github.com/repos/rodetoast/creative-group-trial-releases/releases/assets/859028678) · [SHA256SUMS.txt 자산](https://api.github.com/repos/rodetoast/creative-group-trial-releases/releases/assets/859029083). 기존 인증 계정으로 다시 내려받은 ZIP 크기, ZIP SHA-256, 내부 EXE SHA-256이 모두 일치했다. 비인증 ZIP 요청은 404였다. 시험 Latest는 작업 전후 `trial-catalog-000011` (ID 448334904)이며, 운영·시험 카탈로그 및 정식 Release는 변경하지 않았다.

## 독립 PC 인계

1. 인증 계정으로 RC3 ZIP을 받아 위 크기와 해시를 확인한다. 격리된 시험 폴더에서 EXE를 실행하며 기존 직원 환경을 바꾸지 않는다.
2. 메인 창의 도움말 버튼으로 대화상자를 열고 시작하기, 피봇·위치 이동, 레이어·프레임, 저장·이력, 단축키·진단 5개 탭을 확인한다. 닫은 뒤 반대 테마로 바꿔 동일하게 확인한다. 시작하기·피봇·위치 이동·저장·이력의 예시에서 배경·체크무늬·기준점이 현재 테마와 일치하는지 본다.
3. 성공/실패를 Hub 이슈 #7에 남긴다. 기존 통과 항목은 재시험하지 않는다. 작업 표시줄 표시, 배포 런처 GUI 및 직원 Bootstrap 바로가기는 이전 보고대로 미검증이다. 독립 확인은 운영 공개 승인이 아니다.
