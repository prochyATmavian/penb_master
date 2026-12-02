"""Run the complete current PENB software regression without old norm targets.

This executes software checks; a green pytest run does NOT accept normative
target discrepancies or grant PENB issuance. The independent evidence reports
are assessed as separate gates by the E2E report.
"""
import argparse
import ast
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_FILES = {
    'test_penb_iso_suite.py': 'Původní neúplný diagnostický přepis je nahrazen šesti současnými samostatnými zadáními.',
    'test_penb_public_benchmarks.py': 'Historické PENB a neověřená vydání skladeb nejsou přejímkou současného postupu.',
}
EXCLUDED_TESTS = {
    'test_penb_normative.py::test_public_mpo_components_strict_zero_percent_and_visible_unresolved_totals': 'Historický příklad MPO2014 není současný přejímací cíl.',
    'test_penb_boiler.py::test_sound_draft_components_match_without_accepting_broken_full_example': 'Hodnoty návrhu kotlové normy2013 nejsou zkouškou finálního současného vydání.',
    'test_penb_boiler.py::test_reference_report_keeps_component_matches_separate_from_full_acceptance': 'I tato kontrola reportu spouští šest historických hodnot kotlového návrhu2013; do současné přejímky nepatří.',
    'test_penb_distribution.py::test_original_saved_components_agree_but_bad_full_workbook_is_rejected': 'Hodnoty návrhu rozvodové normy2014 nejsou zkouškou finálního současného vydání.',
    'test_penb_reference_resolutions.py::test_mpo_joint_rounding_witness_is_a_constraint_diagnostic_not_original_data': 'Diagnostika historického příkladu MPO2014 nepatří do současné sady.',
    'test_penb_reference_resolutions.py::test_distribution_references_are_separate_and_rejected_full_case_stays_visible': 'Diagnostika návrhu rozvodové normy2014 nepatří do současné sady.',
}


def selection():
    selected = []
    excluded = []
    for path in sorted((ROOT/'tests').glob('test_*.py')):
        if not any(s in path.stem for s in ('penb', 'epb', 'energie_windows')):
            continue
        if path.name in EXCLUDED_FILES:
            excluded.append(dict(path=str(path.relative_to(ROOT)), reason=EXCLUDED_FILES[path.name]))
            continue
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test_'):
                short = path.name+'::'+node.name
                full = str(path.relative_to(ROOT))+'::'+node.name
                if short in EXCLUDED_TESTS:
                    excluded.append(dict(path=full, reason=EXCLUDED_TESTS[short]))
                else:
                    selected.append(full)
    return selected, excluded


def run(output,shards=1):
    output.mkdir(parents=True, exist_ok=True)
    selected, excluded = selection()
    source = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted((ROOT/'backend').glob('*.py'))}
    record = dict(selected=selected, excluded=excluded, source_sha256=source,
                  historical_targets_executed=False, software_tests_are_normative_acceptance=False)
    (output/'selection.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n')
    environment = dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1',
                       VECLIB_MAXIMUM_THREADS='1', MKL_NUM_THREADS='1',
                       REBUILD_PENB_QA_ROOT=str((output/'annual-documents').resolve()))
    if shards==1:
        command = [sys.executable, '-m', 'pytest', '-q', '--tb=short', *selected,
                   '--basetemp', str(output/'pytest-data'), '--junitxml', str(output/'regression.xml')]
        with (output/'regression.log').open('w') as log:
            code = subprocess.call(command, cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
    else:
        # Every parametrized case runs once in a separate process shard;
        # databases, PDF outputs and runtime archives never share write paths.
        collection=subprocess.run([sys.executable,'-m','pytest','--collect-only','-q',*selected],
            cwd=ROOT,env=environment,capture_output=True,text=True)
        (output/'collection.log').write_text(collection.stdout+collection.stderr)
        if collection.returncode:raise RuntimeError('Nelze sestavit úplný seznam zkoušek.')
        nodes=[line.strip() for line in collection.stdout.splitlines() if line.startswith('tests/') and '::' in line]
        if len(nodes)!=len(set(nodes)) or not nodes:raise RuntimeError('Nejednoznačná kolekce zkoušek.')
        groups=[[] for _ in range(shards)]
        for node in nodes:groups[int(hashlib.sha256(node.encode()).hexdigest(),16)%shards].append(node)
        dump=dict(shards=groups,total_cases=len(nodes),each_case_exactly_once=True,source_sha256=source)
        (output/'shards.json').write_text(json.dumps(dump,ensure_ascii=False,indent=2)+'\n')
        def execute(index):
            folder=output/('shard-'+str(index));folder.mkdir()
            local_env=dict(environment,REBUILD_PENB_QA_ROOT=str(folder/'annual-documents'))
            command=[sys.executable,'-m','pytest','-q','--tb=short',*groups[index],
                '--basetemp',str(folder/'pytest-data'),'--junitxml',str(folder/'regression.xml')]
            with (folder/'regression.log').open('w') as log:
                return subprocess.call(command,cwd=ROOT,env=local_env,stdout=log,stderr=subprocess.STDOUT)
        with concurrent.futures.ThreadPoolExecutor(max_workers=shards) as pool:codes=list(pool.map(execute,range(shards)))
        merged=ET.Element('testsuites')
        observed=[]
        for index in range(shards):
            folder=output/('shard-'+str(index));tree=ET.parse(folder/'regression.xml').getroot()
            for suite in tree:merged.append(suite)
            observed.extend((c.get('classname'),c.get('name')) for c in tree.findall('.//testcase'))
            for document in (folder/'annual-documents').glob('*/report.pdf'):
                target=output/'annual-documents'/('s'+str(index)+'--'+document.parent.name)
                shutil.copytree(document.parent,target)
        if len(observed)!=len(nodes) or len(set(observed))!=len(nodes):raise RuntimeError('Ztracená nebo duplicitní zkouška v paralelní sadě.')
        ET.ElementTree(merged).write(output/'regression.xml',encoding='utf-8',xml_declaration=True)
        (output/'regression.log').write_text('\n'.join('SHARD '+str(i)+'\n'+(output/('shard-'+str(i))/'regression.log').read_text() for i in range(shards)))
        code=max(codes)
    after = {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in source}
    if after != source:
        raise RuntimeError('Během zkoušek se změnil backend; výsledky nelze přisoudit jednomu vydání.')
    (output/'execution.json').write_text(json.dumps(dict(exit_code=code, source_unchanged=True,
        selected_functions=len(selected), excluded=len(excluded),shards=shards), indent=2)+'\n')
    return code


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--shards',type=int,choices=range(1,5),default=1)
    args=parser.parse_args()
    raise SystemExit(run(args.output.resolve(),args.shards))
