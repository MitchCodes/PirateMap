"""Check archive content and bundled initialization templates."""
from pathlib import Path
import tarfile
import zipfile
import sys

root = Path(__file__).resolve().parents[1]
directory = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'dist'
artifacts = list(directory.glob("*.whl")) + list(directory.glob("*.tar.gz"))
assert artifacts, "Build packages first"
for path in artifacts:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            assert "piratemap/templates/config.example.yaml" in names
            assert "piratemap/templates/.env.example" in names
            for asset in ("index.html", "portal.css", "portal.js", "motion.css", "motion.js", "inter-latin-400-normal.woff2", "inter-latin-500-normal.woff2", "inter-latin-600-normal.woff2", "inter-latin-700-normal.woff2", "jetbrains-mono-latin-400-normal.woff2", "font-licenses.txt"):
                assert "piratemap/web/" + asset in names
            assert 'piratemap/data/researched-models.json' in names
            assert 'piratemap/data/local-classification.json' in names
            assert 'piratemap/web/dashboard.js' not in names
            assert 'piratemap/web/dashboard.css' not in names
            assert not any('/preview/' in name or name.startswith('tests/') for name in names)
            assert b'piratemap-browser-test-key' not in archive.read('piratemap/web/portal.js')
    else:
        with tarfile.open(path) as archive:
            names = archive.getnames()
    for name in names:
        parts = Path(name).parts
        assert not set(parts) & {".env", "config.yaml", "auth.json", "access-token", ".git", ".venv", "state", "backups"}, name
        assert Path(name).name not in {"verification.json", "deploy.py", "fetch_artifacts.py"}, name
    print(f"Checked {path.name}: {len(names)} entries")
