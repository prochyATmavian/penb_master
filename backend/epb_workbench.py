"""Reproducible EPB research calculations, isolated from normative receipts."""
import csv
import gzip
import hashlib
import html
import io
import json
from pathlib import Path
import time
import sys
from typing import Literal
import zipfile

from pydantic import Field, model_validator

from . import epb_ground, epb_research, epb_building, penb_hourly, store
from .models import Model

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'validation/penb/epb-2026'
ORIGINAL_SHA256 = '53563bf1fe4b5dbf9cff59768532ff6edafd49598361d994f859e41a1d2edb8e'
SOURCE_URL = 'https://epb.center/document/demo-en-iso-52016-1/'
RUNTIME = dict(python=sys.version.split()[0],**epb_research.RUNTIME)
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()+epb_research.IMPLEMENTATION_SHA256.encode()
    +epb_building.IMPLEMENTATION_SHA256.encode()+penb_hourly.IMPLEMENTATION_SHA256.encode()+json.dumps(RUNTIME,sort_keys=True).encode()
    +b''.join((Path(__file__).parent/name).read_bytes() for name in ['penb.py','penb_normative.py','penb_validation.py'])).hexdigest()
CASES = {'BEST600':('BEST600-hourly','Lehká budova EPB · BEST600'),
         'BEST940':('BEST940-hourly','Těžká budova s útlumem EPB · BEST940'),
         'SFHn':('SFHn-research','Rodinný dům se zeminou EPB · Štrasburk'),
         'MuZo':('MuZo','Tři místnosti EPB · společné příčky · výzkumné rozšíření')}


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): digest.update(block)
    return digest.hexdigest()


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


class Run(Model):
    revision: int
    case_id: Literal['BEST600','BEST940','SFHn','MuZo','custom']
    case: epb_building.Building | epb_research.Zone | penb_hourly.HourlyZone | None = None
    heating_offset_k: float = Field(default=0, ge=-10, le=5)
    acknowledgement: Literal['research_not_penb']

    @model_validator(mode='after')
    def custom_case(self):
        if (self.case_id == 'custom') != (self.case is not None):
            raise ValueError('Vlastní zadání vyžaduje case_id=custom a úplný strukturovaný vstup; příklad EPB vlastní vstup nepřijímá.')
        return self


def catalogue():
    items = []
    for key,(filename,label) in CASES.items():
        path = DATA / (filename+'.json')
        available = path.is_file()
        if available:
            manifest = json.loads(path.read_text())
            available = (DATA/manifest.get('source_archive','demo.zip')).is_file() and all((DATA/manifest[x+'_file']).is_file() for x in ['input','expected'])
        items.append(dict(id=key,label=label,available=available,
            scope='Publikovaný příklad EPB, nikoli geometrie vybraného projektu.'))
    return dict(version='epb-research-workbench-2', source_url=SOURCE_URL,
        edition='3.00 / 2026-02-16', source_archive_sha256=ORIGINAL_SHA256,
        cases=items, can_run_without_normative_intake=True,
        can_issue=False, full_czech_penb_validated=False, energyplus_used=False,
        execution='Vlastní lokální implementace rovnic z tabulek; Excel ani VBA se nespouštějí.',
        license='Originály EPB CC BY-NC-ND 4.0 zůstávají lokálně pro nekomerční výzkum; nejsou součástí pluginu ani výsledkového ZIP.',
        schemas=dict(run=Run.model_json_schema(), zone=epb_research.Zone.model_json_schema(), slab=epb_ground.Slab.model_json_schema(),building=epb_building.Building.model_json_schema()),
        unsupported=['Suterény, zavěšené podlahy a okrajová izolace mimo ověřený rozsah desky.',
            'Úplné normové ověření vícezónového rozšíření; převod projektu a přenos vzduchu poskytuje samostatná pracovní větev.',
            'Podrobné normové soustavy, vlhkost a úplný platný PENB; pracovní TZB/OZE a česká reference mají vlastní průchod do neověřeného PDF.'])


