"""Compare explicit, hash-bound PENB runs without target fitting or implicit files.

Input-equivalence evidence, source-bound numerical bounds, normative acceptance,
whole-PENB acceptance and freshness are separate. Never upgrades a descriptive
comparison, historical native output, or prescribed-Q component to full PENB.
"""
from __future__ import annotations
import argparse
import calendar
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))

SCHEMA = 'penb-parity-run-v1'
PURPOSES = ('actual', 'classification', 'requirement')
SHA = re.compile(r'^[0-9a-f]{64}$')
UNITS = {'Wh': ('energy', 1.), 'kWh': ('energy', 1000.), 'W': ('power', 1.), 'kW': ('power', 1000.),
         'degC': ('temperature', 1.), 'm3/h': ('flow', 1.), 'dimensionless': ('dimensionless', 1.)}

class ParityError(ValueError):
    """Invalid, stale or ambiguous evidence; not a numerical solver finding."""


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> dict:
    def invalid(value): raise ParityError('Non-finite JSON value: ' + value)
    data = json.loads(path.read_text(encoding='utf-8'), parse_constant=invalid)
    if not isinstance(data, dict): raise ParityError('JSON object required: ' + str(path))
    return data


def required_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip(): raise ParityError('Missing ' + label)
    return value


def required_sha(value: Any, label: str) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value): raise ParityError('Invalid SHA256: ' + label)
    return value


def artifact(entry: dict, base: Path) -> Path:
    if not isinstance(entry, dict): raise ParityError('Artifact object required')
    path = Path(required_text(entry.get('path'), 'artifact.path'))
    if not path.is_absolute(): path = base / path
    path = path.resolve()
    expected = required_sha(entry.get('sha256'), str(path))
    if not path.is_file() or digest(path) != expected: raise ParityError('Stale/missing artifact: ' + str(path))
    return path


def stamp(value: Any, label: str) -> datetime:
    try: d = datetime.fromisoformat(required_text(value, label).replace('Z', '+00:00'))
    except (ValueError, TypeError) as e: raise ParityError('Invalid timestamp: ' + label) from e
    if d.tzinfo is None: raise ParityError('Timezone required: ' + label)
    return d.astimezone(timezone.utc)


def source_guard(engine: dict, base: Path) -> dict:
    source = engine.get('source_manifest')
    if source is None: return {'verified': False, 'files': 0}
    path = artifact(source, base)
    values = load_json(path)
    root = Path(required_text(source.get('root'), 'source_manifest.root'))
    if not root.is_absolute(): root = base / root
    root = root.resolve()
    for name, expected in values.items():
        rel = Path(name)
        if rel.is_absolute() or '..' in rel.parts: raise ParityError('Unsafe source manifest key: ' + name)
        required_sha(expected, name)
        p = root / rel
        if not p.is_file() or digest(p) != expected: raise ParityError('Engine/source mismatch: ' + name)
    if not values: raise ParityError('Empty source manifest')
    return {'verified': True, 'files': len(values), 'sha256': digest(path), 'root': str(root)}


def clock(raw: dict) -> dict:
    expected = {'hours': 8760, 'time_basis': 'local_standard', 'interval_hours': 1,
                'hour_label': 'hour_ending', 'daylight_saving': False}
    if not isinstance(raw, dict) or any(raw.get(k) != v for k, v in expected.items()):
        raise ParityError('Explicit8760 non-DST one-hour standard-time clock required')
    if type(raw.get('hours')) is not int or isinstance(raw.get('interval_hours'), bool) or raw.get('daylight_saving') is not False:
        raise ParityError('Clock uses invalid boolean/integer types')
    year = raw.get('year')
    if not isinstance(year, int) or isinstance(year, bool) or year < 1900 or year > 2200 or calendar.isleap(year):
        raise ParityError('Explicit non-leap clock year required')
    return {**expected, 'year': year}


def finite_number(raw: Any, label: str) -> float:
    try:
        if isinstance(raw, bool): raise ValueError('bool is not a number')
        value = float(str(raw).strip().replace(',', '.'))
    except (ValueError, TypeError) as e: raise ParityError('Invalid number: ' + label) from e
    if not math.isfinite(value): raise ParityError('Nonfinite value: ' + label)
    return value


