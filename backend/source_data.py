"""Page coverage and field-level source -> backend reconciliation.

No OCR/vision claims: the agent extracts, this module preserves its evidence,
checks actual consumption and fails closed on unreviewed pages/lost values.
"""
import copy,hashlib,json,math,re
from functools import lru_cache
from pathlib import Path
from typing import Any,Literal
from pydantic import Field,model_validator
from .models import Model,Settings

VERSION=1
LABELS={'documented_used':'Doloženo a použito','documented_unapplied':'Doloženo, nepřevzato',
        'documented_registered':'Doloženo a převzato do zadání · bez tvrzení o výpočtu',
        'estimated':'Odhad','missing':'Nedoloženo','conflict':'Rozpor','excluded':'Nepoužito · zdůvodněno',
        'stale':'Zdroj se změnil · ověřit znovu',
        'conflict_operationally_resolved':'Rozpor zachován · výslovné pracovní řešení'}
UNITS={'wall_u':'W/m2K','roof_u':'W/m2K','floor_u':'W/m2K','window_u':'W/m2K','door_u':'W/m2K',
       'wall_thickness_m':'m','roof_thickness_m':'m','floor_thickness_m':'m','wall_density':'kg/m3',
       'wall_specific_heat':'J/kgK','setpoint':'degC','air_changes':'1/h','gains_w_m2':'W/m2','shgc':'1',
       'wall_insulation_mm':'mm','roof_insulation_mm':'mm','floor_insulation_mm':'mm','insulation_lambda':'W/mK'}
UNITS.update(north='deg',ground_temperature='degC',soil_conductivity='W/mK',soil_density='kg/m3',
             soil_specific_heat='J/kgK',latitude='deg',longitude='deg',context_terrain_tolerance_m='m')

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

class Source(Model):
    asset_id:str
    page:int=Field(ge=1)
    locator:str=Field(min_length=3,max_length=1000)
    method:Literal['text','visual']
    # Full-page normalized coordinates, when the value is in an image/table.
    bbox:tuple[float,float,float,float]|None=None

    @model_validator(mode='after')
    def rectangle(self):
        if self.bbox is not None:
            a,b,c,d=self.bbox
            if not (0<=a<c<=1 and 0<=b<d<=1):raise ValueError('bbox musí být [x0,y0,x1,y1] v rozsahu 0–1.')
        return self

class ConstructionResolution(Model):
    method:Literal['retained-nominal-vs-layer-total','explicit-zone-temperature-scenario','explicit-construction-u-scenario']
    construction_id:str|None=None
    zone_ids:list[str]=Field(default_factory=list)
    selected_temperature_c:float|None=None
    selected_u_w_m2k:float|None=Field(default=None,gt=0,le=20)

class RequirementLink(Model):
    requirement_id:str
    role:Literal['value','context','not_applicable']='context'

    @model_validator(mode='after')
    def known_requirement(self):
        from .penb_input_coverage import INDEX
        if self.requirement_id not in INDEX:raise ValueError('Neznámý požadavek zadání PENB: '+self.requirement_id)
        return self

class FollowupStep(Model):
    title:str=Field(min_length=3,max_length=200)
    part:str=Field(min_length=3,max_length=500)
    instruction:str=Field(min_length=15,max_length=1500)

