from pathlib import Path

root = Path(SPECPATH)
# Keep the relative executable path stable for existing launcher shortcuts.
bundle_name = "Pivot_Fixer_v0.3.3"
datas = [
    (str(root / "assets" / "fonts" / "PretendardVariable.ttf"), "assets/fonts"),
    (str(root / "assets" / "fonts" / "Pretendard-OFL.txt"), "assets/fonts"),
    (str(root / "assets" / "qt" / "*.svg"), "assets/qt"),
    (str(root / "assets" / "product" / "sprite-pivot.png"), "assets/product"),
    (str(root / "assets" / "product" / "sprite-pivot.ico"), "assets/product"),
]

a = Analysis(
    [str(root / "pivot_qt.py")],
    pathex=[str(root)],
    datas=datas,
    hiddenimports=["PySide6.QtSvg"],
    excludes=["tkinter", "tkinterdnd2"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=bundle_name,
    console=False,
    upx=False,
    icon=str(root / "assets" / "product" / "sprite-pivot.ico"),
    version=str(root / "packaging" / "sprite-pivot-version.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name=bundle_name, upx=False)
