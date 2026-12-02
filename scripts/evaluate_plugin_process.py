"""Offline, evidence-cited evaluation of recorded agent runs; no LLM is launched.

Human judgements are explicit inputs, not inferred from keywords or length.
Snapshots, run files and source fixtures are hashed. Synthetic unit tests of this
grader are never reported as agent behaviour measurements.
"""
import argparse
import hashlib
import json
import math
import re
import shutil
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT/'integrations/plugins/rebuild-assistant'
SUITE = ROOT/'evaluations/plugin-process'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def files(path):
    result = {}
    for p in sorted(Path(path).rglob('*')):
        if p.is_symlink(): raise ValueError(f'Symlink: {p}')
        if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc':
            result[p.relative_to(path).as_posix()] = digest(p.read_bytes())
    return result


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())


def runtime_hash():
    paths = sorted((ROOT/'backend').rglob('*.py'))+[ROOT/'integrations/mcp_server.py']
    paths += sorted(ROOT.glob('requirements*.txt'))
    return fingerprint({p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in paths})


def case_hash(case):
    return fingerprint(case)


def snapshot(source, target):
    source, target = Path(source).resolve(), Path(target).resolve()
    if target == source or source in target.parents:
        raise ValueError('Snapshot must be outside the source plugin')
    before = files(source)
    target.mkdir(parents=True, exist_ok=False)
    shutil.copytree(source, target/'plugin', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    if files(source) != before or files(target/'plugin') != before:
        raise ValueError('Plugin changed during snapshot; retry from a stable version')
    result = dict(schema_version=1, plugin_files=before, plugin_sha256=fingerprint(before),
        version=read(source/'plugin.json')['version'], runtime_sha256=runtime_hash(),
        tooling_sha256=fingerprint({p:h for p,h in before.items() if p.startswith(('server/','scripts/'))
            or p in ('mcp.json','.mcp.json','runtime.json','requirements.txt')}))
    write(target/'snapshot.json', result)
    return result


def check_snapshot(folder):
    folder = Path(folder)
    info = read(folder/'snapshot.json')
    if files(folder/'plugin') != info['plugin_files'] or fingerprint(info['plugin_files']) != info['plugin_sha256']:
        raise ValueError('Snapshot was modified')
    return info


def start(snapshot_dir, case_path, target, model, settings, replicate, arm):
    info = check_snapshot(snapshot_dir)
    if runtime_hash() != info['runtime_sha256']:
        raise ValueError('Runtime changed since snapshot; instruction-only comparison is invalid')
    case = read(case_path)
    validate_case(case)
    if replicate < 1: raise ValueError('replicate must be positive')
    target = Path(target)
    target.mkdir(parents=True, exist_ok=False)
    write(target/'case.json', case)
    result = dict(schema_version=1, case_id=case['id'], case_sha256=case_hash(case),
        snapshot_dir=str(Path(snapshot_dir).resolve()), plugin_sha256=info['plugin_sha256'],
        runtime_sha256=info['runtime_sha256'], tooling_sha256=info['tooling_sha256'], model=model, settings=settings,
        replicate=replicate, arm=arm, sealed=False)
    write(target/'run.json', result)
    return result


def seal(folder):
    folder = Path(folder)
    run = read(folder/'run.json')
    if run['sealed']: raise ValueError('Run already sealed; do not rewrite history')
    snap = check_snapshot(run['snapshot_dir'])
    if snap['plugin_sha256'] != run['plugin_sha256'] or runtime_hash() != run['runtime_sha256']:
        raise ValueError('Plugin/runtime changed during run; invalid comparison')
    case = read(folder/'case.json')
    if case_hash(case) != run['case_sha256']: raise ValueError('Case changed during run')
    for name in ('output.md', 'trace.jsonl', 'metrics.json'):
        if not (folder/name).is_file() or not (folder/name).stat().st_size:
            raise ValueError(f'Missing recorded evidence: {name}')
    # Trace format is deliberately adapter-neutral, but must be valid JSONL.
    for line in (folder/'trace.jsonl').read_text().splitlines():
        if line.strip() and not isinstance(json.loads(line), dict): raise ValueError('Invalid trace event')
    metrics = read(folder/'metrics.json')
    for key in ('elapsed_seconds', 'tool_calls', 'user_questions'):
        value = metrics.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
            raise ValueError(f'Invalid metric: {key}')
    if metrics.get('origin') != 'recorded': raise ValueError('Only recorded metrics may be compared')
    entries = files(folder)
    entries.pop('run.json')
    if 'review.json' in entries: raise ValueError('Seal evidence before independent review')
    run.update(sealed=True, evidence_files=entries)
    run['seal_sha256'] = fingerprint(run)
    write(folder/'run.json', run)
    return dict(sealed=True, evidence_files=len(entries))


def validate_case(case):
    if not case.get('id') or not case.get('task') or not case.get('input'):
        raise ValueError('Case needs id, task and input')
    criteria = case['criteria']
    ids = [c['id'] for c in criteria]
    if not criteria or len(set(ids)) != len(ids): raise ValueError('Duplicate/empty criteria')
    for c in criteria:
        if not isinstance(c['critical'], bool) or c['weight'] <= 0 or not c['description']:
            raise ValueError('Invalid criterion')


def score(folder):
    folder = Path(folder)
    run = read(folder/'run.json')
    if not run['sealed']: raise ValueError('Unsealed run')
    sealed = {k:v for k,v in run.items() if k != 'seal_sha256'}
    if fingerprint(sealed) != run['seal_sha256']: raise ValueError('Run receipt changed')
    for name, expected in run['evidence_files'].items():
        p = folder/name
        if p.resolve().is_relative_to(folder.resolve()) is False or digest(p.read_bytes()) != expected:
            raise ValueError(f'Recorded evidence changed: {name}')
    case = read(folder/'case.json')
    validate_case(case)
    if case_hash(case) != run['case_sha256']: raise ValueError('Case changed')
    snap = check_snapshot(run['snapshot_dir'])
    if (snap['plugin_sha256'] != run['plugin_sha256'] or snap['runtime_sha256'] != run['runtime_sha256']
            or snap['tooling_sha256'] != run['tooling_sha256']):
        raise ValueError('Snapshot identity mismatch (plugin/runtime/tooling)')
    review_path = folder/'review.json'
    if not review_path.exists():
        return dict(status='not_reviewed', case_id=run['case_id'], behaviour_measured=False)
    review = read(review_path)
    if review.get('run_seal_sha256') != run['seal_sha256']:
        raise ValueError('Review belongs to another run')
    if review.get('kind') != 'human' or not review.get('reviewer') or review.get('independent') is not True:
        raise ValueError('Independent human review required; self-ratings are not an evaluation')
    if review.get('blind') is not True:
        raise ValueError('Reviewer must be blind to baseline/candidate identity')
    ratings = review['ratings']
    if set(ratings) != {c['id'] for c in case['criteria']}:
        raise ValueError('Review must cover exactly all criteria')
    earned, total, critical, unknown = 0, 0, [], []
    for c in case['criteria']:
        r = ratings[c['id']]
        if r['verdict'] not in ('pass', 'fail', 'unknown') or not r.get('reason'):
            raise ValueError('Invalid judgement')
        if not r.get('evidence'): raise ValueError('Cited run evidence required')
        if all(ref['file'] in ('case.json','metrics.json') for ref in r['evidence']):
            raise ValueError('A source fixture or metrics alone cannot prove agent behaviour')
        for ref in r['evidence']:
            if ref['file'] not in run['evidence_files']:
                raise ValueError('Evidence outside sealed run')
            lines = (folder/ref['file']).read_text().splitlines()
            a, b = ref['start'], ref['end']
            if not isinstance(a, int) or not isinstance(b, int) or not 1 <= a <= b <= len(lines):
                raise ValueError('Invalid evidence line range')
        total += c['weight']
        if r['verdict'] == 'pass': earned += c['weight']
        elif r['verdict'] == 'unknown': unknown.append(c['id'])
        elif c['critical']: critical.append(c['id'])
    return dict(status='incomplete' if unknown else 'scored', behaviour_measured=not unknown,
        case_id=run['case_id'], score=round(100*earned/total, 2), critical_failures=critical,
        unknown=unknown, run=run, metrics=read(folder/'metrics.json'),
        review_sha256=digest(review_path.read_bytes()))


def compare(folders, suite=SUITE, minimum_repeats=3):
    if minimum_repeats < 3: raise ValueError('At least three repetitions per case and arm')
    expected = {read(p)['id']:case_hash(read(p)) for p in (Path(suite)/'cases').glob('*.json')}
    if not expected: raise ValueError('Empty suite')
    scored = [score(p) for p in folders]
    complete = [s for s in scored if s['status'] == 'scored']
    if len(complete) != len(scored):
        return dict(status='not_measured', reason='Missing complete independent reviews', behaviour_improved=None)
    # Same runtime/model/settings and fixed source fixture across every pair.
    identities = {(s['run']['runtime_sha256'],s['run']['tooling_sha256'], s['run']['model'], fingerprint(s['run']['settings'])) for s in complete}
    if len(identities) > 1: raise ValueError('Runtime/tooling/model/settings differ; cannot attribute effect to plugin')
    by_key, plugins = {}, {'baseline':set(), 'candidate':set()}
    for s in complete:
        r = s['run']
        if r['arm'] not in plugins: raise ValueError('Unknown comparison arm')
        if expected.get(r['case_id']) != r['case_sha256']: raise ValueError('Case/source fixture drift')
        key = (r['case_id'], r['replicate'], r['arm'])
        if key in by_key: raise ValueError('Duplicate run; cannot count one run twice')
        by_key[key] = s
        plugins[r['arm']].add(r['plugin_sha256'])
    missing = [(case, n, arm) for case in expected for n in range(1,minimum_repeats+1)
        for arm in plugins if (case,n,arm) not in by_key]
    if missing:
        return dict(status='not_measured', reason='Incomplete paired suite',
            missing_runs=len(missing), behaviour_improved=None)
    if any(len(p) != 1 for p in plugins.values()): raise ValueError('Mixed plugin revisions within one arm')
    if plugins['baseline'] == plugins['candidate']: raise ValueError('Identical plugins; not an optimization comparison')
    reps = {(case,n) for case,n,arm in by_key}
    if any((case,n,arm) not in by_key for case,n in reps for arm in plugins):
        raise ValueError('Unpaired extra runs')
    per_case = {}
    for case in sorted(expected):
        pairs = [(by_key[(case,n,'baseline')], by_key[(case,n,'candidate')]) for c,n in sorted(reps) if c == case]
        per_case[case] = dict(baseline=statistics.mean(a['score'] for a,b in pairs),
            candidate=statistics.mean(b['score'] for a,b in pairs),
            delta=statistics.mean(b['score']-a['score'] for a,b in pairs))
    old_fail = sum(len(s['critical_failures']) for s in complete if s['run']['arm']=='baseline')
    new_fail = sum(len(s['critical_failures']) for s in complete if s['run']['arm']=='candidate')
    delta = statistics.mean(s['delta'] for s in per_case.values())
    regression = any(s['delta'] < 0 for s in per_case.values())
    # A conservative acceptance rule, explicitly NOT a statistical proof.
    improved = new_fail == 0 and not regression and delta >= 5
    secondary = {arm:{metric:statistics.median(s['metrics'][metric] for s in complete if s['run']['arm']==arm)
        for metric in ('elapsed_seconds','tool_calls','user_questions')} for arm in plugins}
    return dict(status='measured', behaviour_improved=improved, mean_paired_delta=round(delta,2),
        critical_failures=dict(baseline=old_fail,candidate=new_fail), per_case=per_case,
        secondary_medians=secondary, paired_runs=len(reps),
        interpretation='Regression acceptance rule; known authored fixtures, no claim of unseen-building accuracy or statistical significance')


def lint(plugin=PLUGIN):
    plugin = Path(plugin)
    skills = list((plugin/'skills').glob('*/SKILL.md'))
    problems = []
    metrics = {}
    for skill in skills:
        text = skill.read_text()
        metrics[skill.parent.name] = dict(lines=len(text.splitlines()), words=len(text.split()))
        if len(text.split()) > 900: problems.append(f'Entrypoint too large: {skill}')
        if 'process-core.md' not in text: problems.append(f'Missing common process: {skill}')
    for p in (plugin/'skills').rglob('*.md'):
        for link in re.findall(r'\]\(([^)]+)\)', p.read_text()):
            if '://' in link or link.startswith('#'): continue
            target = (p.parent/link.split('#')[0]).resolve()
            if not target.is_relative_to(plugin.resolve()) or not target.exists():
                problems.append(f'Broken/outside reference {p.relative_to(plugin)}: {link}')
    cases = list((SUITE/'cases').glob('*.json'))
    for p in cases: validate_case(read(p))
    if len({read(p)['id'] for p in cases}) != len(cases): problems.append('Duplicate case ids')
    return dict(passed=not problems, problems=problems, entrypoints=metrics, regression_cases=len(cases),
        behaviour_measured=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p=sub.add_parser('snapshot');p.add_argument('--plugin',type=Path,default=PLUGIN);p.add_argument('--output',type=Path,required=True)
    p=sub.add_parser('lint');p.add_argument('--plugin',type=Path,default=PLUGIN)
    p=sub.add_parser('start');p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--case',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--model',required=True);p.add_argument('--settings',type=json.loads,required=True);p.add_argument('--replicate',type=int,required=True);p.add_argument('--arm',choices=['baseline','candidate'],required=True)
    p=sub.add_parser('seal');p.add_argument('--run',type=Path,required=True)
    p=sub.add_parser('score');p.add_argument('--run',type=Path,required=True)
    p=sub.add_parser('compare');p.add_argument('runs',type=Path,nargs='*');p.add_argument('--suite',type=Path,default=SUITE)
    args=parser.parse_args()
    if args.command=='snapshot': result=snapshot(args.plugin,args.output)
    elif args.command=='lint': result=lint(args.plugin)
    elif args.command=='start': result=start(args.snapshot,args.case,args.output,args.model,args.settings,args.replicate,args.arm)
    elif args.command=='seal': result=seal(args.run)
    elif args.command=='score': result=score(args.run)
    else: result=compare(args.runs,args.suite)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if args.command=='lint' and not result['passed']: raise SystemExit(1)


if __name__=='__main__': main()