class Fact(Model):
    id:str=Field(pattern=r'^[a-zA-Z0-9_-]+$',min_length=1,max_length=100)
    actual_state:bool=Field(default=False,exclude_if=lambda value:not value)
    label:str=Field(default='',max_length=300,description='Srozumitelný český název údaje pro lidskou kontrolu. U nových extrakcí vyplňte; property zůstává strojový identifikátor.')
    category:Literal['building','geometry','constructions','openings','systems','operation','other']='other'
    display_value:str=Field(default='',max_length=1000,description='Stručné lidské znění extrahované hodnoty, zejména objektů a tabulek. Nenahrazuje value ani jeho použití ve výpočtu.')
    next_action:str=Field(default='',max_length=1500,description='Konkrétní další krok pro chybějící, nejasný nebo historický údaj: kdo má co doložit, změřit či posoudit.')
    requirement_links:list[RequirementLink]=Field(default_factory=list,max_length=80,description='Vazby na input_coverage.rows z get_source_data: value je skutečný požadovaný údaj, context je pouze související informace (např. dvojsklo nedokládá Uw). Každá potřebná část budovy má vlastní údaj se subject a konkrétním next_action. not_applicable vyžaduje doloženou aktuální nepřítomnost a hodnotu false.')
    followup_steps:list[FollowupStep]=Field(default_factory=list,max_length=12,description='Konkrétní pokyny pro doplnění tohoto údaje v dané budově: title, part, instruction. Oddělte např. výšku podlaží od výšky okna; už doložené rozměry znovu nežádejte. Pokyny nemění hodnotu ani stav údaje.')
    subject:str=Field(min_length=3,max_length=300)
    property:str=Field(min_length=1,max_length=100)
    status:Literal['documented','estimated','missing','conflict']
    value:Any=None
    unit:str=Field(min_length=1,max_length=100)
    state:Literal['existing','proposed','unknown']='existing'
    source_refs:list[Source]=Field(default_factory=list,max_length=30)
    element_ids:list[str]=Field(default_factory=list,max_length=500)
    # Read-only JSON pointers to REAL backend inputs, never to this ledger.
    targets:list[str]=Field(default_factory=list,max_length=500)
    scope:Literal['whole_building','elements','unassigned']='unassigned'
    disposition:Literal['use','defer','exclude']='use'
    note:str=Field(min_length=10,max_length=3000)
    operational_resolution:ConstructionResolution|None=None

    @model_validator(mode='after')
    def coherent(self):
        if len({r.requirement_id for r in self.requirement_links})!=len(self.requirement_links):raise ValueError('Duplicitní vazba údaje na požadavek PENB.')
        if any(r.role=='not_applicable' for r in self.requirement_links):
            from .penb_input_coverage import INDEX
            if self.status!='documented' or self.value is not False or self.state=='unknown' or not self.source_refs:raise ValueError('Netýká se vyžaduje doloženou nepřítomnost, value=false a zdroj hodnoceného stavu.')
            if any(not INDEX[r.requirement_id]['condition'] for r in self.requirement_links if r.role=='not_applicable'):raise ValueError('Povinnou oblast nelze označit jako netýká se.')
        if self.operational_resolution and (self.status!='conflict' or self.disposition!='use' or self.targets):raise ValueError('Pracovní řešení ponechává rozpor aktivní a nesmí předstírat přiřazení jeho dvou hodnot jednomu cíli.')
        if self.status=='documented' and (not self.source_refs or self.value is None):raise ValueError('Doložený údaj vyžaduje hodnotu a konkrétní zdroj.')
        if self.status=='missing' and self.value is not None:raise ValueError('Nedoložený údaj musí mít value=null.')
        if self.status=='estimated' and self.value is None:raise ValueError('Odhad vyžaduje výslovnou hodnotu.')
        if self.state=='unknown' and self.targets:raise ValueError('Neznámý stav nelze přiřadit vstupům modelu.')
        if self.disposition=='exclude' and self.targets:raise ValueError('Vyloučený údaj nesmí mít aktivní cíle.')
        json.dumps(self.value,allow_nan=False)
        return self

class PageReview(Model):
    asset_id:str
    page:int=Field(ge=1)
    status:Literal['extracted','no_model_data','deferred','excluded']
    method:Literal['text','visual']
    note:str=Field(min_length=15,max_length=3000)
    fact_ids:list[str]=Field(default_factory=list,max_length=500)
    text_ranges:list[tuple[int,int]]=Field(default_factory=list,max_length=2000,
        description='U textu nad 12000 znaků uveďte skutečně přečtené intervaly [start,end) z read_evidence_text. Musí pokrývat celý originální text, nikoli jen zkrácený náhled.')

class ModelContext(Model):
    state:Literal['existing','proposed']
    note:str=Field(min_length=30,max_length=3000)
    source_refs:list[Source]=Field(min_length=1,max_length=30)

class StoredModelContext(ModelContext):
    source_hashes:dict[str,str]

    @model_validator(mode='after')
    def complete_hashes(self):
        if set(self.source_hashes)!={r.asset_id for r in self.source_refs}:raise ValueError('Otisky musí pokrýt zdroje modelovaného stavu.')
        return self

class Record(Model):
    revision:int
    facts:list[Fact]=Field(default_factory=list,max_length=2000)
    pages:list[PageReview]=Field(default_factory=list,max_length=1000)
    model_context:ModelContext|None=None

class Selection(Model):
    revision:int
    fact_ids:list[str]=Field(min_length=1,max_length=500)

class Apply(Selection):
    preview_sha256:str

