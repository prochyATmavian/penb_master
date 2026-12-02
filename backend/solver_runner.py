"""Supervised EnergyPlus process shared by checks and annual comparisons.

Never time out a productive solver at 180/300/600 seconds. Stream logs to disk,
observe CPU/file progress, expose heartbeat and cooperative cancellation. Keep
an explicit 2 h safety ceiling per native invocation, and stop a truly idle job.
"""
import os
import re
import signal
import subprocess
import time
from pathlib import Path
import psutil
from . import store

VERSION='supervised-energyplus-1'


class SolverCancelled(ValueError):pass


def _terminate(proc):
    if proc.poll() is not None:return
    try:os.killpg(proc.pid,signal.SIGTERM)
    except ProcessLookupError:return
    try:proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        proc.wait(timeout=5)


def _cancelled(job):
    if not job:return False
    return bool(store.get_job(job['id']).get('cancel_requested'))


def run(command,directory,job=None,*,stage='EnergyPlus',max_seconds=7200,idle_seconds=600,poll_seconds=1,heartbeat_seconds=5,extra_env=None):
    """Run fixed argument-vector solver, not a shell. Return actual exit/log/audit."""
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    log_path=directory/'process.log';start=time.monotonic();last_activity=start;last_beat=0.;last_cpu=0.;last_sizes=None;phase='Spouštění solveru';proc=None
    if _cancelled(job):raise SolverCancelled('Výpočet byl zrušen uživatelem.')
    with log_path.open('w') as log:
        try:
            child_env=os.environ.copy()
            # Do not permit inherited global flags to silently change physics.
            child_env.pop('REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS',None)
            child_env.update(extra_env or {})
            proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,text=True,start_new_session=True,env=child_env)
            process=psutil.Process(proc.pid)
            while True:
                now=time.monotonic();elapsed=now-start;returncode=proc.poll()
                try:
                    times=process.cpu_times();cpu=times.user+times.system
                except psutil.NoSuchProcess:cpu=last_cpu
                sizes=tuple((name,(directory/name).stat().st_size,(directory/name).stat().st_mtime_ns) for name in ['process.log','eplusout.err','eplusout.sql'] if (directory/name).exists())
                if cpu>last_cpu+.01 or sizes!=last_sizes:last_activity=now
                last_cpu=max(last_cpu,cpu);last_sizes=sizes
                with log_path.open('rb') as reader:
                    reader.seek(max(0,log_path.stat().st_size-4000));tail=reader.read().decode(errors='replace')
                lines=[line.strip() for line in tail.splitlines() if line.strip()]
                if lines:phase=lines[-1][-220:]
                state=dict(version=VERSION,pid=proc.pid,executable=str(command[0]),elapsed_seconds=round(elapsed,2),cpu_seconds=round(last_cpu,2),
                    idle_seconds=round(now-last_activity,2),phase=phase,max_seconds=max_seconds,idle_limit_seconds=idle_seconds,log=str(log_path))
                if job and (now-last_beat>=heartbeat_seconds or returncode is not None):
                    job.update(progress=f'{stage} · {phase} · {int(elapsed)} s',solver_status=state)
                    store.put_job(job);last_beat=now
                if _cancelled(job):raise SolverCancelled('Výpočet byl zrušen uživatelem; vstupy a log zůstávají zachované.')
                if returncode is not None:
                    stdout=log_path.read_text(errors='replace')
                    return dict(returncode=returncode,stdout=stdout,supervision=state)
                if elapsed>max_seconds:raise ValueError(f'EnergyPlus dosáhl bezpečnostního limitu {max_seconds} s; přesný vstup a průběžný log jsou zachované.')
                if now-last_activity>idle_seconds:raise ValueError(f'EnergyPlus nevykázal CPU ani souborový postup {idle_seconds} s; proces byl zastaven a log zachován.')
                time.sleep(poll_seconds)
        finally:
            if proc is not None:_terminate(proc)


def profile(job_id):
    """Sample only the solver launched for this active job; retain native trace."""
    import shutil
    job=store.get_job(job_id);state=job.get('solver_status') or {}
    if job['status']!='running' or not state.get('pid'):raise ValueError('Úloha nemá aktivní solver.')
    proc=psutil.Process(state['pid']);command=proc.cmdline()
    from .energy import binary
    if Path(proc.exe()).resolve()!=binary().resolve() or not any(job_id in arg for arg in command):raise ValueError('PID není solver této úlohy.')
    trace=Path(state['log']).parent/'native-profile.txt'
    sample=shutil.which('sample')
    if not sample:return dict(job_id=job_id,available=False,solver_status=state,reason='Native sample profiler unavailable on this host.')
    result=subprocess.run([sample,str(proc.pid),'1','10','-file',str(trace)],capture_output=True,text=True,timeout=10)
    if result.returncode:raise ValueError('Profiler selhal: '+result.stderr[-1000:])
    return dict(job_id=job_id,available=True,solver_status=state,trace=str(trace),profile=trace.read_text(errors='replace')[:24000])


def diagnostics(job_id,native_profile=False):
    """Read current solver heartbeat and bounded on-disk tails; optional profile."""
    job=store.get_job(job_id)
    if job['kind'] not in ('simulation','energy-export-check'):raise ValueError('Úloha není výpočtem EnergyPlus.')
    state=job.get('solver_status') or {};result=dict(job_id=job_id,status=job['status'],progress=job['progress'],solver_status=state,error=job.get('error'))
    if state.get('log'):
        path=Path(state['log']).resolve()
        if not path.is_relative_to(store.DATA.resolve()):raise ValueError('Log není v pracovním adresáři aplikace.')
        def tail(p):
            if not p.is_file():return ''
            with p.open('rb') as f:f.seek(max(0,p.stat().st_size-16000));return f.read().decode(errors='replace')
        result.update(stdout_tail=tail(path),diagnostics_tail=tail(path.parent/'eplusout.err'))
    if native_profile:result['native_profile']=profile(job_id)
    return result


if __name__=='__main__':
    import argparse,json
    parser=argparse.ArgumentParser();parser.add_argument('--profile-job',required=True);args=parser.parse_args()
    print(json.dumps(profile(args.profile_job),ensure_ascii=False,indent=2))
