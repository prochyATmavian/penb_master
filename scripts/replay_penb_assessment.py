"""Recompute the complete saved assessment, all hours and conservation checks."""
import argparse,csv,gzip,hashlib,io,json,math,os,sys,time,zipfile
from pathlib import Path
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('archive',type=Path);arguments=parser.parse_args()
    # Apply ONLY bounded numeric BLAS settings before NumPy is imported.
    with zipfile.ZipFile(arguments.archive) as z:
        info=z.getinfo('manifest.json')
        if info.file_size>1000000:raise ValueError('Příliš velký manifest.')
        settings=json.loads(z.read('manifest.json')).get('runtime',{}).get('blas_threads',{})
    for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:
        value=settings.get(key)
        if value is None:os.environ.pop(key,None)
        elif isinstance(value,str) and value.isdigit() and 1<=int(value)<=256:os.environ[key]=value
        else:raise ValueError('Nepřípustné nastavení numerických vláken.')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import epb_building,penb_assessment as assessment,penb_assessment_calc as calc
from backend.penb_assessment_models import Assessment
from scripts.replay_epb_research import compare_tree,compare_number


def compare_csv_scalar(saved,actual):
    """CSV exports Python booleans as text; never coerce nonempty text to True."""
    if isinstance(actual,bool):
        if saved!=str(actual):raise ValueError('Logická hodnota hodinového exportu se liší.')
    else:
        compare_number(float(saved),actual)


def compare_zone_csv_state(saved,actual):
    for field in ['power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c']:
        compare_number(float(saved[field]),actual[field])
    checked=0
    for field in ['passive_supply_temperature_c','passive_return_hr_temperature_c']:
        if field not in saved:continue  # earlier and non-VZT export schemas
        if field not in actual:
            if saved[field]!='':raise ValueError('Teplotní údaj VZT je vložen do zóny bez této hranice.')
        else:
            compare_number(float(saved[field]),actual[field]);checked+=1
    return checked


def service_zones_in_physical_order(services,physical):
    """Recover the compiler's numeric reduction order after canonical JSON.

    The compiler appends services in the physical zone-list order. Sorted JSON
    keys discard that order; >=3-zone floating reductions can then change the
    exact current service-book SHA even though tolerant totals still compare.
    Restore the frozen authoritative order, retaining every value and all
    strict hash/result checks. Missing or foreign zone identities fail closed.
    """
    ids=[zone.id for zone in physical.zones]
    if len(ids)!=len(set(ids)) or set(ids)!=set(services['zones']):
        raise ValueError('Service zones differ from the frozen physical zone identities.')
    return {**services,'zones':{ident:services['zones'][ident]for ident in ids}}