class StoredFact(Fact):
    source_hashes:dict[str,str]

    @model_validator(mode='after')
    def complete_hashes(self):
        if set(self.source_hashes)!={r.asset_id for r in self.source_refs}:raise ValueError('Otisky musí přesně pokrýt všechny citované zdroje údaje.')
        return self

class StoredPage(PageReview):
    sha256:str

class Ledger(Model):
    version:Literal[1]=1
    facts:list[StoredFact]=Field(default_factory=list,max_length=2000)
    pages:list[StoredPage]=Field(default_factory=list,max_length=60000)
    model_context:StoredModelContext|None=None

    @model_validator(mode='after')
    def unique(self):
        if len({f.id for f in self.facts})!=len(self.facts):raise ValueError('Duplicitní ID údajů.')
        if len({(p.asset_id,p.page) for p in self.pages})!=len(self.pages):raise ValueError('Duplicitní stránky.')
        state=self.model_context.state if self.model_context else 'existing'
        for f in self.facts:
            if f.targets and f.state!=state:raise ValueError('Návrhový/stávající údaj neodpovídá explicitnímu modelovanému stavu: '+f.id)
        return self

def model_state(doc):return ((doc.source_data or {}).get('model_context') or {}).get('state','existing')

def assets(doc):return {e['id']:e for e in doc.evidence if not e.get('generated')}

@lru_cache(maxsize=256)
def pdf_inventory(path,size,mtime,expected_sha):
    import fitz
    path=Path(path)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=expected_sha:raise ValueError('Obsah souboru neodpovídá uloženému SHA256.')
    metadata=[]
    with fitz.open(path) as pdf:
        for p in pdf:
            text=p.get_text();images=len(p.get_images())
            metadata.append(dict(text=text[:1600],text_characters=len(text),images=images,
                # Only detect whether graphics exist. Expanding every vertex
                # with get_drawings() can take minutes on detailed CAD sheets.
                visual_required=bool(images or len(text.strip())<80 or any(
                    kind in ('fill-path','stroke-path','fill-shade') for kind,*_ in p.get_bboxlog()))))
    return metadata

def inventory(doc,include_native=False,include_actual=False):
    """Every uploaded document/image is accounted for, not just recipe sheets."""
    from . import store
    result=[]
    for aid,e in assets(doc).items():
        if e.get('actual_state_photo') and not include_actual:continue
        # A native-program receipt is a downstream calculation artifact. It
        # must not become a new unreviewed INPUT page merely by being uploaded
        # after all building inputs were reviewed. Ordinary PDFs (including
        # old certificates supplied as building evidence) still require review.
        if e.get('kind')=='penb_artifact' and e.get('penb_role') in ('protocol','native_input','result'):continue
        suffix=e['filename'].rsplit('.',1)[-1].lower()
        if suffix not in ('pdf','txt','md','docx','jpg','jpeg','png','webp','heic','heif','ifc','glb','obj','ply','json'):continue
        # Native imports retain their existing operational admission. The new
        # exhaustive PENB intake explicitly requests their source review too.
        if suffix in ('ifc','glb','obj','ply','json') and not include_native:continue
        count=max(1,int(e.get('pages') or 1));metadata=[]
        path=store.DATA/'evidence'/doc.id/aid/e['filename']
        failure=None
        try:
            if suffix=='pdf':
                stat=path.stat();metadata=pdf_inventory(str(path),stat.st_size,stat.st_mtime_ns,e['sha256']);count=len(metadata)
            elif suffix in ('txt','md'):
                text=path.read_text();metadata=[dict(text=text[:1600],text_characters=len(text),images=0,visual_required=False)]
                if hashlib.sha256(path.read_bytes()).hexdigest()!=e['sha256']:raise ValueError('Obsah souboru neodpovídá uloženému SHA256.')
            elif suffix=='docx':
                from .evidence import full_text
                import zipfile
                text=full_text(path)
                with zipfile.ZipFile(path) as z:images=sum(n.startswith('word/media/') for n in z.namelist())
                metadata=[dict(text=text[:1600],text_characters=len(text),images=images,visual_required=bool(images))]
                stat=path.stat()
                if file_hash(str(path),stat.st_size,stat.st_mtime_ns)!=e['sha256']:raise ValueError('Obsah souboru neodpovídá uloženému SHA256.')
            else:
                stat=path.stat()
                if file_hash(str(path),stat.st_size,stat.st_mtime_ns)!=e['sha256']:raise ValueError('Obsah souboru neodpovídá uloženému SHA256.')
                if suffix in ('ifc','glb','obj','ply','json'):
                    metadata=[dict(text='',text_characters=0,images=0,visual_required=False)]
        except (OSError,ValueError,RuntimeError) as exc:failure=str(exc)[:300]
        for n in range(1,count+1):
            detail=metadata[n-1] if n<=len(metadata) else dict(text='',images=None,visual_required=True)
            result.append(dict(asset_id=aid,page=n,filename=e['filename'],sha256=e['sha256'],**detail,read_error=failure))
    return result

