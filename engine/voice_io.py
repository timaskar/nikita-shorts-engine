"""Portable manifests shared by the speech and word-alignment commands."""
import json
import os
from pathlib import Path
import tempfile


def read_phrases(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    phrases = data.get("phrases") if isinstance(data, dict) else data
    if not isinstance(phrases, list) or not phrases:
        raise ValueError(f"{path}: expected a nonempty array of phrases")
    seen = set()
    for i, phrase in enumerate(phrases, 1):
        if not isinstance(phrase, dict):
            raise ValueError(f"{path}: phrase {i} must be an object")
        key = phrase.get("id")
        if type(key) not in (int, str) or not str(key).strip() or key in seen:
            raise ValueError(f"{path}: invalid or duplicate id at phrase {i}")
        if not isinstance(phrase.get("text"), str) or not phrase["text"].strip():
            raise ValueError(f"{path}: missing text for phrase {key}")
        seen.add(key)
    return phrases


def relative_path(path, directory):
    try:
        return Path(os.path.relpath(path.resolve(), directory.resolve())).as_posix()
    except ValueError:  # Windows cannot express a relative path across drives.
        return str(path.resolve())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                     delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def model_root(local_root, repo, revision, files):
    if local_root is None:
        from huggingface_hub import hf_hub_download
        for name in files:
            cached = Path(hf_hub_download(repo, name, revision=revision))
            if local_root is None:
                # The public inference code imports siblings from the same cache snapshot.
                local_root = cached.parents[len(Path(name).parts) - 1]
    root = Path(local_root).resolve()
    missing = [name for name in files if not (root / name).is_file()]
    if missing:
        raise ValueError(f"Incomplete {repo} in {root}: {', '.join(missing)}")
    return root
