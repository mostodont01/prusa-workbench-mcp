"""Mirror the print jobs to an always-on server (e.g. the home tablet), so the viewer / phone app works when the
laptop is off. Runs on the laptop (where PrusaSlicer is):

    python -m prusa_workbench.mirror server          # ssh host; jobs go to ~/print-jobs there

Each run:
  1. jobs deleted on the server (in its viewer, e.g. from the phone) since the last run go to the laptop's trash too,
     so they don't come back;
  2. every bed gets what the server can't make itself: bed-N.gcode.gz (for the phone) and bed-N.bgcode (sent to the
     printer; the server has no PrusaSlicer);
  3. rsync copies the job folders over; jobs deleted on the laptop are removed on the server.
Only job folders are copied (not _cache, profiles, logs). The laptop is the source; the server only adds .bgcode /
.gz files, which are kept.
"""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

from . import config, gcode, sendfile
from .trash import delete_job

STATE = Path("~/.cache/prusa-workbench/mirror-{host}.json").expanduser()
REMOTE_DIR = "print-jobs"


def is_job(name: str) -> bool:
    return bool(name) and not name.startswith((".", "_")) and "/" not in name


def local_jobs(root: Path) -> list[str]:
    return sorted(d.name for d in root.iterdir() if d.is_dir() and is_job(d.name)) if root.exists() else []


class SshRemote:
    def __init__(self, host: str, run=subprocess.run):
        self.host, self.run = host, run

    def _ssh(self, cmd: str) -> str:
        r = self.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.host, cmd],
                     capture_output=True, text=True)
        if r.returncode != 0:
            raise ConnectionError(f"ssh {self.host}: {r.stderr.strip() or r.returncode}")
        return r.stdout

    def jobs(self) -> list[str]:
        out = self._ssh(f"mkdir -p {REMOTE_DIR} && find {REMOTE_DIR} -mindepth 1 -maxdepth 1 -type d -printf '%f\\n'")
        return sorted(n for n in out.split("\n") if is_job(n))

    def remove(self, names: list[str]) -> None:
        if names:
            self._ssh("cd " + REMOTE_DIR + " && rm -rf -- " + " ".join(shlex.quote(n) for n in names))

    def target(self) -> str:
        return f"{self.host}:{REMOTE_DIR}/"


def prepare(job_dir: Path) -> list[str]:
    """Make bed-N.gcode.gz and bed-N.bgcode where missing or stale. Returns notes (e.g. bgcode not possible)."""
    notes = []
    for g in sorted(job_dir.glob("bed-*.gcode")):
        if gcode.fresh_gz(g) is None:
            gcode.write_gz(g)
        failed = job_dir / f".{g.stem}.no-bgcode"          # don't re-slice every run when it can't work
        if config.PRUSASLICER and not (failed.exists() and failed.stat().st_mtime >= g.stat().st_mtime):
            _, kind, note = sendfile.prepare(job_dir, g.stem)
            if kind != "binary":
                failed.write_text(note or "")
            if note:
                notes.append(f"{job_dir.name}/{g.stem}: {note}")
    return notes


def mirror(remote, root: Path = config.JOBS_DIR, state_file: Path | None = None, run=subprocess.run,
           log=print) -> dict:
    state_file = state_file or Path(str(STATE).format(host=getattr(remote, "host", "remote")))
    last = set(json.loads(state_file.read_text())) if state_file.exists() else set()
    there = set(remote.jobs())
    here = set(local_jobs(root))

    # 1. deleted on the server since the last run -> delete here too
    gone = sorted((last & here) - there)
    for name in gone:
        log(f"deleted on the server, deleting here too: {name} ({delete_job(root, name)})")
    here -= set(gone)

    # 2. what the server can't make
    for name in sorted(here):
        for note in prepare(root / name):
            log(note)

    # 3. copy; jobs no longer here go away there
    extra = sorted(there - here)
    remote.remove(extra)
    for name in extra:
        log(f"removed on the server: {name}")
    if here:
        cmd = ["rsync", "-a", "--delete", "--exclude=.*.no-bgcode", "--filter=P *.bgcode", "--filter=P *.gcode.gz",
               *[str(root / n) for n in sorted(here)], remote.target()]
        r = run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"rsync failed: {r.stderr.strip()}")
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(sorted(here)))
    return {"jobs": len(here), "deleted_here": gone, "removed_there": extra}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m prusa_workbench.mirror", description=__doc__.split("\n\n")[0])
    ap.add_argument("host", help="ssh host of the server")
    ap.add_argument("--jobs", type=Path, default=config.JOBS_DIR)
    a = ap.parse_args(argv)
    t = time.monotonic()
    try:
        res = mirror(SshRemote(a.host), a.jobs)
    except (ConnectionError, RuntimeError) as e:
        print(f"mirror to {a.host}: {e}", file=sys.stderr)
        return 1
    print(f"mirrored {res['jobs']} jobs to {a.host} in {time.monotonic() - t:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