def load_case(case_id):
    if case_id not in CASES: raise ValueError('Neznámý publikovaný příklad EPB.')
    manifest = json.loads((DATA/(CASES[case_id][0]+'.json')).read_text())
    expected_original = '315134fb71634048484c17c3ff8f13d27660ed2a2d4255cee17c80ba02dc159b' if case_id=='MuZo' else ORIGINAL_SHA256
    if manifest['source_archive_sha256'] != expected_original or sha(DATA/manifest.get('source_archive','demo.zip')) != expected_original:
        raise ValueError('Otisk původního balíčku EPB neodpovídá.')
    path = DATA / manifest['input_file']
    if path.parent != DATA or sha(path) != manifest['input_sha256']:
        raise ValueError('Otisk vstupů EPB neodpovídá; výpočet zastaven.')
    raw = json.loads(gzip.decompress(path.read_bytes()))
    model = epb_building.Building if case_id=='MuZo' else epb_research.Zone if case_id == 'SFHn' else penb_hourly.HourlyZone
    return model.model_validate(raw), {k:v for k,v in manifest.items() if not k.startswith('expected')}


def compute(case, *, include_hourly=True):
    if isinstance(case,epb_building.Building):
        return epb_building.calculate(case,include_hourly=include_hourly)
    if isinstance(case, epb_research.Zone):
        return epb_research.calculate(case,include_hourly=include_hourly)
    return penb_hourly.calculate(case,include_hourly=include_hourly)


def reference_comparison(case_id, result):
    """Compare AFTER calculation; expected values never enter the solver."""
    if case_id=='custom':
        return dict(status='not_available',meaning='Pro vlastní zadání není nezávislý publikovaný výsledek; nejedná se o validaci budovy.')
    from .penb_validation import compare
    manifest=json.loads((DATA/(CASES[case_id][0]+'.json')).read_text())
    path=DATA/manifest['expected_file']
    if path.parent!=DATA or sha(path)!=manifest['expected_sha256']:
        raise ValueError('Otisk nezávislých očekávaných výsledků EPB neodpovídá.')
    expected=json.loads(gzip.decompress(path.read_bytes()))
    if case_id=='MuZo':
        differences=[]
        for zone in result['zones']:
            target=expected[zone['id']]
            differences.append(dict(zone_id=zone['id'],**{key:dict(calculated=zone[key],source=target[key],difference=zone[key]-target[key])
                for key in ['annual_heating_need_kwh','annual_cooling_need_kwh']},
                maximum_operative_difference_k=max(abs(h['zones'][zone['id']]['operative_temperature_c']-t['operative_temperature_c'])
                    for h,t in zip(result['hourly'],target['hourly']))))
        return dict(status='diagnostic',differences=differences,source_url=SOURCE_URL,expected_sha256=manifest['expected_sha256'],
            meaning=manifest['limitation']+' Rozdíly jsou zveřejněné bez účelové tolerance; tento zdroj není přesnou referencí současného řešiče.')
    if case_id=='SFHn': expected=expected['thermal']
    tolerance=manifest['tolerance']
    checks=[compare(k,result[k],expected[k],absolute=tolerance['absolute_kwh']) for k in ['annual_heating_need_kwh','annual_cooling_need_kwh']]
    for actual,target in zip(result['monthly'],expected['monthly']):
        checks.extend(compare(f'month{target["month"]:02d}.{k}',actual[k],target[k],absolute=tolerance['absolute_kwh']) for k in ['heating_need_kwh','cooling_need_kwh'])
    for key in ['power_w','operative_temperature_c','air_temperature_c','radiant_temperature_c']:
        error=max(abs(a[key]-b[key]) for a,b in zip(result['hourly'],expected['hourly']))
        checks.append(compare('8760h.max_abs_error.'+key,error,0.,absolute=tolerance['absolute_w'] if key=='power_w' else tolerance['absolute_k']))
    return dict(status='pass' if all(x['status']=='pass' for x in checks) else 'fail',
        checks=checks,failed_checks=sum(x['status']=='fail' for x in checks),
        source_url=SOURCE_URL,expected_sha256=manifest['expected_sha256'],tolerance=tolerance,
        meaning='Přísná numerická reprodukce výchozího publikovaného příkladu; projektové kritérium není normová mez přijatelnosti ani validace celého PENB.')


