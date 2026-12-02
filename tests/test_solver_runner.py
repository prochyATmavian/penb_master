import concurrent.futures
import sys
import time
from pathlib import Path
import psutil
import pytest
from backend import solver_runner as runner,store


def command(code):return [sys.executable,'-u','-c',code]


def test_long_computing_phase_survives_without_log_output(tmp_path):
    result=runner.run(command('import time\ns=time.monotonic()\nwhile time.monotonic()-s<.4: pass\nprint("complete")'),tmp_path,max_seconds=3,idle_seconds=.15,poll_seconds=.02)
    assert result['returncode']==0 and 'complete' in result['stdout']
    assert result['supervision']['cpu_seconds']>.1
    assert (tmp_path/'process.log').read_text().endswith('complete\n')


def test_idle_and_safety_limits_terminate_only_spawned_process(tmp_path):
    with pytest.raises(ValueError,match='nevykázal'):
        runner.run(command('import time\nprint("starting",flush=True)\ntime.sleep(10)'),tmp_path/'idle',max_seconds=3,idle_seconds=.15,poll_seconds=.02)
    with pytest.raises(ValueError,match='bezpečnostního'):
        runner.run(command('while True: pass'),tmp_path/'busy',max_seconds=.2,idle_seconds=5,poll_seconds=.02)
    assert 'starting' in (tmp_path/'idle/process.log').read_text()


def test_cancel_survives_heartbeat_race_and_leaves_logs(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();job=store.new_job('runner','energy-export-check',1)
    with concurrent.futures.ThreadPoolExecutor() as pool:
        future=pool.submit(runner.run,command('import time\nprint("running",flush=True)\ntime.sleep(10)'),tmp_path/'run',job,poll_seconds=.02,heartbeat_seconds=.02)
        deadline=time.monotonic()+3
        while not store.get_job(job['id']).get('solver_status'):
            assert time.monotonic()<deadline;time.sleep(.02)
        latest=store.get_job(job['id']);pid=latest['solver_status']['pid'];latest['cancel_requested']=True;store.put_job(latest)
        with pytest.raises(runner.SolverCancelled):future.result(timeout=3)
    assert not psutil.pid_exists(pid)
    assert store.get_job(job['id'])['cancel_requested']
    assert (tmp_path/'run/process.log').is_file()


def test_no_pipe_deadlock_and_complete_streamed_log(tmp_path):
    result=runner.run(command('print("x"*300000)'),tmp_path,max_seconds=3,idle_seconds=1,poll_seconds=.02)
    assert result['returncode']==0 and len(result['stdout'])==300001


def test_queued_cancellation_is_atomic_and_cannot_be_resurrected(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();job=store.new_job('queued','energy-export-check',1)
    cancelled=store.request_job_cancel(job['id']);assert cancelled['status']=='cancelled'
    job.update(status='running',progress='Stale worker heartbeat');store.put_job(job)
    saved=store.get_job(job['id']);assert saved['status']=='cancelled' and saved['cancel_requested']