@lru_cache(maxsize=64)
def file_hash(path,size,mtime):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def pointer(doc,path,raw=None):
    # Never accept a self-referential 'applied' claim inside source_data.
    if not any(path.startswith(p) for p in ('/settings/','/rooms/','/thermal_zones/','/reconstruction/document_recipe/parameters/','/penb/','/construction_inputs/types/','/zoning/thermal_conditions/')):
        raise ValueError('Cíl musí být skutečný vstup backendu, nikoli evidence údajů: '+path)
    value=doc.model_dump(mode='json') if raw is None else raw
    for part in path.split('/')[1:]:
        part=part.replace('~1','/').replace('~0','~')
        value=value[int(part)] if isinstance(value,list) else value[part]
    return value

def equal(a,b):
    if isinstance(a,(float,int)) and not isinstance(a,bool) and isinstance(b,(float,int)) and not isinstance(b,bool):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9)
    return type(a)==type(b) and a==b

def check_target(f,path):
    if path.startswith('/zoning/thermal_conditions/'):
        fields=path.split('/')
        valid=(len(fields)==5 and fields[-1]=='heating_setpoint_c' and f.unit=='degC') or (len(fields)==7 and fields[4]=='air_volume_components' and fields[5].isdigit() and f.unit=={'floor_area_m2':'m2','clear_height_m':'m'}.get(fields[-1]))
        valid=valid or (len(fields)==5 and fields[-1]=='infiltration_ach' and f.unit=='1/h') or (len(fields)==7 and fields[4]=='annual_ventilation' and fields[5].isdigit() and f.unit=={'design_flow_m3h':'m3/h','recovery_percent':'%','operating_flow_factor':'1','annual_operating_fraction':'1','allocation_fraction':'1'}.get(fields[-1]))
        if not valid:raise ValueError('Cíl scénáře musí být teplota vdegC nebo plocha/výška konkrétní zdrojové vzduchové části vm2/m.')
    if path.startswith('/construction_inputs/types/'):
        parts=path.split('/')
        units={'u_w_m2k':'W/m2K','layers':'layers','nominal_thickness_m':'m','u_conversion':'enum'}
        if len(parts)!=5 or parts[4] not in units:raise ValueError('Cíl konstrukce musí být konkrétní U, vrstvy nebo nominální tloušťka; poznámka není použitý parametr.')
        if f.unit!=units[parts[4]]:raise ValueError('Jednotka údaje neodpovídá vlastnosti konstrukce: '+path)
    if path.startswith('/settings/'):
        if f.scope!='whole_building':raise ValueError('Společný parametr vyžaduje výslovné scope=whole_building; lokální skladbu nelze rozšířit na celý dům.')
        key=path[len('/settings/'):]
        if key not in UNITS:raise ValueError('Tento parametr nemá implementované přiřazení jednotek: '+key)
        if f.unit!=UNITS[key]:raise ValueError('Jednotka údaje neodpovídá cíli '+path+'; požadováno '+UNITS[key])
        if isinstance(f.value,bool) or not isinstance(f.value,(int,float)):raise ValueError('Číselný vstup vyžaduje číslo, nikoli text/bool.')

