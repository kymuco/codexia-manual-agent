from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from codexia_manual_agent.execution.cwa_owned_temp import (
    _remove_owned_tree,
    run_owned_attempt,
)


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_crashed_worker_temp_is_removed_after_tree_exit(tmp_path):
    root = tmp_path / "owned-root"
    root.mkdir()
    report = tmp_path / "worker-report.txt"
    sentinel = tmp_path / "unrelated.txt"
    sentinel.write_text("keep")
    script = "import os,tempfile,sys; from pathlib import Path; Path(sys.argv[1]).write_text(os.environ['TEMP']); f=tempfile.NamedTemporaryFile(delete=False); f.write(b'synthetic-private-request'); f.close(); os._exit(7)"
    result = run_owned_attempt(
        [sys.executable, "-B", "-c", script, str(report)],
        cwd=tmp_path,
        temp_root=root,
        timeout=10,
    )
    attempt = Path(report.read_text())
    assert result.exit_code == 7 and not result.timed_out and result.temp_removed
    assert not attempt.exists() and sentinel.read_text() == "keep"
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_timeout_stops_owned_tree_before_cleanup(tmp_path):
    root = tmp_path / "owned-root"
    root.mkdir()
    script = "import tempfile,time; f=tempfile.NamedTemporaryFile(delete=False); f.write(b'synthetic'); f.close(); time.sleep(30)"
    result = run_owned_attempt(
        [sys.executable, "-B", "-c", script], cwd=tmp_path, temp_root=root, timeout=0.7
    )
    assert result.timed_out and result.job_terminated and result.temp_removed
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_live_descendant_is_terminated_before_cleanup(tmp_path):
    root = tmp_path / "owned-root"
    root.mkdir()
    script = "import subprocess,sys,tempfile; f=tempfile.NamedTemporaryFile(delete=False); f.close(); subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])"
    result = run_owned_attempt(
        [sys.executable, "-B", "-c", script], cwd=tmp_path, temp_root=root, timeout=10
    )
    assert result.exit_code == 0 and result.job_terminated and result.temp_removed
    assert list(root.iterdir()) == []


