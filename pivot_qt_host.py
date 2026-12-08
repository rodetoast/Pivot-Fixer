"""Shared Aseprite connection card for onboarding and preferences."""
from datetime import datetime
import os

from PySide6.QtCore import QFileInfo, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QFileIconProvider, QFrame,
                               QHBoxLayout, QLabel, QPushButton, QStyle, QVBoxLayout)

from pivot_aseprite import AsepriteEngine
from pivot_playback import stamp


def host_icon(path):
    if os.name == "nt" and hasattr(QImage, "fromHICON"):
        import ctypes
        icon = ctypes.c_void_p()
        try:
            if ctypes.windll.shell32.ExtractIconExW(ctypes.c_wchar_p(path), 0, ctypes.byref(icon), None, 1):
                image = QImage.fromHICON(icon.value)
                if not image.isNull():
                    return QPixmap.fromImage(image.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio))
        except (AttributeError, OSError, TypeError, ValueError):
            pass
        finally:
            if icon.value:
                ctypes.windll.user32.DestroyIcon(icon)
    return QFileIconProvider().icon(QFileInfo(path)).pixmap(32, 32)


class HostCard(QFrame):
    saved = Signal()

    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        self.ticket = 0
        self.verified = None
        self.candidate = ""
        outer = QVBoxLayout(self)
        info = QFrame()
        info.setProperty("panel", True)
        card = QVBoxLayout(info)
        heading = QHBoxLayout()
        self.icon = QLabel()
        heading.addWidget(self.icon)
        identity = QVBoxLayout()
        product = QLabel("Aseprite")
        product.setProperty("role", "heading")
        identity.addWidget(product)
        self.version = QLabel()
        identity.addWidget(self.version)
        heading.addLayout(identity, 1)
        card.addLayout(heading)
        self.path = QLabel()
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        self.path.setWordWrap(True)
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.addWidget(self.path)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        card.addWidget(self.status)
        outer.addWidget(info)
        discover = QPushButton("자동 찾기")
        discover.setToolTip("등록된 실행 경로와 알려진 설치 위치에서 Aseprite.exe를 찾습니다.")
        discover.clicked.connect(self.discover)
        select = QPushButton("실행 파일 선택")
        select.setToolTip("사용할 Aseprite.exe를 지정합니다. 확인 전에는 기존 설정을 바꾸지 않습니다.")
        select.clicked.connect(self.select)
        self.copy = QPushButton("경로 복사")
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.candidate))
        choices = QHBoxLayout()
        for widget in (discover, select, self.copy):
            choices.addWidget(widget)
        outer.addLayout(choices)
        self.test = QPushButton("연결 테스트")
        self.test.setToolTip("CLI에서 --version만 읽습니다. 작업 파일이나 보안 설정을 바꾸지 않습니다.")
        self.test.clicked.connect(self.probe)
        outer.addWidget(self.test)
        self.commit = QPushButton("연결 설정 저장")
        self.commit.setProperty("role", "primary")
        self.commit.clicked.connect(self.save)
        outer.addWidget(self.commit)
        self.set_candidate(workspace.host or "")

    def cancel(self):
        self.ticket += 1

    def set_candidate(self, path):
        self.cancel()
        self.candidate = path
        self.verified = None
        found = AsepriteEngine.validate_aseprite_path(path)
        self.icon.setPixmap(host_icon(path) if found else self.style().standardIcon(
            QStyle.StandardPixmap.SP_ComputerIcon).pixmap(32, 32))
        self.path.setText(path or "실행 파일 경로 없음")
        self.path.setToolTip(path)
        self.version.setText("버전 미확인")
        self.status.setText("실행 경로 발견 · 실행 미확인" if found else
                            "미연결 · 자동 찾기 또는 실행 파일 선택을 이용하세요.")
        saved = self.workspace.host_probe
        if found and saved and path == self.workspace.host:
            try:
                if stamp(path) == saved[0]:
                    self.version.setText(saved[1])
                    self.status.setText("연결 확인 완료 · 현재 세션에서 검증한 설정")
            except OSError:
                pass
        self.copy.setEnabled(bool(path))
        self.test.setEnabled(found)
        self.commit.setEnabled(False)

    def discover(self):
        path = self.workspace.find_host()
        if path:
            self.set_candidate(path)
        else:
            self.status.setText("자동으로 찾지 못했습니다. 실행 파일을 직접 선택하세요.")

    def select(self):
        path, _ = QFileDialog.getOpenFileName(self, "Aseprite 실행 파일", "", "Aseprite (*.exe)")
        if path:
            self.set_candidate(path)

    def probe(self):
        if self.workspace.busy:
            self.status.setText("다른 작업이 끝난 뒤 다시 확인하세요.")
            return
        host, ticket = self.candidate, self.ticket
        self.test.setEnabled(False)
        self.commit.setEnabled(False)
        self.verified = None
        self.status.setText("연결 테스트 중…")

        def read_version():
            try:
                before = stamp(host)
                ok, output = AsepriteEngine(host, timeout=10).run_aseprite_cli(["--version"])
                if stamp(host) != before:
                    return False, "실행 파일이 변경되었습니다.", None
            except OSError:
                return False, "실행 파일을 읽을 수 없습니다.", None
            line = output.strip().splitlines()[0][:150] if output.strip() else ""
            verified = ok and line.lower().startswith("aseprite ")
            return verified, line or "버전 응답을 확인할 수 없습니다.", before

        def done(result):
            if ticket != self.ticket:
                return
            ok, value, signature = result
            self.test.setEnabled(True)
            self.commit.setEnabled(ok)
            clock = datetime.now().strftime("%H:%M:%S")
            if ok:
                self.verified = (signature, value)
                self.version.setText(value)
                self.status.setText(f"실행 확인 · {clock} · 아직 설정에 저장하지 않았습니다.")
            else:
                self.status.setText(f"연결 실패 · {clock} · {value}")

        self.workspace.start_action("Aseprite 연결 테스트 중…", read_version, done)

    def save(self):
        if self.verified is None:
            return
        signature, version = self.verified
        try:
            if stamp(self.candidate) != signature:
                raise OSError
        except OSError:
            self.set_candidate(self.candidate)
            self.status.setText("실행 파일이 바뀌었습니다. 연결 테스트를 다시 실행하세요.")
            return
        if not self.workspace.persist_host(self.candidate):
            self.status.setText("설정 저장 실패 · 기존에 연결된 경로는 유지됩니다.")
            return
        self.commit.setEnabled(False)
        self.status.setText("연결 확인 완료 · 설정 저장 완료")
        self.workspace.host_probe = (signature, version)
        self.workspace.set_status(f"{version} · 연결 설정 저장 완료", "success")
        self.saved.emit()