def record(doc,request,*,include_actual=False):
    # Upsert only: omission in a later call MUST NOT erase a known value/page.
    draft=doc.model_copy(deep=True);saved=copy.deepcopy(doc.source_data or dict(version=VERSION,facts=[],pages=[]))
    aa=assets(doc);pp={(p['asset_id'],p['page']):p for p in inventory(doc,include_native=True,include_actual=include_actual)}
    if request.model_context:
        hashes={}
        for ref in request.model_context.source_refs:
            if (ref.asset_id,ref.page) not in pp:raise ValueError('Zdroj modelovaného stavu neexistuje.')
            if pp[ref.asset_id,ref.page]['visual_required'] and ref.method!='visual':raise ValueError('Modelovaný stav vyžaduje vizuální kontrolu podkladu.')
            hashes[ref.asset_id]=aa[ref.asset_id]['sha256']
        saved['model_context']={**request.model_context.model_dump(mode='json'),'source_hashes':hashes}
    facts={f['id']:f for f in saved['facts']};pages={(p['asset_id'],p['page']):p for p in saved['pages']}
    value_tree=doc.model_dump(mode='json')
    if len({f.id for f in request.facts})!=len(request.facts):raise ValueError('Duplicitní ID údajů.')
    if len({(p.asset_id,p.page) for p in request.pages})!=len(request.pages):raise ValueError('Duplicitní posouzení stránky.')
    for f in request.facts:
        if not include_actual and (f.actual_state or facts.get(f.id,{}).get('actual_state')):
            raise ValueError('Fotografické údaje ukládejte v kroku Reálný stav.')
        if f.id in facts and facts[f.id]['status']=='documented' and f.status=='missing':
            raise ValueError('Dříve doloženou hodnotu nelze vymazat jako nedoloženou; evidujte konkrétní rozpor nebo nové zdůvodněné přiřazení.')
        known={p['id'] for p in (doc.building or {}).get('parts',[])}|{r.id for r in doc.rooms+(doc.thermal_zones or [])}
        if set(f.element_ids)-known:raise ValueError('Údaj odkazuje na neexistující prvek modelu.')
        hashes={}
        for ref in f.source_refs:
            if (ref.asset_id,ref.page) not in pp:raise ValueError('Zdroj/stránka neexistuje v projektu.')
            if f.actual_state and pp[ref.asset_id,ref.page]['read_error']:raise ValueError('Soubor fotografického zdroje nelze ověřit.')
            if pp[ref.asset_id,ref.page]['visual_required'] and ref.method!='visual':raise ValueError('Obrázkový/výkresový podklad vyžaduje vizuální kontrolu.')
            hashes[ref.asset_id]=aa[ref.asset_id]['sha256']
        for target in f.targets:
            check_target(f,target)
            try:pointer(doc,target,value_tree)
            except (KeyError,IndexError,TypeError,ValueError) as exc:raise ValueError('Neexistující nebo nepodporovaný cíl '+target) from exc
        facts[f.id]={**f.model_dump(mode='json'),'source_hashes':hashes}
    for p in request.pages:
        key=(p.asset_id,p.page)
        if key not in pp:raise ValueError('Posuzovaná stránka neexistuje.')
        if pp[key]['visual_required'] and p.method!='visual':raise ValueError('Stránka obsahuje grafiku/obrázky: samotný text neprokazuje přezkum.')
        total=pp[key].get('text_characters',0)
        if total>12000 and p.status not in ('deferred','excluded'):
            end=0
            for start,stop in sorted(p.text_ranges):
                if start<0 or stop<=start or stop>total or start>end:raise ValueError('Přečtené úseky nepokrývají celý text dokumentu.')
                end=max(end,stop)
            if end!=total:raise ValueError('Dlouhý text vyžaduje úplné čtení přes read_evidence_text; zkrácený náhled nestačí.')
        if p.status=='extracted' and not p.fact_ids:raise ValueError('Extrahovaná stránka musí odkazovat na konkrétní údaje.')
        for id in p.fact_ids:
            if id not in facts or not any(r['asset_id']==p.asset_id and r['page']==p.page for r in facts[id]['source_refs']):raise ValueError('Údaj neodkazuje na stejnou stránku: '+id)
        pages[key]={**p.model_dump(mode='json'),'sha256':aa[p.asset_id]['sha256']}
    # Reject contradictory active claims to the same backend input, including
    # old retained facts. A source conflict must be resolved, not last-write-win.
    targets={}
    for raw in facts.values():
        f=Fact.model_validate({k:v for k,v in raw.items() if k!='source_hashes'})
        if f.status in ('documented','estimated') and f.disposition=='use':
            for t in f.targets:
                if t in targets and not equal(targets[t],f.value):raise ValueError('Rozporné doložené hodnoty míří na stejný vstup: '+t)
                targets[t]=f.value
    ledger={**saved,'facts':list(facts.values()),'pages':list(pages.values())}
    Ledger.model_validate(ledger)
    draft.source_data=ledger;return draft