def replay(path):
    started=time.perf_counter()
    def progress(stage,**values):
        print(json.dumps(dict(stage=stage,elapsed_seconds=time.perf_counter()-started,**values),ensure_ascii=False),flush=True)
    with zipfile.ZipFile(path) as z:
        if sum(x.file_size for x in z.infolist())>250*1024*1024:raise ValueError('Příliš velký balíček.')
        names=[i.filename for i in z.infolist()]
        if len(set(names))!=len(names) or any('/' in n or '\\' in n for n in names):raise ValueError('Nepovolené názvy souborů.')
        manifest=json.loads(z.read('manifest.json'))
        if set(names)!=set(manifest['files'])|{'manifest.json'}:raise ValueError('Neúplný manifest.')
        files={name:z.read(name) for name in manifest['files']}
    for name,data in files.items():
        if hashlib.sha256(data).hexdigest()!=manifest['files'][name]:raise ValueError('SHA256 se neshoduje: '+name)
    if manifest['implementation_sha256']!=assessment.IMPLEMENTATION_SHA256 or manifest['runtime']!=assessment.RUNTIME:raise ValueError('Je nutná přesně zaznamenaná verze implementace a runtime.')
    cfg=Assessment.model_validate_json(files['configuration.json'])
    compiled=json.loads(gzip.decompress(files['compiled.json.gz']))
    compiled['actual']=epb_building.Building.model_validate_json(gzip.decompress(files['actual-input.json.gz']))
    compiled['services']=json.loads(gzip.decompress(files['services.json.gz']))
    compiled['services']=service_zones_in_physical_order(compiled['services'],compiled['actual'])
    from backend.models import Document
    source_document=Document.model_validate_json(files['project.json'])
    # The existing manifest + frozen implementation/runtime guard above binds
    # this historical compile witness. No source path is opened during replay;
    # this is not new source authentication or an external certification.
    saved=json.loads(files['result.json'])
    progress('frozen_inputs_hashes_runtime_checked')
    calculated=calc.calculate(compiled,cfg,source_document=source_document,
        progress=lambda case,iteration:progress('annual_thermal_and_systems',case=case,iteration=iteration))
    for k,v in assessment.compact(calculated).items():compare_tree(saved[k],v,k)
    progress('all_recomputed_compact_results_match')
    if 'protocol' in saved:
        from backend import penb_document
        if 'case_readiness' in saved:
            protocol,readiness=assessment.prepare_document_state(saved,cfg,compiled,calculated,source_document)
            compare_tree(saved['case_readiness'],readiness,'case_readiness')
            if saved.get('document_status')!=readiness['status']:raise ValueError('Stav nepodepsaného dokumentu se liší.')
        else:
            protocol=penb_document.prepare(saved,cfg)
        compare_tree(saved['protocol'],protocol,'protocol')
        compare_tree(json.loads(files['protocol-data.json']),protocol,'protocol_file')
    progress('document_readiness_and_protocol_match')
    if 'document_export_verification' in saved:
        from backend import penb_completion
        import tempfile
        with tempfile.TemporaryDirectory(prefix='penb-pdf-replay-') as tmp:
            p=Path(tmp)/'report.pdf';p.write_bytes(files['report.pdf'])
            check=penb_completion.verify_rendered_pdf(p,saved['case_readiness'])
        compare_tree(saved['document_export_verification'],check,'document_export_verification')
    if 'enex-draft.xml' in files:
        from backend import penb_enex
        xml,audit=penb_enex.export(saved)
        if xml!=files['enex-draft.xml']:raise ValueError('Pracovní ENEX XML se při opakování liší.')
        compare_tree(json.loads(files['enex-export-audit.json']),audit,'enex_export_audit')
    ventilation_temperature_values_checked=0
    for key,row in calculated['cases'].items():
        physical=epb_building.Building.model_validate_json(gzip.decompress(files[key+'-physical-input.json.gz']))
        compare_tree(physical.model_dump(mode='json'),row['physical_input'].model_dump(mode='json'),key+'.physical_input')
        hours=list(csv.DictReader(io.StringIO(gzip.decompress(files[key+'-systems.csv.gz']).decode())))
        if len(hours)!=8760:raise ValueError('Neúplný export soustav.')
        for s,a in zip(hours,row['systems']['hourly']):
            if set(s)!=set(a):raise ValueError('Změněná hodinová pole.')
            for field in a:compare_csv_scalar(s[field],a[field])
        hours=list(csv.DictReader(io.StringIO(gzip.decompress(files[key+'-zones.csv.gz']).decode())))
        ids=[z.id for z in compiled['actual'].zones]
        if len(hours)!=8760*len(ids):raise ValueError('Neúplný export zón.')
        for n,s in enumerate(hours):
            hour=n//len(ids);zid=ids[n%len(ids)]
            if int(s['hour_of_year'])!=hour+1 or s['zone_id']!=zid:raise ValueError('Pořadí zón/hodin se liší.')
            ventilation_temperature_values_checked+=compare_zone_csv_state(s,row['thermal']['hourly'][hour]['zones'][zid])
        contacts=list(csv.DictReader(io.StringIO(gzip.decompress(files[key+'-partitions.csv.gz']).decode())))
        expected=[(i+1,c) for i,values in enumerate(row['thermal']['partition_hourly']) for c in values]
        if len(contacts)!=len(expected):raise ValueError('Neúplný export příček.')
        for s,(hour,c) in zip(contacts,expected):
            if int(s['hour_of_year'])!=hour:raise ValueError('Nesouvislé hodiny příček.')
            for field in ['id','zone_a','zone_b']:
                if s[field]!=c[field]:raise ValueError('Identita příčky se liší.')
            for field in ['into_a_w','into_b_w','storage_change_w','distributed_gains_w','balance_error_w']:compare_number(float(s[field]),c[field])
        progress('all_hourly_exports_match',case=key)
    return dict(no_new_source_authentication=True,status='reproduced',cases=len(calculated['cases']),zones=len(ids),hours_per_case=8760,months_per_case=12,
        project_id=saved['project_id'],revision=saved['revision'],can_issue=False,full_czech_penb_validated=False,
        ventilation_temperature_values_checked=ventilation_temperature_values_checked,
        meaning='Reprodukce uloženého běhu a bilancí není nezávislá normová validace.')

if __name__=='__main__':
    print(json.dumps(replay(arguments.archive),ensure_ascii=False,indent=2))
