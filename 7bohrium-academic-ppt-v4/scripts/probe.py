"""Discover a case's local PPTX converter and available PDF inspection tools."""
import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path


def office_entry(data):
    if isinstance(data, dict):
        if "office-renderer" in data:
            return data["office-renderer"]
        if "office-renderer" in (data.get("name"),data.get("id")):
            return data
        data = list(data.values())
    if isinstance(data, list):
        for child in data:
            result = office_entry(child)
            if result:
                return result


def manifest_entry(path):
    raw = path.read_text(encoding="utf-8-sig")
    try:
        import yaml
    except ImportError:
        pass
    else:
        return office_entry(yaml.safe_load(raw))
    try:
        return office_entry(json.loads(raw))
    except ValueError:
        lines = raw.splitlines()
        for i,line in enumerate(lines):
            if re.fullmatch(r"\s*(?:-\s*)?(?:(?:name|id):\s*)?['\"]?office-renderer['\"]?:?\s*",line):
                indent = len(line)-len(line.lstrip())
                result = {}
                for child in lines[i+1:]:
                    if child.strip() and len(child)-len(child.lstrip())<=indent:
                        break
                    key,sep,val = child.strip().partition(":")
                    if sep and key in {"argv","command","entry","path"}:
                        val = val.strip()
                        result[key] = json.loads(val) if val.startswith("[") else val.strip("'\x22")
                return result


def command(entry, parent):
    if isinstance(entry,dict):
        entry = next((entry[k] for k in ("argv","command","entry","path") if entry.get(k)),None)
    if isinstance(entry,str):
        entry = [entry] if (parent/entry).is_file() or shutil.which(entry) else shlex.split(entry)
    if not isinstance(entry,list) or not entry or not all(isinstance(v,str) for v in entry):
        return []
    local = parent/entry[0]
    exe = str(local.resolve()) if local.is_file() and os.access(local,os.X_OK) else shutil.which(entry[0])
    if not exe:
        return []
    if len(entry)==1:
        if Path(exe).stem.lower() in {"soffice","libreoffice"}:
            return [exe,"--headless","--convert-to","pdf:impress_pdf_Export","--outdir","{outdir}","{input}"]
        if Path(exe).stem.lower()=="unoconv":
            return [exe,"-f","pdf","-o","{output}","{input}"]
    joined = " ".join(entry[1:])
    return [exe,*entry[1:]] if "{input}" in joined and ("{output}" in joined or "{outdir}" in joined) else []


def probe(case, out):
    folder = case.resolve().parent
    manifest = next((p for p in (folder/"environment/resources.yaml",folder/"resources.yaml",
                                  Path("/input/environment/resources.yaml")) if p.is_file()),None)
    argv, issues, how = [], [], None
    if manifest:
        try:
            argv = command(manifest_entry(manifest),manifest.parent)
        except Exception as exc:
            issues.append(f"{manifest}: {exc}")
        if argv:
            how = "resources.yaml"
        else:
            issues.append("manifest has no usable office-renderer command")
    if not argv:
        for value in (os.getenv("OFFICE_RENDERER"),os.getenv("SOFFICE"),"soffice","libreoffice","unoconv","office-renderer"):
            if value:
                argv = command(value,Path.cwd())
                if argv:
                    how = "local executable"
                    break
    hints = []
    if not argv:
        found = shutil.which("office-renderer")
        if not found:
            found = next((p for p in ("/usr/local/bin/office-renderer","/usr/bin/office-renderer",
                                      "/opt/office-renderer/bin/office-renderer","/opt/bin/office-renderer")
                          if Path(p).is_file()), None)
        if found:
            sample = json.dumps({"name":"office-renderer","argv":[found,"{input}","{output}"]},ensure_ascii=False)
            hints.append(f"office-renderer present at {found}. Read its --help and adjust the arguments. "
                         f"Example --renderer-config JSON: {sample}")
        else:
            hints.append("no office-renderer command on PATH or in the usual prefixes")
    if not argv and sys.platform=="win32" and importlib.util.find_spec("win32com"):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,"PowerPoint.Application"):
                argv = [sys.executable,"-B",str(Path(__file__).with_name("render.py").resolve()),
                        "--powerpoint-worker","{input}","{output}"]
                how = "PowerPoint COM registration"
        except OSError:
            pass
    if argv:
        hints = []
    have_pdf = importlib.util.find_spec("pymupdf") is not None
    raster = shutil.which("pdftoppm") or shutil.which("pdftocairo")
    record = {"resources":str(manifest) if manifest else None,"issues":issues+hints,
              "office_renderer":{"found":bool(argv),"how":how,"argv":argv},
              "pdf_text":{"found":have_pdf or bool(shutil.which("pdftotext")),"pdftotext":shutil.which("pdftotext")},
              "fonts":{"fc_list":shutil.which("fc-list")},
              "limits":{"pdf_figure_crop":have_pdf,"rasterize_pdf":have_pdf or bool(raster)}}
    out.mkdir(parents=True,exist_ok=True)
    config = out/"renderer-config.json"
    if argv:
        config.write_text(json.dumps({"name":how,"argv":argv,"try_local_on_failure": how=="resources.yaml"},
                                     ensure_ascii=False,indent=2),encoding="utf-8")
    else:
        config.unlink(missing_ok=True)
    (out/"probe.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding="utf-8")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case",type=Path,required=True)
    parser.add_argument("--out",type=Path,default=Path.cwd())
    args = parser.parse_args()
    print(json.dumps(probe(args.case,args.out),ensure_ascii=False))