def integer(raw: Any, label: str) -> int:
    value = finite_number(raw, label)
    if not value.is_integer(): raise ParityError('Integer required: ' + label)
    return int(value)


def source_header_unit(column: str) -> str | None:
    bracket = re.search(r'\[([^\]]+)\]\s*$', column)
    if bracket:
        token = bracket.group(1).strip()
        return {'°C': 'degC', 'C': 'degC', 'm3/h': 'm3/h', 'm3/hour': 'm3/h'}.get(token, token)
    for suffix, unit in [('_kwh', 'kWh'), ('_wh', 'Wh'), ('_kw', 'kW'), ('_w', 'W'), ('_temperature_c', 'degC')]:
        if column.lower().endswith(suffix): return unit
    return None


def frame(spec: dict, base: Path, cache: dict) -> list[dict]:
    path = artifact(spec.get('artifact'), base)
    kind = spec.get('format')
    key = (str(path), kind, spec.get('encoding', 'utf-8-sig'), spec.get('delimiter', ','),
           spec.get('sheet'), spec.get('start_row'), spec.get('header_row'), spec.get('block'),
           spec.get('unit_row'), spec.get('value_column'), spec.get('unit'))
    if key in cache: return cache[key]
    if kind == 'csv':
        with path.open(encoding=spec.get('encoding', 'utf-8-sig'), newline='') as f:
            reader = csv.DictReader(f, delimiter=spec.get('delimiter', ','))
            if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise ParityError('Missing/duplicate CSV columns')
            rows = list(reader)
            if any(None in row for row in rows): raise ParityError('CSV row width changed')
    elif kind == 'energie_csv':
        # Reuse the preserved native parser, without its hardcoded historical main.
        from scripts.compare_penb_vendors_common import native_csv
        blocks = native_csv(path)
        block = spec.get('block')
        if type(block) is not int or block not in (0, 1, 2): raise ParityError('Explicit Energie CSV block0/1/2 required')
        names, values = blocks[block]
        if len(set(names)) != len(names): raise ParityError('Duplicate Energie column names')
        if any(len(row) != len(names) for row in values): raise ParityError('Energie CSV row width changed')
        rows = [dict(zip(names, row)) for row in values]
    elif kind == 'deksoft_xlsx':
        from openpyxl import load_workbook
        start, header = spec.get('start_row'), spec.get('header_row')
        if type(start) is not int or start < 1: raise ParityError('Explicit XLSX start_row required')
        if header is not None and (type(header) is not int or not 1 <= header < start):
            raise ParityError('Invalid XLSX header row')
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = book[required_text(spec.get('sheet'), 'XLSX sheet')]
            names = list(next(sheet.iter_rows(min_row=header, max_row=header, values_only=True))) if header else None
            unit_row = spec.get('unit_row')
            if unit_row is not None:
                if type(unit_row) is not int or not 1 <= unit_row < start: raise ParityError('Invalid XLSX unit_row')
                declared_units = list(next(sheet.iter_rows(min_row=unit_row, max_row=unit_row, values_only=True)))
                vc = str(spec.get('value_column'))
                vi = names.index(vc) if names else integer(vc, 'XLSX value column') - 1
                observed = declared_units[vi]
                observed = {'°C': 'degC', 'C': 'degC', 'm3/h': 'm3/h', '-': 'dimensionless'}.get(observed, observed)
                if observed != spec.get('unit'): raise ParityError('Declared unit disagrees with XLSX source unit row')
            values = [list(row) for row in sheet.iter_rows(min_row=start, values_only=True)]
            while values and all(v is None for v in values[-1]): values.pop()
            if names is not None and (any(not isinstance(n, str) for n in names) or len(set(names)) != len(names)):
                raise ParityError('Ambiguous XLSX header; use explicit1-based column indices')
            rows = [dict(zip(names, row)) if names else {str(i + 1): v for i, v in enumerate(row)} for row in values]
        finally: book.close()
    else: raise ParityError('Unsupported explicit format: ' + str(kind))
    cache[key] = rows
    return rows


