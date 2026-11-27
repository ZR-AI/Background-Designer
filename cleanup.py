"""清理历史任务与孤立素材，保留最近 N 个任务。用法： python3 cleanup.py [保留数，默认30]"""
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "out", "jobs")
FG = os.path.join(ROOT, "fg")
keep = int(sys.argv[1]) if len(sys.argv) > 1 else 30

jobs = sorted(os.listdir(OUT), reverse=True)
removed_jobs = 0
for name in jobs[keep:]:
    shutil.rmtree(os.path.join(OUT, name), ignore_errors=True)
    removed_jobs += 1

alive = set()
for name in os.listdir(OUT)[:keep]:
    f = os.path.join(OUT, name, "job.json")
    if os.path.exists(f):
        try:
            alive.add(json.load(open(f)).get("product", ""))
        except Exception:
            pass

removed_fg = 0
for f in os.listdir(FG):
    pid = f.split("_")[0]
    if pid and pid not in alive:
        try:
            os.remove(os.path.join(FG, f))
            removed_fg += 1
        except Exception:
            pass

print(f"删除任务 {removed_jobs} 个，删除孤立素材 {removed_fg} 个，保留 {min(keep,len(jobs))} 个任务")