def test_cleanup_refuses_unowned_or_external_target(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    external = tmp_path / "codexia-cwa-attempt-external"
    external.mkdir()
    (external / ".codexia-owned-attempt").write_text("v1")
    (external / "keep").write_text("preserve")
    with pytest.raises(ValueError, match="escaped"):
        _remove_owned_tree(root, external)
    assert (external / "keep").read_text() == "preserve"
    unmarked = root / "codexia-cwa-attempt-unmarked"
    unmarked.mkdir()
    with pytest.raises(ValueError, match="marker"):
        _remove_owned_tree(root, unmarked)
    assert unmarked.exists()


def test_cleanup_refuses_symlink_without_touching_target(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    owned = root / "codexia-cwa-attempt-test"
    owned.mkdir()
    (owned / ".codexia-owned-attempt").write_text("v1")
    external = tmp_path / "external"
    external.mkdir()
    (external / "keep").write_text("preserve")
    try:
        (owned / "link").symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(ValueError, match="link"):
        _remove_owned_tree(root, owned)
    assert (external / "keep").read_text() == "preserve"


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_crashed_cwa_fake_send_temp_files_are_cleaned(tmp_path):
    root = tmp_path / "owned-root"
    root.mkdir()
    report = tmp_path / "worker-report.txt"
    script = r"""
import os,sys,threading
from pathlib import Path
from contextlib import nullcontext
import chatgpt_web_adapter.browserless_http as http
import chatgpt_web_adapter.sentinel_bundle as sentinel
import chatgpt_web_adapter.legacy_client_core as core
from chatgpt_web_adapter import BrowserlessHTTPClient
from chatgpt_web_adapter.types import AuthData
c=object.__new__(BrowserlessHTTPClient)
c.auth=AuthData(cookies={}); c.timeout=10; c.base_headers={'user-agent':'synthetic'}; c.curl_bin='curl'; c.prefetched_requirements=None; c.prefetched_proof_header=None; c.prefetched_ts=0.0; c._file_cache={}; c.debug_trace_dir=None; c.debug_trace_sanitize=True; c._debug_trace_counter=0
c._browserless_lock=threading.RLock(); c._browserless_sending=False; c.last_timing={}; c.set_sentinel_bundle_provider=lambda _:None
http.bootstrap_web_session=lambda _:True; http.suppress_web_session_debug_trace=nullcontext; sentinel.prepared_send_active=lambda:False; c._get_ready_requirements=lambda:({'token':'synthetic'},None)
def stop(*args,**kwargs):
 root=Path(os.environ['TEMP']); Path(sys.argv[1]).write_text(str(len(list(root.glob('tmp*'))))); os._exit(42)
core.subprocess.Popen=stop
c.send('synthetic private request')
"""
    result = run_owned_attempt(
        [sys.executable, "-B", "-c", script, str(report)],
        cwd=tmp_path,
        temp_root=root,
        timeout=10,
    )
    assert result.exit_code == 42 and result.temp_removed
    assert int(report.read_text()) >= 2
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_supervisor_crash_cleans_temp_after_job_stops_worker(tmp_path):
    import subprocess
    import time

    root = tmp_path / "owned-root"
    root.mkdir()
    started = tmp_path / "child-started"
    after = tmp_path / "should-not-appear"
    worker = "import sys,time,tempfile; from pathlib import Path; f=tempfile.NamedTemporaryFile(delete=False); f.write(b'synthetic'); f.close(); Path(sys.argv[1]).write_text('ready'); time.sleep(3); Path(sys.argv[2]).write_text('unexpected')"
    supervisor = """
import os,sys,time,threading
from pathlib import Path
from codexia_manual_agent.execution.cwa_owned_temp import run_owned_attempt
root,started,after,cwd,worker=sys.argv[1:]
def stop_parent():
 for _ in range(200):
  if Path(started).exists(): os._exit(77)
  time.sleep(.025)
 os._exit(78)
threading.Thread(target=stop_parent,daemon=True).start()
run_owned_attempt([sys.executable,"-B","-c",worker,started,after],cwd=cwd,temp_root=root,timeout=15)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            supervisor,
            str(root),
            str(started),
            str(after),
            str(tmp_path),
            worker,
        ],
        capture_output=True,
        timeout=12,
        check=False,
    )
    assert result.returncode == 77 and started.exists()
    time.sleep(3.5)
    assert not after.exists()
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_watchdog_start_failure_does_not_start_worker(tmp_path, monkeypatch):
    import codexia_manual_agent.execution.cwa_owned_temp as owned

    root = tmp_path / "owned-root"
    root.mkdir()
    started = tmp_path / "worker-started"

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic watchdog failure")

    monkeypatch.setattr(owned, "_Watchdog", fail)
    script = "import sys; from pathlib import Path; Path(sys.argv[1]).touch()"
    with pytest.raises(RuntimeError, match="synthetic watchdog failure"):
        run_owned_attempt(
            [sys.executable, "-c", script, str(started)],
            cwd=tmp_path,
            temp_root=root,
            timeout=10,
        )
    assert not started.exists()
    assert len(list(root.iterdir())) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_owned_launcher_preserves_stdio_and_exit_status(tmp_path):
    import subprocess

    root = tmp_path / "owned-root"
    root.mkdir()
    worker = (
        "import sys,tempfile; value=input(); "
        "f=tempfile.NamedTemporaryFile(delete=False); f.close(); "
        "print('response:'+value); print('diagnostic',file=sys.stderr); sys.exit(17)"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "codexia_manual_agent.execution.cwa_owned_run",
            "--temp-root",
            str(root),
            "--cwd",
            str(tmp_path),
            "--timeout",
            "15",
            "--",
            sys.executable,
            "-B",
            "-c",
            worker,
        ],
        input="synthetic input\n",
        text=True,
        capture_output=True,
        timeout=25,
        check=False,
    )
    assert result.returncode == 17
    assert result.stdout.strip() == "response:synthetic input"
    assert result.stderr.strip() == "diagnostic"
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_owned_launcher_runs_real_dw6_cli_help_without_send(tmp_path):
    import subprocess

    root = tmp_path / "owned-root"
    root.mkdir()
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "codexia_manual_agent.execution.cwa_owned_run",
            "--temp-root",
            str(root),
            "--cwd",
            str(repo),
            "--timeout",
            "15",
            "--",
            sys.executable,
            "-B",
            str(repo / "tools" / "dw6_governed_work_loop_v1.py"),
            "--help",
        ],
        text=True,
        capture_output=True,
        timeout=25,
        check=False,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_dw6_owned_switch_reexecutes_and_fails_closed_without_auth(tmp_path):
    import subprocess

    root = tmp_path / "owned-root"
    root.mkdir()
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "tools.dw6_governed_work_loop_v1",
            "advance",
            "--project",
            "isolated",
            "--auth-file",
            str(tmp_path / "missing-auth"),
            "--registry",
            str(tmp_path / "registry.sqlite"),
            "--store",
            str(tmp_path / "work.sqlite"),
            "--supervisor-file",
            "unused",
            "--continue-worker",
            "--owned-temp-root",
            str(root),
            "--owned-timeout",
            "15",
        ],
        cwd=repo,
        text=True,
        capture_output=True,
        timeout=25,
        check=False,
    )
    assert result.returncode == 2
    assert "DW6 STOPPED" in result.stderr
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_owned_launcher_timeout_never_replays_command(tmp_path):
    import subprocess

    root = tmp_path / "owned-root"
    root.mkdir()
    calls = tmp_path / "calls"
    worker = (
        "import sys,time; from pathlib import Path; "
        "p=Path(sys.argv[1]); p.write_text(p.read_text()+'1' if p.exists() else '1'); "
        "time.sleep(30)"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "codexia_manual_agent.execution.cwa_owned_run",
            "--temp-root",
            str(root),
            "--cwd",
            str(tmp_path),
            "--timeout",
            "2",
            "--",
            sys.executable,
            "-B",
            "-c",
            worker,
            str(calls),
        ],
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 124
    assert "before any retry" in result.stderr
    assert calls.read_text() == "1"
    assert list(root.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_crash_during_dw6_preparation_removes_contained_prompt(tmp_path):
    root = tmp_path / "owned-root"
    root.mkdir()
    registry = tmp_path / "registry"
    registry.mkdir()
    auth = tmp_path / "auth"
    auth.write_text("{}")
    report = tmp_path / "report"
    script = """
import os,sys
from pathlib import Path
from types import SimpleNamespace
from tools import dw6_supervised_send_v1 as s
def preflight(args):
 Path(sys.argv[3]).write_text(args.prompt_file)
 return {'conversation_id':args.chat_id,'baseline_assistant_id':'old','prompt_sha256':s._sha('synthetic')}
s._supervisor_from_file=lambda _:SimpleNamespace(DISPATCH_ACK_PROTOCOL=1,dispatch_identity=lambda *a,**k:None,preflight=preflight)
with s.prepared_supervised_turn(supervisor_file='unused',auth_file=sys.argv[2],client=object(),chat_id='chat',expected_baseline='old',prompt='synthetic',model='gpt-6',effort='high',registry_directory=sys.argv[1],role='worker'):
 os._exit(23)
"""
    result = run_owned_attempt(
        [sys.executable, "-B", "-c", script, str(registry), str(auth), str(report)],
        cwd=Path(__file__).resolve().parents[1],
        temp_root=root,
        timeout=15,
    )
    assert result.exit_code == 23
    assert Path(report.read_text()).parent.parent.parent == root
    assert list(root.iterdir()) == []
    assert not list(registry.glob("dw6_payload_*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_launcher_crash_cleans_dw6_prompt_after_stopping_worker(tmp_path):
    import subprocess
    import time

    root = tmp_path / "owned-root"
    root.mkdir()
    registry = tmp_path / "registry"
    registry.mkdir()
    auth = tmp_path / "auth"
    auth.write_text("{}")
    report = tmp_path / "report"
    worker = """
import sys,time
from pathlib import Path
from types import SimpleNamespace
from tools import dw6_supervised_send_v1 as s
def preflight(args):
 Path(sys.argv[3]).write_text(args.prompt_file)
 return {'conversation_id':args.chat_id,'baseline_assistant_id':'old','prompt_sha256':s._sha('synthetic')}
s._supervisor_from_file=lambda _:SimpleNamespace(DISPATCH_ACK_PROTOCOL=1,dispatch_identity=lambda *a,**k:None,preflight=preflight)
with s.prepared_supervised_turn(supervisor_file='unused',auth_file=sys.argv[2],client=object(),chat_id='chat',expected_baseline='old',prompt='synthetic',model='gpt-6',effort='high',registry_directory=sys.argv[1],role='worker'):
 time.sleep(30)
"""
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "codexia_manual_agent.execution.cwa_owned_run",
            "--temp-root",
            str(root),
            "--cwd",
            str(Path(__file__).resolve().parents[1]),
            "--timeout",
            "40",
            "--",
            sys.executable,
            "-B",
            "-c",
            worker,
            str(registry),
            str(auth),
            str(report),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while (
            not report.exists() and time.monotonic() < deadline and proc.poll() is None
        ):
            time.sleep(0.05)
        assert report.exists()
        prompt = Path(report.read_text())
        assert prompt.exists()
        proc.kill()
        proc.wait(timeout=10)
        deadline = time.monotonic() + 10
        while list(root.iterdir()) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not prompt.exists()
        assert list(root.iterdir()) == []
        assert not list(registry.glob("dw6_payload_*"))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_watchdog_crash_and_supervisor_crash_retain_files(tmp_path):
    import subprocess
    import time

    root = tmp_path / "owned-root"
    root.mkdir()
    started = tmp_path / "worker-started"
    after = tmp_path / "should-not-appear"
    worker = "import sys,time,tempfile; from pathlib import Path; f=tempfile.NamedTemporaryFile(delete=False); f.close(); Path(sys.argv[1]).touch(); time.sleep(3); Path(sys.argv[2]).touch()"
    supervisor = """
import os,sys,time,threading
from pathlib import Path
import codexia_manual_agent.execution.cwa_owned_temp as owned
real=owned._Watchdog
def fail_after_ready(*args):
 watchdog=real(*args); watchdog.process.terminate(); watchdog.process.wait(); return watchdog
owned._Watchdog=fail_after_ready
root,started,after,cwd,worker=sys.argv[1:]
def stop_parent():
 for _ in range(300):
  if Path(started).exists(): os._exit(77)
  time.sleep(.025)
 os._exit(78)
threading.Thread(target=stop_parent,daemon=True).start()
owned.run_owned_attempt([sys.executable,'-B','-c',worker,started,after],cwd=cwd,temp_root=root,timeout=15)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            supervisor,
            str(root),
            str(started),
            str(after),
            str(tmp_path),
            worker,
        ],
        capture_output=True,
        timeout=12,
        check=False,
    )
    assert result.returncode == 77 and started.exists()
    time.sleep(3.5)
    assert not after.exists()
    assert len(list(root.iterdir())) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows junctions only")
