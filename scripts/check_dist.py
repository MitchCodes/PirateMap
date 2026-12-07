"""Check archive content and bundled initialization templates."""
from pathlib import Path
import tarfile
import zipfile

root = Path(__file__).resolve().parents[1]
artifacts = list((root / "dist").glob("*.whl")) + list((root / "dist").glob("*.tar.gz"))
assert artifacts, "Build packages first"
for path in artifacts:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            assert "piratemap/templates/config.example.yaml" in names
            assert "piratemap/templates/.env.example" in names
            for asset in ("index.html", "dashboard.css", "dashboard.js", "portal.css", "portal.js"):
                assert "piratemap/web/" + asset in names
            assert 'piratemap/data/researched-models.json' in names
            assert 'piratemap/data/local-classification.json' in names
    else:
        with tarfile.open(path) as archive:
            names = archive.getnames()
    for name in names:
        parts = Path(name).parts
        assert not set(parts) & {".env", "config.yaml", "auth.json", "access-token", ".git", ".venv", "state", "backups"}, name
        assert Path(name).name not in {"verification.json", "deploy.py", "fetch_artifacts.py"}, name
    print(f"Checked {path.name}: {len(names)} entries")
