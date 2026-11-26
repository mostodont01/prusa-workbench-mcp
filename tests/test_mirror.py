"""Mirroring jobs to the always-on server (a local folder stands in for the ssh host)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from prusa_workbench import config, mirror, sendfile

pytestmark = pytest.mark.skipif(not shutil.which("rsync"), reason="needs rsync")


class FolderRemote:
    """Like SshRemote, but the 'server' is a local folder."""

    host = "test"

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def jobs(self):
        return sorted(d.name for d in self.root.iterdir() if d.is_dir() and mirror.is_job(d.name))

    def remove(self, names):
        for n in names:
            shutil.rmtree(self.root / n)

    def target(self):
        return f"{self.root}/"


def job(root: Path, name: str, beds=1):
    d = root / name
    d.mkdir(parents=True)
    for i in range(1, beds + 1):
        (d / f"bed-{i}.gcode").write_text(f"; bed {i}\nG1 X1\n" * 200)
    (d / "job.json").write_text("{}")
    return d


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PRUSASLICER", None)            # no slicing in these tests
    trashed = []
    monkeypatch.setattr(mirror, "delete_job", lambda root, n: (shutil.rmtree(root / n), trashed.append(n), "trash")[2])
    local, server = tmp_path / "laptop", FolderRemote(tmp_path / "server")
    local.mkdir()
    return local, server, tmp_path / "state.json", trashed


def run(local, server, state):
    return mirror.mirror(server, local, state, log=lambda *_: None)


def test_copies_only_job_folders_with_gz(setup):
    local, server, state, _ = setup
    job(local, "2026-11-26-a", beds=2)
    (local / "_cache").mkdir()
    (local / "viewer.log").write_text("x")
    res = run(local, server, state)
    assert res["jobs"] == 1 and server.jobs() == ["2026-11-26-a"]
    assert (server.root / "2026-11-26-a/bed-2.gcode.gz").exists()           # made on the laptop for the phone
    assert not (server.root / "_cache").exists() and not (server.root / "viewer.log").exists()


def test_deleted_on_the_laptop_goes_away_on_the_server(setup):
    local, server, state, _ = setup
    job(local, "a"), job(local, "b")
    run(local, server, state)
    shutil.rmtree(local / "b")
    res = run(local, server, state)
    assert server.jobs() == ["a"] and res["removed_there"] == ["b"]


def test_deleted_on_the_server_is_deleted_here_not_copied_back(setup):
    local, server, state, trashed = setup
    job(local, "a"), job(local, "b")
    run(local, server, state)
    server.remove(["a"])                       # deleted in the phone app
    res = run(local, server, state)
    assert trashed == ["a"] and res["deleted_here"] == ["a"]
    assert server.jobs() == ["b"] and not (local / "a").exists()


def test_new_local_job_isnt_mistaken_for_a_server_deletion(setup):
    local, server, state, trashed = setup
    job(local, "a")
    run(local, server, state)
    job(local, "new")
    run(local, server, state)
    assert trashed == [] and server.jobs() == ["a", "new"]


def test_server_side_bgcode_survives_and_resliced_beds_update(setup):
    local, server, state, _ = setup
    job(local, "a")
    run(local, server, state)
    (server.root / "a/bed-1.bgcode").write_bytes(b"made there")
    (local / "a/bed-1.gcode").write_text("; resliced\n" * 300)
    run(local, server, state)
    assert (server.root / "a/bed-1.bgcode").read_bytes() == b"made there"
    assert (server.root / "a/bed-1.gcode").read_text().startswith("; resliced")


def test_bgcode_failures_are_not_retried_every_run(setup, monkeypatch):
    local, server, state, _ = setup
    d = job(local, "a")
    monkeypatch.setattr(config, "PRUSASLICER", ["prusa-slicer"])
    calls = []
    monkeypatch.setattr(sendfile, "prepare", lambda jd, bed: (calls.append(bed), (d / "bed-1.gcode", "text", "no inputs"))[1])
    run(local, server, state)
    run(local, server, state)
    assert calls == ["bed-1"]                                            # once, until the bed is sliced again
    assert not (server.root / "a/.bed-1.no-bgcode").exists()


def test_ssh_remote_builds_safe_commands():
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "job-a\n_cache\njob b\n", "")
    r = mirror.SshRemote("server", run=fake)
    assert r.jobs() == ["job b", "job-a"]
    r.remove(["job b; rm -rf ~"])
    assert seen[-1][-1] == "cd print-jobs && rm -rf -- 'job b; rm -rf ~'"
    assert r.target() == "server:print-jobs/"


def test_login_on_a_server_without_a_screen_explains_what_to_do(monkeypatch):
    from prusa_workbench.viewer import server as vs
    monkeypatch.setattr(vs, "LINUX", True)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    login = vs.Login()
    assert login.start() == {"started": False, "running": False}
    st = login.state()
    assert not st["running"] and "login-server.sh" in st["result"]["error"]