def test_cleanup_refuses_windows_junction(tmp_path):
    import subprocess

    root = tmp_path / "root"
    root.mkdir()
    owned = root / "codexia-cwa-attempt-test"
    owned.mkdir()
    (owned / ".codexia-owned-attempt").write_text("v1")
    external = tmp_path / "external"
    external.mkdir()
    (external / "keep").write_text("preserve")
    junction = owned / "junction"
    command = [
        os.environ.get("COMSPEC", "cmd.exe"),
        "/d",
        "/c",
        "mklink",
        "/J",
        str(junction),
        str(external),
    ]
    result = subprocess.run(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        pytest.skip("junction creation unavailable")
    try:
        with pytest.raises(ValueError, match="reparse"):
            _remove_owned_tree(root, owned)
        assert (external / "keep").read_text() == "preserve"
    finally:
        os.rmdir(junction)


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
@pytest.mark.parametrize("bad_timeout", [0, -1, float("inf"), float("nan"), True])
def test_invalid_timeout_is_rejected_before_launch(tmp_path, bad_timeout):
    with pytest.raises(ValueError, match="timeout"):
        run_owned_attempt(
            [sys.executable, "-c", "pass"],
            cwd=tmp_path,
            temp_root=tmp_path,
            timeout=bad_timeout,
        )


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object only")
def test_inherited_tmpdir_cannot_redirect_worker_temp(tmp_path, monkeypatch):
    root = tmp_path / "owned-root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    report = tmp_path / "report.txt"
    monkeypatch.setenv("TMPDIR", str(outside))
    script = "import sys,tempfile; from pathlib import Path; f=tempfile.NamedTemporaryFile(delete=False); Path(sys.argv[1]).write_text(f.name); f.close()"
    result = run_owned_attempt(
        [sys.executable, "-B", "-c", script, str(report)],
        cwd=tmp_path,
        temp_root=root,
        timeout=10,
    )
    worker_temp = Path(report.read_text())
    assert result.temp_removed
    assert worker_temp.parent.parent == root
    assert list(outside.iterdir()) == []
