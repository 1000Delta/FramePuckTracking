# Build the XAML host and single-file desktop app together using build-windows.ps1.
from pathlib import Path
import os
import subprocess

project = Path(SPECPATH)
askpass = project / "build/FrameAskPass.exe"
compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
subprocess.run([str(compiler), "/nologo", "/target:winexe", "/codepage:65001",
                "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                "/out:" + str(askpass), str(project / "FrameAskPass.cs")], check=True)
assets = [
    (project / "build/XamlHost.dll", "."),
    (askpass, "."),
    (project / "run-frame.sh", "."),
    (project / "frame/control_client.py", "frame"),
    (project / "frame/setup_frame.py", "frame"),
    (project / "build/controller-utils-v0.4.2/packaging/bootstrap.py", "build/controller-utils-v0.4.2/packaging"),
    (project / "frame/native_probe.py", "frame"),
    (project / "frame/puck_camera_runtime.py", "frame"),
    (project / "build/controller-utils-v0.4.2/tools/frame_camera_worker.py", "build/controller-utils-v0.4.2/tools"),
    (project / "build/controller-utils-v0.4.2/tools/frame_palm_bootstrap.py", "build/controller-utils-v0.4.2/tools"),
    (project / "build/controller-utils-pc-puck-arm64", "build"),
    (project / "UPSTREAM-LICENSE", "licenses"),
    (project / "build/controller-utils-v0.4.2/third_party/openvr/LICENSE", "licenses/openvr"),
]
a = Analysis([str(project / "desktop.py")], datas=[(str(path), dest) for path, dest in assets])
pyz = PYZ(a.pure)
from PyInstaller.utils.win32.winmanifest import _DEFAULT_MANIFEST_XML
manifest = _DEFAULT_MANIFEST_XML.replace(b"<application>", b'<application><maxversiontested Id="10.0.19041.0"/>')
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="FramePuckTracking",
          manifest=manifest.decode(), console=False, upx=False)
