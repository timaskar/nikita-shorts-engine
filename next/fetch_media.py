"""Fetch the original episode media bank, verify each member and extract it."""
import argparse
import hashlib
import json
import shutil
import tempfile
import urllib.request
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

BASE = Path(__file__).resolve().parent

def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def members(manifest):
    for entry in manifest["files"]:
        path = PurePosixPath(entry["path"])
        if path.is_absolute() or ".." in path.parts or path.parts[0] not in {"assets", "audio"}:
            raise ValueError(f"Unexpected media path {path}")
        yield str(path), entry["sha256"]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", choices=("huang", "gaia"))
    parser.add_argument("--archive", type=Path, help="Use a previously downloaded episode media ZIP")
    args = parser.parse_args()
    folder = BASE / args.episode
    manifest = json.loads((folder / "media-lock.json").read_text(encoding="utf-8"))
    expected = dict(members(manifest))
    todo = [name for name, digest in expected.items() if not (folder / name).is_file()
            or file_hash(folder / name) != digest]
    if not todo:
        print("Все исходники проверены.")
        return
    with tempfile.TemporaryDirectory(prefix="gaia-media-") as directory:
        archive = args.archive
        if archive is None:
            archive = Path(directory) / "media.zip"
            request = urllib.request.Request(manifest["url"], headers={"User-Agent": "nikita-shorts-engine/3"})
            print("Загружаю исходники из публичного релиза…", flush=True)
            with urllib.request.urlopen(request, timeout=180) as source, archive.open("wb") as target:
                shutil.copyfileobj(source, target, 1024*1024)
        with ZipFile(archive) as package:
            for name in todo:
                destination = folder / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                scratch = tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".restore-", delete=False)
                stage = Path(scratch.name)
                try:
                    with scratch, package.open(name) as source:
                        shutil.copyfileobj(source, scratch, 1024*1024)
                    if file_hash(stage) != expected[name]:
                        raise ValueError(f"Ошибка контрольной суммы {name}")
                    stage.replace(destination)
                finally:
                    stage.unlink(missing_ok=True)
    print(f"Готово. Проверено файлов: {len(expected)}.")

if __name__ == "__main__":
    main()