def assess(doc,include_inventory=False):
    pp=inventory(doc);saved=doc.source_data or {};aa=assets(doc)
    applicable=bool(pp or saved)
    reviews={(p['asset_id'],p['page']):p for p in saved.get('pages',[])}
    issues=[];pages=[];facts=[];context=saved.get('model_context');mode=model_state(doc)
    if context and any(aid not in aa or aa[aid]['sha256']!=sha for aid,sha in context['source_hashes'].items()):
        issues.append(dict(code='source_model_context_stale',element_id=None,message='Zdroj modelovaného stavu se změnil; explicitní návrh/stávající stav vyžaduje nový přezkum.'))
    # A single immutable snapshot per request; avoid serializing the entire
    # building for every field in a large source ledger.
    value_tree=doc.model_dump(mode='json')
    from . import construction_inputs
    construction_state=construction_inputs.assess(doc)
    issues.extend(construction_state['issues'])
    for p in pp:
        review=reviews.get((p['asset_id'],p['page']))
        current=bool(review and review['sha256']==p['sha256'])
        state=review['status'] if current else 'unreviewed'
        pages.append({**p,'review':review if current else None,'status':state})
        if state in ('unreviewed','deferred') or p['read_error']:
            issues.append(dict(code='source_page_unreviewed',element_id=None,message=f'{p["filename"]}, strana {p["page"]}: '+('chyba čtení zdroje' if p['read_error'] else 'neuzavřená extrakce údajů.')))
    for raw in saved.get('facts',[]):
        f=Fact.model_validate({k:v for k,v in raw.items() if k!='source_hashes'});values=[]
        stale=any(aid not in aa or aa[aid]['sha256']!=sha for aid,sha in raw['source_hashes'].items())
        for t in f.targets:
            try:
                check_target(f,t);v=pointer(doc,t,value_tree);effective=v
                if t in ('/settings/wall_u','/settings/roof_u','/settings/floor_u'):
                    kind=t.split('/')[-1][:-2];mm=getattr(doc.settings,kind+'_insulation_mm')
                    effective=1/(1/v+mm/1000/doc.settings.insulation_lambda)
                consumed=True
                if t.startswith('/construction_inputs/types/'):
                    consumed=t.split('/')[3] in construction_state['consumption']['used_types']
                values.append(dict(path=t,current_value=v,effective_value=effective,matches=consumed and equal(effective,f.value),consumed_by_model=consumed))
            except (KeyError,IndexError,ValueError,TypeError):values.append(dict(path=t,current_value=None,matches=False))
        resolution_ok=False
        if f.state==mode and f.operational_resolution and f.operational_resolution.method=='retained-nominal-vs-layer-total':
            c=(doc.construction_inputs or {}).get('types',{}).get(f.operational_resolution.construction_id)
            if c and c.get('thickness_resolution') and isinstance(f.value,dict):
                eq=construction_inputs.equivalent(c)
                resolution_ok=bool(eq['nominal_thickness_conflict'] and equal(f.value.get('nominal'),c['nominal_thickness_m']) and equal(f.value.get('layers_sum'),eq['thickness_m']) and not construction_state['issues'])
        elif f.state==mode and f.operational_resolution and f.operational_resolution.method=='explicit-zone-temperature-scenario':
            r=f.operational_resolution;conditions=(doc.zoning or {}).get('thermal_conditions',{});ids={x.id for x in doc.thermal_zones or doc.rooms}
            resolution_ok=bool(r.zone_ids and isinstance(f.value,dict) and r.selected_temperature_c in f.value.values() and all(k in ids and k in conditions and equal(conditions[k]['heating_setpoint_c'],r.selected_temperature_c) and conditions[k]['basis']=='estimated' for k in r.zone_ids))
        elif f.state==mode and f.operational_resolution and f.operational_resolution.method=='explicit-construction-u-scenario':
            r=f.operational_resolution;c=(doc.construction_inputs or {}).get('types',{}).get(r.construction_id)
            resolution_ok=bool(c and c.get('u_basis')=='estimated' and c['state']==mode and isinstance(f.value,dict)
                and r.selected_u_w_m2k is not None and any(equal(r.selected_u_w_m2k,v) for v in f.value.values())
                and equal(c['u_w_m2k'],r.selected_u_w_m2k) and r.construction_id in construction_state['consumption']['used_types'] and not construction_state['issues'])
        state=('stale' if stale else 'conflict_operationally_resolved' if resolution_ok else 'excluded' if f.disposition=='exclude' else
               'documented_registered' if f.actual_state and f.status=='documented' and not f.targets else
               'documented_registered' if f.status=='documented' and f.state==mode and f.disposition=='use' and values and all(v['matches'] for v in values) and all(t.startswith('/penb/inputs/') for t in f.targets) else
               'documented_used' if f.status=='documented' and f.state==mode and f.disposition=='use' and values and all(v['matches'] for v in values) else
               'documented_unapplied' if f.status=='documented' else f.status)
        if state in ('stale','documented_unapplied','conflict'):
            issues.append(dict(code='source_data_'+state,element_id=f.element_ids[0] if f.element_ids else None,
                fact_id=f.id,message=f'{f.subject} · {f.property}: {LABELS[state]}. '+f.note))
        facts.append({**raw,'transfer_status':state,'transfer_label':LABELS[state],'actual_targets':values})
    return dict(version=VERSION,project_id=doc.id,revision=doc.revision,applicable=applicable,model_state=mode,model_context=context,
        ready=not applicable or not issues,issues=issues if applicable else [],facts=facts,
        counts={k:sum(f['transfer_status']==k for f in facts) for k in LABELS},
        page_counts=dict(total=len(pp),reviewed=sum(p['status'] not in ('unreviewed','deferred') for p in pages),unreviewed=sum(p['status'] in ('unreviewed','deferred') for p in pages)),
        pages=pages if include_inventory else [{k:v for k,v in p.items() if k not in ('text','text_characters','images')} for p in pages],
        construction_conversions=construction_state.get('operational_conversions',{}),
        semantic_extraction_certified=False,
        meaning='Kontrola pokrytí a skutečných hodnot backendu. Neprokazuje, že člověk/AI správně přečetl každý údaj; neznámé vrstvy se neodvozují z U.')

