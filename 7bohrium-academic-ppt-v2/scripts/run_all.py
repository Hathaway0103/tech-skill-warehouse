"""Run all checks against one case; retain each available artifact and step outcome."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from deck import write


def run(case, plan, out, work):
    case, plan, out, work = [p.resolve() for p in (case,plan,out,work)]
    # Harbor supplies an existing output root. Choose a new subdirectory for each version.
    out.mkdir(parents=True,exist_ok=True)
    folder = out/"presentation"
    if folder.exists() or (out/"result.json").exists() or (out/"run_all.json").exists():
        raise FileExistsError(f"choose a new output version: {out}")
    work.mkdir(parents=True,exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix="ppt7-",dir=work))
    steps, errors = [], []
    def step(name, script, args, artifact):
        cmd = [sys.executable,"-B",str(Path(__file__).resolve().with_name(script)),*map(str,args)]
        proc = subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",
                              env={**os.environ,"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"})
        steps.append({"name":name,"exit":proc.returncode,"file":str(artifact) if artifact.is_file() else None})
        if proc.returncode:
            detail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()[-10:]
            errors.append({"step":name,"exit":proc.returncode,"detail":detail})
        return proc.returncode
    step("probe","probe.py",["--case",case,"--out",workspace],workspace/"probe.json")
    build = step("build","deck.py",["build",plan,folder],folder/"build_errors.json")
    if folder.is_dir() and (workspace/"probe.json").is_file():
        (folder/"probe.json").write_bytes((workspace/"probe.json").read_bytes())
    if (folder/"deck.pptx").is_file():
        config = workspace/"renderer-config.json"
        render_args = [folder/"deck.pptx",folder/"preview"]
        if config.is_file() and not os.environ.get("PPT_RENDERER_CONFIG"):
            render_args += ["--renderer-config",config]
        step("check-content","deck.py",["check-content",folder],folder/"page_content.json")
        step("verify","verify.py",["--folder",folder],folder/"verify.json")
        step("render","render.py",render_args,folder/"preview/render.json")
        step("audit","audit.py",["--folder",folder],folder/"audit.json")
    else:
        for name in ("check-content","verify","render","audit"):
            steps.append({"name":name,"skipped":"no deck"})
    if folder.is_dir():
        step("pack","pack.py",["--case",case,"--folder",folder,"--out",out/"result.json"],out/"result.json")
    if (out/"result.json").is_file():
        step("check-result","deck.py",["check-result",case,out/"result.json"],out/"result.json")
    status = "failed" if build==1 or not (folder/"deck.pptx").is_file() else ("partial" if errors else "completed")
    write(out/"run_all.json",{"status":status,"steps":steps,"errors":errors,
          "result":"result.json" if (out/"result.json").is_file() else None})
    print(json.dumps({"status":status,"output":str(out)},ensure_ascii=False))
    return {"completed":0,"partial":2,"failed":1}[status]


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("case","plan","out","work"):
        parser.add_argument("--"+name,type=Path,required=True)
    args = parser.parse_args()
    raise SystemExit(run(args.case,args.plan,args.out,args.work))
