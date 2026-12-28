"""Makes "NLHouseFinder.exe" (runs without Python) and a zip to share with the .exe and start.bat in it."""
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "build"
NAME = "NLHouseFinder"
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "pyinstaller"], check=True)
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "ERROR", "--name", NAME, "--console", "--onefile",
                "--add-data", f"{HERE / 'static'};static", "--exclude-module", "tkinter", "--distpath", HERE,
                "--workpath", OUT / "work", "--specpath", OUT, HERE / "app.py"], check=True)
files = [HERE / f for f in (f"{NAME}.exe", "start.bat", "README.md", "requirements.txt")]
files += [p for p in sorted(HERE.glob("*.py")) if p.name != "build.py"] + sorted((HERE / "static").iterdir())
with zipfile.ZipFile(HERE / f"{NAME}.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(f, Path(NAME) / f.relative_to(HERE))
print(f"{NAME}.zip")
