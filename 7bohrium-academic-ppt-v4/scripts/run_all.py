"""Run all checks against one case; refresh the delivery root in place and retain every step outcome."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from deck import read, write
from staging import staging_directory, publish

STEP_TIMEOUT = 300   # seconds allowed for any single helper step
TOTAL_BUDGET = 480   # keep the tool phase well inside the 900s execution budget


def run(case, plan, out, work):
    case, plan, out, work = [p.resolve() for p in (case,plan,out,work)]
    work.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    with staging_directory(out) as stage:
        return prepare(case,plan,stage,work,out)


def prepare(case,plan,out,work,target):
    workspace = Path(tempfile.mkdtemp(prefix="ppt7-",dir=work))
    deadline = time.monotonic()+TOTAL_BUDGET
    steps, errors = [], []

    def shown(path):
        for base in (out,work):
            try:
                return path.relative_to(base).as_posix()
            except ValueError:
                pass
        return path.name

    def step(name, script, args, artifact):
        reserve = 0 if name=="check-result" else (10 if name=="pack" else 30)
        timeout = min(STEP_TIMEOUT, deadline-time.monotonic()-reserve)
        if timeout <= 0:
            steps.append({"name":name,"exit":124,"skipped":"time budget"})
            errors.append({"step":name,"exit":124,"detail":["no time remaining for this step"]})
            return 124
        cmd = [sys.executable,"-B",str(Path(__file__).resolve().with_name(script)),*map(str,args)]
        proc = None
        try:
            proc = subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",
                                  env={**os.environ,"PYTHONUTF8":"1","PYTHONDONTWRITEBYTECODE":"1"},
                                  timeout=timeout)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = 124
            errors.append({"step":name,"exit":code,"detail":[f"step timed out after {timeout:.1f}s"]})
        except Exception as exc:
            code = 125
            errors.append({"step":name,"exit":code,"detail":[f"{type(exc).__name__}: {exc}"]})
        steps.append({"name":name,"exit":code,"file":shown(artifact) if artifact.is_file() else None})
        if proc is not None and code:
            detail = (proc.stderr.strip() or proc.stdout.strip()).splitlines()[-10:]
            errors.append({"step":name,"exit":code,"detail":detail})
        return code

    def recorded(name):
        return next((s for s in steps if s.get("name")==name),None)

    try:
        step("probe","probe.py",["--case",case,"--out",workspace],workspace/"probe.json")
        build = step("build","deck.py",["build",plan,out],out/"build_errors.json")
        probe_file, config = workspace/"probe.json", workspace/"renderer-config.json"
        if out.is_dir() and probe_file.is_file():
            deliver = out/"probe.json"
            shutil.copyfile(probe_file, deliver)
            # the temp workspace is removed below; point the step at the copy that ships
            entry = recorded("probe")
            if entry is not None:
                entry["file"] = shown(deliver)
        if (out/"presentation.pptx").is_file():
            render_args = [out/"presentation.pptx",out]
            if config.is_file() and not os.environ.get("PPT_RENDERER_CONFIG"):
                render_args += ["--renderer-config",config]
            step("check-content","deck.py",["check-content",out],out/"page_content.json")
            step("verify","verify.py",["--folder",out],out/"verify.json")
            step("render","render.py",render_args,out/"render.json")
            step("audit","audit.py",["--folder",out],out/"audit.json")
        else:
            for name in ("check-content","verify","render","audit"):
                steps.append({"name":name,"skipped":"no deck"})
        if out.is_dir():
            step("pack","pack.py",["--case",case,"--folder",out,"--out",out/"result.json"],out/"result.json")
        if (out/"result.json").is_file():
            step("check-result","deck.py",["check-result",case,out/"result.json"],out/"result.json")
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    failed = build not in (0,2) or not (out/"presentation.pptx").is_file() or not (out/"result.json").is_file()
    status = "failed" if failed else ("partial" if errors else "completed")
    for path in (out/"page_content.json",out/"render.json"):
        if path.is_file():
            report = read(path)
            report["deck"] = str(target/"presentation.pptx")
            write(path,report)
    generated = sorted(p.name for p in out.iterdir() if p.is_file())
    write(out/"run_all.json",{"status":status,"generated_files":generated,"steps":steps,"errors":errors,
          "result":"result.json" if (out/"result.json").is_file() else None})
    archive, diagnostic = publish(out,target,"delivery",work,failed)
    print(json.dumps({"status":status,"output":str(diagnostic or target),
                      "archived":str(archive) if archive else None},ensure_ascii=False))
    return {"completed":0,"partial":2,"failed":1}[status]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("case","plan","out","work"):
        parser.add_argument("--"+name,type=Path,required=True)
    args = parser.parse_args()
    raise SystemExit(run(args.case,args.plan,args.out,args.work))
