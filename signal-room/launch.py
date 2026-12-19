"""Set up and start Signal Room from an extracted folder with Python 3.12."""
import hashlib
from pathlib import Path
import os
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQUIREMENTS = ROOT / "requirements.txt"
STAMP = ENV / ".signal-room-requirements"


def main():
    if sys.version_info[:2] != (3, 12):
        print("Signal Room needs Python 3.12. You can still open Try Signal Room.html without Python.", file=sys.stderr)
        return 1
    digest = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    try:
        if not PYTHON.is_file():
            print("Creating Signal Room's local Python environment…", flush=True)
            venv.EnvBuilder(with_pip=True).create(ENV)
        if not STAMP.is_file() or STAMP.read_text(encoding="utf-8") != digest:
            print("Installing dependencies. This first step needs internet access.", flush=True)
            subprocess.run([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(REQUIREMENTS)],
                           cwd=ROOT, check=True)
            STAMP.write_text(digest, encoding="utf-8")
        return subprocess.call([str(PYTHON), str(ROOT / "server.py"), "--open-browser"], cwd=ROOT)
    except KeyboardInterrupt:
        return 0
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Setup could not finish: {exc}\nMake sure the ZIP is extracted to a writable folder. "
              "If dependencies failed, check your internet connection and rerun.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