def shifted(case, offset):
    if isinstance(case,epb_building.Building):
        value=case.model_dump(mode='json')
        value['zones']=[shifted(z,offset).model_dump(mode='json') if z.heating_capacity_w>0 else z.model_dump(mode='json') for z in case.zones]
        return epb_building.Building.model_validate(value)
    value = case.model_dump(mode='json')
    for hour in value['hours']: hour['heating_setpoint_c'] += offset
    if value.get('ground') and offset:
        g=value['ground']
        heating_design=max(h.heating_setpoint_c for h in case.hours)
        cooling_design=min(h.cooling_setpoint_c for h in case.hours)
        if abs(g['internal_mean_c']-g['internal_amplitude_k']-heating_design)>1e-7 or abs(g['internal_mean_c']+g['internal_amplitude_k']-cooling_design)>1e-7:
            raise ValueError('Teplotní harmonika zeminy není odvozena ze zadaných mezí vytápění a chlazení; pro variantu je nutné dodat výslovně upravený model zeminy.')
        # Same explicit design-temperature convention as the published EPB
        # example: mean=(heating+cooling)/2, amplitude=(cooling-heating)/2.
        g['internal_mean_c']+=offset/2
        g['internal_amplitude_k']-=offset/2
    # No hidden clipping when a heating setpoint would cross cooling.
    return type(case).model_validate(value)


def report_html(result):
    e = lambda x:html.escape(str(x),quote=True)
    scenario,baseline = result['scenario'],result['baseline']
    rows = ''.join('<tr><td>'+str(a['month'])+'</td><td>'+f'{a["heating_need_kwh"]:.2f}'+'</td><td>'+f'{b["heating_need_kwh"]:.2f}'+'</td><td>'+f'{b["cooling_need_kwh"]:.2f}'+'</td></tr>' for a,b in zip(baseline['monthly'],scenario['monthly']))
    warnings = list(dict.fromkeys([*result['warnings'],*scenario.get('warnings',[])]))
    zone_table=''
    if scenario.get('zones'):
        zone_table='<h2>Místnosti</h2><table><tr><th>Zóna</th><th>Výchozí teplo kWh</th><th>Varianta teplo kWh</th><th>Varianta chlad kWh</th><th>Hodiny nedotápění</th></tr>'+''.join(
            '<tr><td>'+e(b['name'])+'</td><td>'+f'{a["annual_heating_need_kwh"]:.2f}'+'</td><td>'+f'{b["annual_heating_need_kwh"]:.2f}'+'</td><td>'+f'{b["annual_cooling_need_kwh"]:.2f}'+'</td><td>'+str(b['unmet_heating_hours'])+'</td></tr>' for a,b in zip(baseline['zones'],scenario['zones']))+'</table>'
    diagnostics=''
    if result['reference_comparison'].get('differences'):
        diagnostics='<h2>Rozdíly proti původní iteraci EPB</h2><p>Odlišné algoritmy hranic; nejde o úspěšnou normovou zkoušku.</p><table><tr><th>Zóna</th><th>Teplo EPB kWh</th><th>Společný řešič kWh</th><th>Rozdíl tepla kWh</th><th>Rozdíl chladu kWh</th><th>Max. rozdíl operativní teploty K</th></tr>'+''.join(
            '<tr><td>'+e(d['zone_id'])+'</td>'+''.join('<td>'+f'{v:.6f}'+'</td>' for v in [d['annual_heating_need_kwh']['source'],d['annual_heating_need_kwh']['calculated'],d['annual_heating_need_kwh']['difference'],d['annual_cooling_need_kwh']['difference'],d['maximum_operative_difference_k']])+'</tr>' for d in result['reference_comparison']['differences'])+'</table>'
    return ('<!doctype html><html lang="cs"><meta charset="utf-8"><title>Výzkumný výpočet EPB</title>'
        '<style>body{font:16px/1.6 system-ui;max-width:1000px;margin:40px auto;padding:0 20px;color:#203c35}h1{font-weight:500}table{border-collapse:collapse;width:100%}td,th{padding:9px;border-bottom:1px solid #ddd;text-align:right}th:first-child,td:first-child{text-align:left}small{overflow-wrap:anywhere}li{margin:7px 0}</style>'
        '<h1>Výzkumný výpočet podle tabulek EPB Center</h1><p>'+e(result['input_label'])+'</p><p>Nejde o PENB. Výpočet byl skutečně proveden lokálně bez EnergyPlus a bez spuštění Excelu nebo VBA.</p>'
        '<p>Vytápění: '+f'{baseline["annual_heating_need_kwh"]:.2f}'+' → '+f'{scenario["annual_heating_need_kwh"]:.2f}'+' kWh/rok. Změna nastavení vytápění: '+e(result['heating_offset_k'])+' K.</p>'
        '<table><tr><th>Měsíc</th><th>Výchozí teplo kWh</th><th>Varianta teplo kWh</th><th>Varianta chlad kWh</th></tr>'+rows+'</table>'
        +zone_table+'<p>Nezávislá kontrola výchozího příkladu: '+e(result['reference_comparison']['status'])+'. '+e(result['reference_comparison']['meaning'])+'</p>'+diagnostics
        +'<h2>Rozsah a předpoklady</h2><ul>'+''.join('<li>'+e(x)+'</li>' for x in warnings)+'</ul>'
        '<p><a href="'+SOURCE_URL+'">Původní výpočtové tabulky EPB Center</a></p>'
        '<p><small>Vstup SHA256: '+e(scenario['input_sha256'])+'<br>Implementace: '+e(scenario['implementation_sha256'])+'</small></p></html>')


