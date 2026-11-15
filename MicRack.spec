# PyInstaller recipe for the Windows build.
#   python -m PyInstaller --noconfirm MicRack.spec   ->  dist\MicRack\MicRack.exe
from PyInstaller.utils.hooks import collect_all

datas = [("ui", "ui"), ("micrack/bin", "micrack/bin")]
binaries = []
hiddenimports = ["micrack.vst_editor"]
for pkg in ("pedalboard", "sounddevice"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["app.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "PIL", "IPython", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MicRack",
    icon="assets/icon.ico",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MicRack", upx=False)
