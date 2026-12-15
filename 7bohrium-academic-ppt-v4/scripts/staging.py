"""Prepare outputs privately, then archive and replace only the generated files."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4


@contextmanager
def staging_directory(parent):
    stage = parent.resolve() / f".talk-{uuid4().hex}"
    stage.mkdir(parents=True)
    try:
        yield stage
    finally:
        if stage.is_dir():
            shutil.rmtree(stage)


def _generated(folder, kind):
    """Never claim arbitrary files in an existing presentation or preview directory."""
    def marker(name, field):
        try:
            data = json.loads((folder/name).read_text(encoding="utf-8-sig"))
            return isinstance(data, dict) and field in data
        except (ValueError, OSError):
            return False

    if kind == "delivery":
        if marker("run_all.json", "steps"):
            yield "run_all.json"
            yield "result.json"
            report = json.loads((folder/"run_all.json").read_text(encoding="utf-8-sig"))
            if "generated_files" in report:
                # Only claim recognized files that were published by our last run.
                owned = set(report["generated_files"])
                for mode in ("build", "render"):
                    for name in _generated(folder, mode):
                        if name in owned:
                            yield name
            else:
                # v3 deliveries kept their build and preview under presentation/.
                for name in _generated(folder/"presentation", "build"):
                    yield "presentation/" + name
    elif kind == "build" and marker("run.json", "build"):
        build_record = json.loads((folder/"run.json").read_text(encoding="utf-8-sig"))
        yield "presentation.pptx" if build_record.get("deck_file") == "presentation.pptx" else "deck.pptx"
        yield from ("plan.used.json", "evidence.json", "changes.json",
                    "build_errors.json", "run.json", "probe.json", "verify.json", "page_content.json",
                    "pack_report.json", "audit.json")
        for name in _generated(folder/"preview", "render"):
            yield "preview/" + name
    elif kind == "render" and marker("render.json", "pptx_sha256"):
        yield "render.json"
        yield "slides.pdf"
        for image in folder.glob("slide-*.png"):
            if re.fullmatch(r"slide-\d+\.png", image.name):
                yield image.name


def publish(stage, out, kind, work=None, failed=False):
    """Keep other files intact, including inputs. Restore displaced files on a publish error."""
    work = work or out.parent
    out.mkdir(parents=True, exist_ok=True)
    lock = out/".ppt7-publishing"
    lock.mkdir()
    saved, installed = [], []
    archive = None
    try:
        new = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()
               and not any(k.startswith(".talk-") for k in p.relative_to(stage).parts)}
        old = {name for name in _generated(out, kind) if (out/name).is_file()}
        for name in new | old:
            path = out/name
            for part in (path, *path.parents):
                if part == out:
                    break
                if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
                    raise ValueError(f"linked output path: {part}")
            if path.exists() and name not in old:
                raise FileExistsError(f"unrecognized output file, choose another directory: {path}")
        if failed and old:
            diagnostic = work/f"failed-{uuid4().hex}"
            shutil.move(str(stage), str(diagnostic))
            return None, diagnostic
        if old:
            archive = work/f"archive-{uuid4().hex}"
            archive.mkdir(parents=True)
        if kind == "delivery":
            report = stage/"run_all.json"
            data = json.loads(report.read_text(encoding="utf-8"))
            data["archived"] = archive.name if archive else None
            report.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
        for name in sorted(old):
            target = archive/name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.move(str(out/name), str(target))
            saved.append(name)
        # Publish the root result last. The stage is on the target filesystem.
        for name in sorted(new, key=lambda n: (n == "result.json", n)):
            dest = out/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            (stage/name).replace(dest)
            installed.append(name)
    except BaseException:
        for name in reversed(installed):
            (out/name).replace(stage/name)
        for name in reversed(saved):
            shutil.move(str(archive/name), str(out/name))
        raise
    finally:
        lock.rmdir()
    return archive, None
