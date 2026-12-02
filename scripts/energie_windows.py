"""Run an explicitly authorised local Energie UI script in interactive Windows.

Does not alter policies, credentials, licensing or VM settings. The supplied
script and helper are archived so every input action remains reviewable.
"""
import argparse
import base64
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def run(body,out):
    # -Command - evaluates separate stdin lines as separate commands: a throw
    # on one line can otherwise be followed by the next mutation and exit 0.
    # Submit one command, with the complete UTF-8 body inside one try/catch.
    # This is the normal interactive command interface; no policy is changed.
    # UTF-8 BOM is a file marker, not part of the first PowerShell cmdlet.
    # Keep the original file intact in evidence but omit the marker from the
    # in-memory ScriptBlock, where it would turn Add-Type into an unknown name.
    body64=base64.b64encode(body.read_text(encoding='utf-8-sig').encode('utf-8')).decode('ascii')
    code=("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
          "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
          "try { & ([ScriptBlock]::Create([Text.Encoding]::UTF8.GetString("
          "[Convert]::FromBase64String('"+body64+"')))); exit 0 } "
          "catch { [Console]::Error.WriteLine($_.ToString()); exit 1 }\n")
    out.mkdir(exist_ok=True,parents=True)
    key=hashlib.sha256(code.encode()).hexdigest()[:20]
    script=out/(key+'.ps1')
    script.write_text(code,encoding='utf-8-sig')
    (out/(key+'.body.ps1')).write_bytes(body.read_bytes())
    # Normal PowerShell stdin command interface avoids the Parallels argument
    # length limit. Execution policy and file-script restrictions stay intact.
    args=['prlctl','exec','Windows 11','--current-user','powershell.exe',
          '-NoProfile','-NonInteractive','-Command','-']
    try:result=subprocess.run(args,input=code.encode('utf-8'),capture_output=True,timeout=45)
    except subprocess.TimeoutExpired as exc:
        for suffix,data in [('stdout',exc.stdout),('stderr',exc.stderr)]:
            (out/(key+'.'+suffix+'.txt')).write_bytes(data or b'')
        raise SystemExit('Timed out waiting for authorised Windows script '+key+'; inspect guest process before retrying')
    (out/(key+'.stdout.txt')).write_bytes(result.stdout)
    (out/(key+'.stderr.txt')).write_bytes(result.stderr)
    print(result.stdout.decode('utf-8',errors='replace'))
    if result.stderr:print(result.stderr.decode('utf-8',errors='replace'),file=sys.stderr)
    if result.returncode or result.stderr.strip():raise SystemExit(result.returncode or 1)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('script',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.script.resolve(),a.output.resolve())