def require_ready(doc):
    report=assess(doc)
    if not report['ready']:
        raise ValueError('Přenos podkladů není dokončen: '+ '; '.join(i['message'] for i in report['issues'][:5]))
    return report

def preview(doc,selection):
    report=assess(doc)
    if any(i['code']=='source_model_context_stale' for i in report['issues']):raise ValueError('Zdroj modelovaného stavu se změnil; zopakujte přezkum.')
    facts={f['id']:f for f in report['facts']};changes={};ids=selection.fact_ids
    if len(set(ids))!=len(ids):raise ValueError('Duplicitní výběr údajů.')
    for id in ids:
        if id not in facts:raise ValueError('Neznámý údaj: '+id)
        raw=facts[id];f=Fact.model_validate({k:raw[k] for k in Fact.model_fields if k in raw})
        if f.status not in ('documented','estimated') or f.state!=model_state(doc) or f.disposition!='use' or not f.targets or raw['transfer_status']=='stale':raise ValueError('Údaj není použitelný pro modelovaný stav: '+id)
        for t in f.targets:
            check_target(f,t)
            if not t.startswith('/settings/'):raise ValueError('Tento cíl se zapisuje příslušnou doménovou MCP funkcí, poté se automaticky ověří: '+t)
            key=t[len('/settings/'):]
            if key in changes and not equal(changes[key],f.value):raise ValueError('Rozpor v cílových parametrech.')
            changes[key]=f.value
    settings=Settings.model_validate({**doc.settings.model_dump(),**changes,'parameter_basis':'mixed'})
    # U for a whole assembly already includes its existing insulation. Never
    # silently add the old generic insulation a second time.
    for key in changes:
        if key in ('wall_u','roof_u','floor_u') and getattr(settings,key[:-2]+'_insulation_mm'):
            raise ValueError('Doložené U celé skladby vyžaduje explicitně vyřešit současnou izolaci; nesmí se započítat dvakrát.')
    result=dict(project_id=doc.id,revision=doc.revision,fact_ids=ids,
        changes=[dict(path='/settings/'+k,before=getattr(doc.settings,k),after=v) for k,v in changes.items()],
        settings=settings.model_dump(mode='json'),document_sha256=digest(doc.model_dump(mode='json')))
    result['preview_sha256']=digest(result);return result

def apply(doc,request):
    p=preview(doc,request)
    if p['preview_sha256']!=request.preview_sha256:raise ValueError('Náhled přenosu se změnil; načtěte aktuální revizi.')
    draft=doc.model_copy(deep=True);draft.settings=Settings.model_validate(p['settings']);return draft