def read_series(spec: dict, base: Path, c: dict, cache: dict) -> list[float]:
    rows = frame(spec, base, cache)
    if spec.get('zone_column') is not None:
        column = required_text(spec['zone_column'], 'zone_column')
        zone = required_text(spec.get('zone_id'), 'zone_id')
        if any(column not in row for row in rows): raise ParityError('Missing zone column')
        rows = [row for row in rows if str(row[column]) == zone]
    hcol = required_text(spec.get('hour_column'), 'hour_column')
    vcol = required_text(spec.get('value_column'), 'value_column')
    if len(rows) != 8760: raise ParityError('Exactly8760 rows required; got' + str(len(rows)))
    if any(hcol not in row or vcol not in row for row in rows): raise ParityError('Missing hour/value column')
    hours = [integer(row[hcol], 'hour') for row in rows]
    if hours != list(range(1, 8761)): raise ParityError('Missing, duplicate or unordered hourly clock')
    start = datetime(c['year'], 1, 1)
    for i, row in enumerate(rows):
        date = start + timedelta(hours=i)
        for key, expected in [('month_column', date.month), ('hour_ending_column', date.hour + 1)]:
            if spec.get(key) is not None:
                col = required_text(spec[key], key)
                if col not in row or integer(row[col], key) != expected: raise ParityError('Source clock mismatch: ' + key)
    unit = spec.get('unit')
    if unit not in UNITS: raise ParityError('Unsupported source unit: ' + str(unit))
    header_unit = source_header_unit(vcol)
    if header_unit is not None and header_unit != unit: raise ParityError('Declared unit disagrees with source column: ' + vcol)
    values = [finite_number(row[vcol], vcol) for row in rows]
    transformation = spec.get('transformation', 'identity')
    if transformation == 'positive_part': values = [max(v, 0.) for v in values]
    elif transformation == 'negative_part': values = [max(-v, 0.) for v in values]
    elif transformation != 'identity': raise ParityError('Unsupported transformation: ' + str(transformation))
    return values


def load_run(path: Path) -> dict:
    path = path.resolve(); data = load_json(path); base = path.parent
    if data.get('schema') != SCHEMA: raise ParityError('Unsupported run manifest schema')
    for key in ('run_id', 'case_id', 'tool', 'tool_version'): required_text(data.get(key), key)
    if data['tool'] not in ('rebuild','deksoft','energie'): raise ParityError('Unsupported tool identity')
    execution = data.get('execution', {})
    if execution.get('kind') not in ('executed', 'historical'): raise ParityError('Explicit executed/historical run required')
    if execution.get('started_at') is not None or execution.get('finished_at') is not None:
        begun, finished = stamp(execution.get('started_at'), 'started_at'), stamp(execution.get('finished_at'), 'finished_at')
        if finished < begun: raise ParityError('Run ended before it started')
    engine = data.get('engine', {})
    required_text(engine.get('version'), 'engine.version')
    if data['tool'] == 'rebuild': required_sha(engine.get('implementation_sha256'), 'implementation_sha256')
    guard = source_guard(engine, base)
    for entry in data.get('provenance_artifacts', []): artifact(entry, base)
    binding = data.get('input_binding', {})
    for key in ('contract_sha256', 'climate_sha256', 'clock_sha256', 'methods_sha256'):
        if binding.get(key) is not None or binding.get('status') != 'unproven':
            required_sha(binding.get(key), 'input_binding.' + key)
    for entry in binding.get('artifacts', []): artifact(entry, base)
    c = clock(data.get('clock'))
    purposes = data.get('purposes')
    if not isinstance(purposes, dict) or not purposes or any(k not in PURPOSES for k in purposes):
        raise ParityError('Explicit nonempty actual/classification/requirement purposes required')
    arrays, cache = {}, {}
    for purpose, values in purposes.items():
        if values.get('semantic_input_sha256') is not None or values.get('status') != 'unproven':
            required_sha(values.get('semantic_input_sha256'), purpose + '.semantic_input_sha256')
        specs = values.get('series')
        if not isinstance(specs, dict) or not specs: raise ParityError('Explicit series required: ' + purpose)
        arrays[purpose] = {name: read_series(spec, base, c, cache) for name, spec in specs.items()}
    return {'path': path, 'sha256': digest(path), 'data': data, 'base': base, 'source_guard': guard, 'clock': c, 'arrays': arrays}


