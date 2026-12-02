"""Native, isolated component test; never bypasses full-building readiness.

Use the exact production opaque material emitter and actual assigned Door IDs
and dimensions in separate diagnostic cells. Read nominal U from native SQL.
An accepted component test is not an annual project simulation or source-rating
certification; hourly films remain dynamic.
"""
import hashlib,json,sqlite3,subprocess
from pathlib import Path
from .models import Model,Document,Room,Opening
from . import construction_inputs as ci,energy,store

class Request(Model):
    revision:int
    construction_id:str


def targets(doc,key):
    raw=doc.construction_inputs or {};c=raw.get('types',{}).get(key)
    if not c or c.get('u_conversion')!=ci.DOOR_REFERENCE['id']:raise ValueError('Vyberte přiřazený typ s výslovným nominálním převodem vnějších Door.')
    if raw['geometry_signature']!=ci.geometry_signature(doc):raise ValueError('Přiřazení konstrukce je zastaralé.')
    aa={e['id']:e['sha256'] for e in doc.evidence}
    if any(aa.get(k)!=v for k,v in raw['source_hashes'].items()):raise ValueError('Změnily se zdroje konstrukcí.')
    if not ci.conversion(c)['supported']:raise ValueError('Převod nemá podporovaný kladný odpor.')
    if ci.door_reference_issues(doc,key):raise ValueError('Reference neodpovídá skutečné vnější dveřní výplni.')
    from .geometry import segments
    used=ci.consumption(doc)['openings'];result=[]
    for f in segments(doc):
        for o in f['openings']:
            if used.get(o.id)==key:result.append(dict(id=o.id,width=o.width,height=o.height,area_m2=o.width*o.height))
    if not result:raise ValueError('Konstrukce nemá skutečné analytické Door příjemce.')
    return c,result


def input_model(doc,key):
    c,openings=targets(doc,key)
    # Diagnostic cells are explicit, not a repair of the live building.
    rooms=[];x=0.
    for i,o in enumerate(openings):
        w=max(5.,o['width']+2);h=max(4.,o['height']+1)
        rooms.append(Room(id='probe-'+str(i),name='Isolated opaque-door conversion cell',polygon=[(x,0),(x+w,0),(x+w,5),(x,5)],height=h,
            openings=[Opening(id=o['id'],kind='door',wall=0,offset=1,width=o['width'],height=o['height'],sill=0)]));x+=w+5
    sample=Document(id='construction-conversion-probe',name='Explicit isolated native U conversion check',rooms=rooms)
    weather=energy.weather_catalog()[0] if energy.weather_catalog() else None
    if not weather:raise ValueError('Pro nativní jednodenní kontrolu chybí lokální EPW.')
    model,_=energy.epjson(sample,resolved_weather=weather,apply_ground=False)
    model['RunPeriod']['annual'].update(begin_month=1,begin_day_of_month=15,end_month=1,end_day_of_month=15)
    model['Output:Table:SummaryReports']={'envelope':{'reports':[{'report_name':'EnvelopeSummary'}]}}
    model['Output:SQLite']={'sql':{'option_type':'SimpleAndTabular'}}
    group,material=ci.opaque_material(c,doc.settings);name='source-'+key
    model.setdefault(group,{})[name]=material;model['Construction'][name]={'outside_layer':name}
    for o in openings:
        p=model['FenestrationSurface:Detailed'][o['id']]
        if p['surface_type']!='Door':raise ValueError('Kontrolní výplň není neprůsvitná Door.')
        p['construction_name']=name
    return model,weather,openings


def worker(job,doc,key):
    try:
        job.update(status='running',progress='Nativní jednodenní kontrola nominálního U neprůsvitných vrat');store.put_job(job)
        model,weather,openings=input_model(doc,key);root=store.DATA/'construction-checks'/job['id'];root.mkdir(parents=True)
        file=root/'input.epJSON';file.write_text(json.dumps(model,ensure_ascii=False,indent=2))
        exe=energy.binary()
        if not exe.is_file():raise ValueError('EnergyPlus není dostupný.')
        version=subprocess.run([str(exe),'--version'],capture_output=True,text=True,timeout=10).stdout.strip()
        if '26.1' not in version:raise ValueError('Nominální konvence je ověřená pro EnergyPlus26.1; ověřte jiné vydání před použitím.')
        with energy.SOLVER_LOCK:
            native=subprocess.run([str(exe),'-w',weather['path'],'-d',str(root),str(file)],capture_output=True,text=True,timeout=60)
        (root/'process.log').write_text(native.stdout+native.stderr)
        diagnostic=(root/'eplusout.err').read_text() if (root/'eplusout.err').exists() else ''
        if native.returncode or '** Severe  **' in diagnostic or '**  Fatal  **' in diagnostic:raise ValueError('Nativní kontrola konstrukce selhala: '+diagnostic[-5000:])
        with sqlite3.connect('file:'+str(root/'eplusout.sql')+'?mode=ro',uri=True) as sql:
            rows=sql.execute("SELECT RowName,ColumnName,Value FROM TabularDataWithStrings WHERE ReportName='EnvelopeSummary' AND TableName='Exterior Door'").fetchall()
        lookup={}
        for id,col,value in rows:lookup.setdefault(id.lower(),{})[col]=value
        expected=doc.construction_inputs['types'][key]['u_w_m2k'];checks=[]
        for o in openings:
            r=lookup.get(o['id'].lower(),{});reported=float(r['U-Factor with Film']);no_film=float(r['U-Factor no Film']);area=float(r['Gross Area'])
            if abs(reported-expected)>.00051 or abs(area-o['area_m2'])>.011:raise ValueError('Nativní report U/plochy neodpovídá deklarované výplni.')
            checks.append(dict(opening_id=o['id'],surface_type='Door',area_m2=o['area_m2'],native_area_m2=area,declared_u_w_m2k=expected,native_u_with_film_w_m2k=reported,native_u_without_film_w_m2k=no_film,error_w_m2k=abs(reported-expected)))
        result=dict(project_id=doc.id,revision=doc.revision,construction_id=key,passed=True,scope='isolated_native_opaque_door_conversion',full_building_simulation=False,annual=False,
            source_construction=doc.construction_inputs['types'][key],conversion=ci.conversion(doc.construction_inputs['types'][key]),doors=checks,
            native_version=version,native_returncode=native.returncode,diagnostics=diagnostic,epjson_sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
            weather_sha256=hashlib.sha256(Path(weather['path']).read_bytes()).hexdigest(),snapshot_sha256=ci.digest(doc.model_dump(mode='json')),
            assumptions='Diagnostic cells only. Unknown door heat capacity uses an explicitly massless equivalent. Surface absorptances use disclosed operational defaults; source film/rating convention is unverified. Hourly native heat transfer is not a constant U×deltaT.',approved=False)
        (root/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));job.update(status='complete',progress='Nativní Door U s přestupy odpovídá doložené hodnotě',result=result)
    except Exception as exc:job.update(status='failed',error=str(exc),progress='Kontrola nominálního převodu selhala')
    store.put_job(job)