def worker(job, doc, body):
    from . import penb
    started = time.monotonic()
    try:
        job.update(status='running',progress='EPB · kontrola zdrojů a výpočet 8760 hodin'); store.put_job(job)
        case, source = (body.case,dict(origin='agent_or_user_structured_input')) if body.case else load_case(body.case_id)
        label = case.name if body.case else CASES[body.case_id][1]
        baseline = compute(case)
        changed = shifted(case,body.heating_offset_k) if body.heating_offset_k else case
        scenario = compute(changed) if body.heating_offset_k else baseline
        result = dict(kind='epb_research',project_id=doc.id,revision=doc.revision,
            workbench_implementation_sha256=IMPLEMENTATION_SHA256,runtime=RUNTIME,
            model_sha256=penb.digest(penb.physical(doc)),input_origin='custom' if body.case else 'published_epb_example',
            input_label=label,source=source,heating_offset_k=body.heating_offset_k,
            baseline=baseline,scenario=scenario,
            reference_comparison=reference_comparison(body.case_id,baseline),
            heating_change_kwh=scenario['annual_heating_need_kwh']-baseline['annual_heating_need_kwh'],
            cooling_change_kwh=scenario['annual_cooling_need_kwh']-baseline['annual_cooling_need_kwh'],
            energyplus_used=False,can_issue=False,full_czech_penb_validated=False,
            warnings=[
                'Publikovaný příklad není model budovy otevřené v projektu.' if not body.case else 'Geometrie vlastního strukturovaného zadání nebyla automaticky ztotožněna s geometrií projektu.',
                'Výstup je potřeba tepla/chladu při uvedených předpokladech; není to spotřeba plynu ani dodaná energie.',
                'Úplná normová kontrola, česká referenční budova a vyhotovený PENB zůstávají samostatnými nedokončenými kroky.'])
        if body.heating_offset_k and isinstance(case,epb_research.Zone) and case.ground:
            result['warnings'].append('Harmonika zeminy varianty byla přepočtena ze změněné návrhové teploty vytápění a zachované teploty chlazení podle konvence příkladu EPB; nejde o měřenou teplotu půdy.')
        destination = store.DATA/'epb-research'/doc.id/job['id']; destination.mkdir(parents=True,exist_ok=False)
        # Preserve dict insertion order: the original solver's input hash is
        # based on model_dump_json, including the order of solar-plane keys.
        (destination/'input.json.gz').write_bytes(gzip.compress(case.model_dump_json().encode(),mtime=0))
        (destination/'scenario-input.json.gz').write_bytes(gzip.compress(changed.model_dump_json().encode(),mtime=0))
        output = io.StringIO(); writer = csv.writer(output)
        coupled=isinstance(case,epb_building.Building)
        writer.writerow((['zone_id'] if coupled else [])+['hour_of_year','baseline_power_W','scenario_power_W','baseline_operative_C','scenario_operative_C',
            'baseline_air_C','scenario_air_C','baseline_radiant_C','scenario_radiant_C'])
        for index,(base,row) in enumerate(zip(baseline['hourly'],scenario['hourly']),1):
            for key in ([z.id for z in case.zones] if coupled else [None]):
                a,b=(base['zones'][key],row['zones'][key]) if coupled else (base,row)
                writer.writerow(([key] if coupled else [])+[index,a['power_w'],b['power_w'],a['operative_temperature_c'],b['operative_temperature_c'],
                    a['air_temperature_c'],b['air_temperature_c'],a['radiant_temperature_c'],b['radiant_temperature_c']])
        (destination/'hourly.csv').write_text(output.getvalue())
        extra_files=[]
        if coupled:
            output=io.StringIO(); writer=csv.writer(output)
            fields=['into_a_w','into_b_w','storage_change_w','distributed_gains_w','balance_error_w']
            writer.writerow(['case','hour_of_year','partition_id','zone_a','zone_b',*fields])
            for name,calculation in [('baseline',baseline),('scenario',scenario)]:
                for index,contacts in enumerate(calculation['partition_hourly'],1):
                    for c in contacts: writer.writerow([name,index,c['id'],c['zone_a'],c['zone_b'],*[c[k] for k in fields]])
            (destination/'partitions.csv').write_text(output.getvalue()); extra_files.append('partitions.csv')
        # The job stores a compact result; exact hourly values remain in files.
        for output_case in [baseline,scenario]:
            output_case.pop('hourly',None); output_case.pop('partition_hourly',None)
        result['elapsed_seconds'] = time.monotonic()-started
        result['files'] = {name:f'/api/projects/{doc.id}/penb/epb/files/{job["id"]}/{name}' for name in ['report.html','result.json','replay.zip']}
        (destination/'result.json').write_bytes(canonical(result))
        (destination/'report.html').write_text(report_html(result))
        originals = ['input.json.gz','scenario-input.json.gz','hourly.csv','result.json','report.html',*extra_files]
        manifest = dict(version='epb-research-replay-2',files={name:sha(destination/name) for name in originals},
            source=source,execution='Native local equations; originals and VBA are not redistributed.',can_issue=False)
        (destination/'manifest.json').write_bytes(canonical(manifest))
        with zipfile.ZipFile(destination/'replay.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for name in [*originals,'manifest.json']: archive.write(destination/name,name)
        job.update(status='complete',progress='EPB · výzkumný výpočet a export dokončen',result=result,finished=store.now()); store.put_job(job)
    except Exception as exc:
        job.update(status='failed',progress='EPB · výpočet nebyl dokončen',error=str(exc),finished=store.now()); store.put_job(job)


def state(doc):
    from . import penb
    signature = penb.digest(penb.physical(doc))
    runs = []
    for job in store.jobs(doc.id):
        if job['kind'] != 'epb-research': continue
        row = {k:job.get(k) for k in ['id','status','progress','error','created','revision','result']}
        row['current_model'] = bool(job.get('result') and job['result'].get('model_sha256') == signature)
        row['current_implementation'] = bool(job.get('result') and job['result'].get('workbench_implementation_sha256') == IMPLEMENTATION_SHA256)
        runs.append(row)
    return dict(**catalogue(),runs=runs[:20],project_id=doc.id,revision=doc.revision)