def normalize(values: list[float], source_unit: str, quantity: dict, c: dict) -> list[float]:
    dimension, factor = UNITS[source_unit]
    wanted = quantity.get('dimension'); canonical = quantity.get('unit')
    if canonical not in UNITS: raise ParityError('Unsupported canonical unit')
    cd, cf = UNITS[canonical]
    if wanted == 'energy' and dimension == 'power' and cd == 'energy': factor *= c['interval_hours']
    elif wanted != dimension or cd != dimension: raise ParityError('Incompatible quantity dimension/unit')
    return [v * factor / cf for v in values]


def stats(left: list[float], right: list[float], quantity: dict, c: dict) -> dict:
    delta = [a - b for a, b in zip(left, right)]
    aggregation = quantity.get('aggregation', 'sum' if quantity['dimension'] == 'energy' else 'mean')
    if aggregation not in ('sum', 'mean'): raise ParityError('Unsupported aggregation')
    def total(items): return math.fsum(items) / (len(items) if aggregation == 'mean' else 1)
    def group(a, b):
        x, y = total(a), total(b)
        d = math.fsum(u-v for u,v in zip(a,b)) / (len(a) if aggregation == 'mean' else 1)
        return {'left': x, 'right': y, 'difference': d, 'relative_percent': (100. * d / abs(y)) if y else (0. if x == 0 else None)}
    year = group(left, right); months=[]; index=0
    for month in range(1, 13):
        n = calendar.monthrange(c['year'], month)[1] * 24
        months.append({'month': month, **group(left[index:index+n], right[index:index+n])});index += n
    peak_left = max(range(8760), key=lambda i: left[i]); peak_right=max(range(8760), key=lambda i: right[i])
    answer = {'unit': quantity['unit'], 'hours': 8760, 'aggregation': aggregation,
        'annual': year, 'monthly': months,
        'hourly': {'max_abs': max(map(abs, delta)), 'rms': math.sqrt(math.fsum(v*v for v in delta)/8760),
            'sum_abs': math.fsum(map(abs, delta)), 'signed_sum': math.fsum(delta),
            'first_different_hours': [i+1 for i,v in enumerate(delta) if v != 0][:20],
            'on_off_disagreement_hours': sum((a>0)!=(b>0) for a,b in zip(left,right)) if quantity['dimension'] in ('energy','power') else None},
        'peaks': {'left': {'value':left[peak_left],'hour':peak_left+1},'right': {'value':right[peak_right],'hour':peak_right+1}}}
    if quantity['dimension']=='energy' and quantity['unit']=='Wh': answer['annual_kwh']={k:v/1000 if v is not None else None for k,v in year.items() if k!='relative_percent'}
    def finite_tree(obj):
        if isinstance(obj,float) and not math.isfinite(obj): raise ParityError('Nonfinite aggregate')
        if isinstance(obj,dict):
            for v in obj.values(): finite_tree(v)
        elif isinstance(obj,list):
            for v in obj: finite_tree(v)
    finite_tree(answer)
    return answer


