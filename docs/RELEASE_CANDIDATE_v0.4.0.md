# Sprite Pivot v0.4.0 RC1

2026-12-10 KST. Windows x64 Qt 배포 후보. **운영은 v0.3.3 유지.** 카탈로그 편집, 운영 게시, 직원 설치·업데이트는 수행하지 않았다.

| 항목 | 값 |
| --- | --- |
| 승인된 제품 기준 | `a38791989fe2a87896e37fceb229c7d4442030d3` |
| 실제 빌드 소스 | [e53eb9478fb09d5c988b06920cec16ee64b2a758](https://github.com/rodetoast/Pivot-Fixer/commit/e53eb9478fb09d5c988b06920cec16ee64b2a758) |
| 표시명·버전 | Sprite Pivot · v0.4.0 |
| app_id / release_id | `pivot-fixer` / `0.4.0-rc1-e53eb94` |
| ZIP | `pivot-fixer--0.4.0-rc1-e53eb94.zip` · 58,945,023 bytes |
| ZIP SHA-256 | `E9F716B803AB8CF09EC29FD518C72D1A51B799D6F7C4FE8AE8E26F703B2B51AB` |
| EXE SHA-256 | `74585020A4F77483EECC4E0D5217CC7C2C4A42047205ABCDCEB8AFF2D67CDE8D` |
| ZIP 내부 실행 경로 | `Pivot_Fixer_v0.3.3/Pivot_Fixer_v0.3.3.exe` |
| 작업 디렉터리 | `Pivot_Fixer_v0.3.3` |
| 배포 형식 | `onedir` · 241개 파일, 압축 전 140,057,151 bytes |
| 사용자 자료 | [릴리스 노트](https://github.com/rodetoast/Pivot-Fixer/blob/e53eb9478fb09d5c988b06920cec16ee64b2a758/docs/release-notes/v0.4.0.md) · [런처용 PNG](https://github.com/rodetoast/Pivot-Fixer/blob/e53eb9478fb09d5c988b06920cec16ee64b2a758/assets/product/sprite-pivot.png) · [EXE용 ICO](https://github.com/rodetoast/Pivot-Fixer/blob/e53eb9478fb09d5c988b06920cec16ee64b2a758/assets/product/sprite-pivot.ico) |

## 빌드 및 호환성

Python 3.13.7 x64의 새 가상환경에서 `requirements-qt-release.txt`를 설치한 후, 저장소 루트에서 아래를 실행한다. 승인 후보를 다시 만들거나 덮어쓰기보다 새 후보 번호와 새 출력 경로를 사용한다. 이 구성은 환경을 고정하지만 바이트 단위의 재현성을 보장하지 않는다.

```powershell
python -m pip install -r requirements-qt-release.txt
python -m PyInstaller --distpath dist/qt-v040-rc1 --workpath build/qt-v040-rc1 Sprite_Pivot_Qt.spec
python -m zipfile -c dist/qt-v040-rc1/pivot-fixer--0.4.0-rc1-e53eb94.zip dist/qt-v040-rc1/Pivot_Fixer_v0.3.3
python -m zipfile -t dist/qt-v040-rc1/pivot-fixer--0.4.0-rc1-e53eb94.zip
```

- [Rod 운영 18](https://github.com/rodetoast/creative-group-releases/releases/tag/rodetoast-catalog-000018)·[Toast 운영 9](https://github.com/toast-source/creative-group-releases/releases/tag/production-catalog-000009)의 공개 카탈로그에서 두 채널 모두 v0.3.3, 같은 app_id·실행 경로·작업 디렉터리임을 확인했다. 후보에는 Qt 진입점 `pivot_qt.py`만 패키징한다. 내부 폴더/EXE 파일명은 바로가기 호환성을 위해 유지하며 PE 제품명·버전은 Sprite Pivot 0.4.0이다. Tkinter 소스와 spec, 앱 식별자 코드는 변경하지 않았다.
- 런처 필수 경로는 ZIP 루트 기준으로 교체한다. 각 항목 앞에 `Pivot_Fixer_v0.3.3/_internal/`을 붙인다: `python313.dll`, `PIL`, `PySide6/Qt6Widgets.dll`, `PySide6/Qt6Svg.dll`, `PySide6/plugins/platforms/qwindows.dll`, `PySide6/plugins/iconengines/qsvgicon.dll`, `PySide6/plugins/imageformats/qsvg.dll`, `assets/qt`, `assets/fonts/PretendardVariable.ttf`, `assets/fonts/Pretendard-OFL.txt`, `assets/product/sprite-pivot.png`, `assets/product/sprite-pivot.ico`. 기존 후보의 `_internal/tkinterdnd2` 필수 조건을 그대로 가져오면 Qt ZIP이 거절된다.
- 런처 보존 경로는 작업 디렉터리 기준이며 두 항목을 그대로 유지한다: `pivot_fixer_settings.json`, `_internal/pivot_fixer_settings.json`. 기존 설치 폴더를 옮기지 않는다. 현재 제품의 사용자 설정과 로그는 패키지 밖 `%LOCALAPPDATA%/Southpaw Games/pivot-fixer/`에 유지한다. 레거시는 읽기만 하고, 저장 시 기존 키를 새 사용자 설정에 보존한다. ZIP에는 사용자 설정, 작업 파일, Aseprite 실행 파일을 포함하지 않는다.

## Windows 후보 검증 및 독립 PC 인계

- 실제 ZIP CRC 검사 및 별도 폴더에 추출한 후보 EXE 실행·정상 종료(코드 0). Windows 제목 표시줄 및 설정창의 제품명·아이콘, PE 제품명·버전, 라이트 시작과 다크 전환, SVG 툴 아이콘과 한글 화면 렌더링을 확인했다. Pretendard와 라이선스는 패키지 포함 확인, 글꼴 등록 동작은 별도 Qt 소스 시험에서 확인했다.
- EXE에서 32×32 합성 PNG를 복사 저장했다. 출력은 18×18, 알파 bbox `(5, 0, 14, 9)`. 실제 Aseprite CLI로 32×32 합성 파일을 검사·미리보기·피봇 복사 저장하고 저장본을 다시 읽었다. CLI로 저장본을 PNG로 다시 내보내 알파 bbox `(14, 9, 19, 16)` 확인. 두 입력의 저장 전후 SHA-256이 동일했다. [실제 EXE 화면](ui-reviews/release-candidate-v0.4.0/native-aseprite.jpg).
- 별도 `LOCALAPPDATA`와 EXE 옆 합성 레거시 JSON으로 호스트 경로와 라이트 테마를 읽었다. 다크 설정 저장 후 레거시 JSON의 해시는 동일했고 새 사용자 JSON에 테스트 키와 다크 선택을 확인했다. Qt offscreen `test_product_identity.py` 3개 통과. 기존 엔진 및 UX 시험은 반복하지 않았다.
- 독립 PC에서 ZIP/EXE SHA를 먼저 대조한다. 실제 직원 데이터 대신 시험용 v0.3.3 설치와 복제 설정으로 런처 업데이트, 기존 바로가기 재실행, 레거시 두 위치 이전·기존 사용자 데이터 우선순위, Windows 작업 표시줄 및 Alt+Tab의 새 아이콘과 이름을 확인한다. Aseprite가 없는 환경에서 PNG 및 연결 안내도 확인한다. 이 항목과 운영 카탈로그 서명·게시는 미실시다.
- ZIP은 로컬 `dist/qt-v040-rc1/`에 보관한다. 이 후보에 대해 승인된 인증 제한 전달 경로는 확인되지 않아 바이너리를 업로드하지 않았고, 재다운로드 검증은 대기 중이다. 공개 GitHub에는 소스, 안전한 합성 화면과 이 기록만 등록한다.