def equivalence(left: dict, right: dict, policy: dict, base: Path, purposes: list[str]) -> dict:
    reasons=[]
    a,b=left['data'],right['data']
    if a['case_id']!=b['case_id']: reasons.append('different_case_id')
    for side, d in [('left', a), ('right', b)]:
        if d['input_binding'].get('status') == 'unproven': reasons.append(side+'_input_binding_unproven')
        for purpose in purposes:
            if d['purposes'].get(purpose, {}).get('status') == 'unproven': reasons.append(side+'_'+purpose+'_semantic_input_unproven')
    if left['clock']!=right['clock']: reasons.append('different_clock')
    for field in ('contract_sha256','climate_sha256','clock_sha256','methods_sha256'):
        if a['input_binding'][field]!=b['input_binding'][field]: reasons.append('different_'+field)
    for purpose in purposes:
        if purpose not in a['purposes'] or purpose not in b['purposes']: reasons.append('missing_'+purpose)
        elif a['purposes'][purpose]['semantic_input_sha256']!=b['purposes'][purpose]['semantic_input_sha256']:
            reasons.append('different_'+purpose+'_semantic_input')
    item=policy.get('input_equivalence_evidence')
    if item is None: reasons.append('missing_reviewed_input_equivalence_evidence')
    else:
        proof_path=artifact(item,base);proof=load_json(proof_path);proof_base=proof_path.parent
        if proof.get('status')!='verified' or proof.get('case_id')!=a['case_id'] or proof.get('unresolved')!=[]:
            reasons.append('input_equivalence_not_closed')
        if proof.get('left_run_id')!=a['run_id'] or proof.get('right_run_id')!=b['run_id']:
            raise ParityError('Equivalence proof binds other runs')
        if proof.get('left_input_binding')!=a['input_binding'] or proof.get('right_input_binding')!=b['input_binding']:
            raise ParityError('Equivalence proof input/source mismatch')
        if not set(purposes).issubset(proof.get('purposes',[])): reasons.append('equivalence_scope_incomplete')
        reviews=proof.get('source_reviews',[])
        if not reviews: reasons.append('missing_equivalence_source_reviews')
        for entry in reviews:
            artifact(entry,proof_base);required_text(entry.get('locator'),'equivalence source locator')
    return {'status':'verified_for_declared_scope' if not reasons else 'inconclusive','reasons':reasons}


def declared_policy(left: dict, right: dict, policy: dict, policy_sha: str | None) -> list[str]:
    reasons=[]
    if policy_sha is None:return ['no_predeclared_policy']
    declared=stamp(policy.get('declared_at'),'policy declared_at')
    for side,run in [('left',left),('right',right)]:
        ex=run['data']['execution']
        if ex.get('predeclared_policy_sha256')!=policy_sha: reasons.append(side+'_policy_not_prebound')
        if ex['kind']=='historical': reasons.append(side+'_historical_run_not_fresh_paired_execution')
        elif ex.get('started_at') is None: reasons.append(side+'_run_timestamps_not_recorded')
        elif declared>stamp(ex['started_at'],'started_at'): reasons.append(side+'_policy_declared_after_run')
        pin = policy.get('expected_runs', {}).get(side, {})
        if 'tool_version' not in pin: reasons.append(side+'_engine_version_not_pinned')
        if run['data']['tool'] == 'rebuild' and 'implementation_sha256' not in pin: reasons.append(side+'_implementation_not_pinned')
    return reasons


def rule_review(rule: dict | None, quantity: dict, base: Path) -> list[str]:
    if rule is None:return ['missing_metric_specific_tolerance']
    source=rule.get('source')
    if not isinstance(source,dict):return ['missing_tolerance_source']
    artifact(source,base);required_text(source.get('locator'),'tolerance locator')
    kind=source.get('kind')
    reasons=[]
    if kind not in ('current_normative_rule','justified_numerical_bound'): reasons.append('display_or_unreviewed_bound_not_acceptance')
    if rule.get('unit')!=quantity['unit']:raise ParityError('Tolerance unit differs from canonical unit')
    for key in ('hourly','monthly','annual'):
        bound=rule.get(key)
        if not isinstance(bound,dict): reasons.append('missing_'+key+'_bound');continue
        for mode in ('absolute','relative'):
            v=bound.get(mode,0)
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0:
                raise ParityError('Invalid predeclared bound')
        if not any(k in bound for k in ('absolute','relative')):reasons.append('empty_'+key+'_bound')
    return reasons


def within(a: float, b: float, rule: dict) -> bool:
    return abs(a-b) <= rule.get('absolute',0.) + rule.get('relative',0.)*abs(b)


def compare_manifests(left_path: Path | str, right_path: Path | str, policy_path: Path | str | None=None, equivalence_path: Path | str | None=None) -> dict:
    left,right=load_run(Path(left_path)),load_run(Path(right_path))
    if policy_path is None:
        policy={'required_purposes':list(PURPOSES),'quantities':{}};base=Path.cwd();psha=None
    else:
        p=Path(policy_path).resolve();policy=load_json(p);base=p.parent;psha=digest(p)
        if policy.get('schema')!='penb-parity-policy-v1':raise ParityError('Unsupported policy schema')
    external_review = None
    if equivalence_path is not None:
        if policy.get('input_equivalence_evidence') is not None: raise ParityError('Cannot override a policy-pinned equivalence review')
        review_path = Path(equivalence_path).resolve()
        external_review = {'path':str(review_path),'sha256':digest(review_path)}
        policy = {**policy,'input_equivalence_evidence':external_review}
    comparator_sha=digest(Path(__file__).resolve())
    if policy.get('expected_comparator_sha256') is not None and policy['expected_comparator_sha256'] != comparator_sha:
        raise ParityError('Comparator implementation hash mismatch')
    purposes=policy.get('required_purposes',list(PURPOSES))
    if not isinstance(purposes,list) or not purposes or len(set(purposes))!=len(purposes) or any(p not in PURPOSES for p in purposes):raise ParityError('Invalid required purposes')
    quantities=policy.get('quantities')
    if not isinstance(quantities,dict) or not quantities:raise ParityError('Explicit canonical quantities and dimensions required')
    for side,run in [('left',left),('right',right)]:
        expected=policy.get('expected_runs',{}).get(side,{})
        for key in ('run_id','case_id','tool','tool_version'):
            if key in expected and expected[key]!=run['data'].get(key):raise ParityError('Manifest/version mismatch: '+side+'.'+key)
        if 'engine_version' in expected and expected['engine_version'] != run['data']['engine'].get('version'):
            raise ParityError('Engine version mismatch: '+side)
        if 'implementation_sha256'in expected and expected['implementation_sha256']!=run['data']['engine'].get('implementation_sha256'):
            raise ParityError('Engine implementation mismatch: '+side)
        if 'manifest_sha256'in expected and expected['manifest_sha256']!=run['sha256']:raise ParityError('Run manifest hash mismatch: '+side)
        if run['data']['tool']=='rebuild' and not run['source_guard']['verified']:
            # Metrics may still be described, but no parity acceptance without frozen sources.
            pass
    eq=equivalence(left,right,policy,base,purposes)
    predeclared=declared_policy(left,right,policy,psha)
    for side,run in [('left',left),('right',right)]:
        if run['data']['tool']=='rebuild' and not run['source_guard']['verified']:predeclared.append(side+'_source_guard_not_verified')
        if run['data'].get('evidence_kind','independent_prediction')!='independent_prediction':predeclared.append(side+'_component_or_replay_not_whole_prediction')
    comparisons=[];missing=[]
    for purpose in purposes:
        if purpose not in left['arrays'] or purpose not in right['arrays']:
            missing.append(purpose);continue
        for name,q in quantities.items():
            a,b=left['data']['purposes'][purpose],right['data']['purposes'][purpose]
            if name not in a['series']or name not in b['series']:
                comparisons.append({'purpose':purpose,'quantity':name,'status':'inconclusive','reasons':['missing_quantity']});continue
            x=normalize(left['arrays'][purpose][name],a['series'][name]['unit'],q,left['clock'])
            y=normalize(right['arrays'][purpose][name],b['series'][name]['unit'],q,right['clock'])
            result=stats(x,y,q,left['clock'])
            rule=policy.get('tolerances',{}).get(name)
            criteria_reasons=predeclared+rule_review(rule,q,base)
            reasons=list(criteria_reasons)
            if eq['status']!='verified_for_declared_scope':reasons+=eq['reasons']
            bounded=None
            if not criteria_reasons:
                bounded={'hourly':all(within(u,v,rule['hourly'])for u,v in zip(x,y)),
                    'monthly':all(abs(m['difference']) <= rule['monthly'].get('absolute',0.) + rule['monthly'].get('relative',0.)*abs(m['right']) for m in result['monthly']),
                    'annual':abs(result['annual']['difference']) <= rule['annual'].get('absolute',0.) + rule['annual'].get('relative',0.)*abs(result['annual']['right'])}
            if reasons:state='inconclusive'
            else:state='within_predeclared_source_bound'if all(bounded.values())else'different'
            arithmetic='not_scored'if bounded is None else('within_predeclared_bound_conditional_on_inputs'if all(bounded.values())else'outside_predeclared_bound_conditional_on_inputs')
            comparisons.append({'purpose':purpose,'quantity':name,'status':state,'reasons':list(dict.fromkeys(reasons)),'arithmetic_bound_evaluation':arithmetic,'input_equivalence_status':eq['status'],'checks':bounded,**result})
    states=[r['status']for r in comparisons]
    overall='inconclusive'if missing or not states or'inconclusive'in states else('different'if'different'in states else'within_predeclared_source_bound')
    for run in (left,right):
        if digest(run['path']) != run['sha256']: raise ParityError('Run manifest changed during comparison')
        source_guard(run['data']['engine'],run['base'])
        for entry in run['data'].get('provenance_artifacts', []) + run['data']['input_binding'].get('artifacts', []):
            artifact(entry,run['base'])
        for purpose in run['data']['purposes'].values():
            for spec in purpose['series'].values(): artifact(spec['artifact'],run['base'])
    if policy_path is not None:
        if digest(Path(policy_path).resolve()) != psha: raise ParityError('Policy changed during comparison')
        if policy.get('input_equivalence_evidence') is not None:
            proof_path=artifact(policy['input_equivalence_evidence'],base);proof = load_json(proof_path)
            for entry in proof.get('source_reviews', []): artifact(entry,proof_path.parent)
        for rule in policy.get('tolerances', {}).values():
            if isinstance(rule,dict) and isinstance(rule.get('source'),dict): artifact(rule['source'],base)
    return {'schema':'penb-parity-comparison-v1','comparator_implementation_sha256':comparator_sha,'status':overall,'input_equivalence':eq,'required_purposes':purposes,
        'missing_purposes':missing,'quantity_grades':{purpose:{r['quantity']:r['status'] for r in comparisons if r['purpose']==purpose} for purpose in purposes},'comparisons':comparisons,'run_sources':{side:{'path':str(r['path']),'sha256':r['sha256'],
            'run_id':r['data']['run_id'],'case_id':r['data']['case_id'],'tool':r['data']['tool'],'tool_version':r['data']['tool_version'],
            'engine':r['data']['engine'],'source_guard':r['source_guard'],'execution':r['data']['execution']}
            for side,r in [('left',left),('right',right)]},'policy_sha256':psha,'external_equivalence_review':external_review,
        'new_vendor_runs_performed_by_comparator':0,'expected_outputs_changed':False,'tolerances_changed':False,
        'current_normative_acceptance':False,'complete_penb_accepted':False,'can_issue':False,
        'scope':'Declared numerical compatibility only; independent current normative, complete-document and installed-plugin gates remain separate.'}


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--left',type=Path,required=True);parser.add_argument('--right',type=Path,required=True)
    parser.add_argument('--policy',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--equivalence',type=Path,help='Separate root-reviewed input-equivalence proof; keeps pre-run numerical policy byte-identical.')
    args=parser.parse_args()
    try:
        if args.output.exists():raise ParityError('New immutable output path required')
        result=compare_manifests(args.left,args.right,args.policy,args.equivalence)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        print(json.dumps({'output':str(args.output),'status':result['status'],'comparisons':len(result['comparisons']),'missing_purposes':result['missing_purposes'],'can_issue':False}))
        return 0 if result['status']=='within_predeclared_source_bound'else 1
    except (ParityError,ValueError,OSError,KeyError)as exc:
        print(json.dumps({'status':'invalid_evidence','error':str(exc),'can_issue':False}));return 2

if __name__=='__main__':raise SystemExit(main())
