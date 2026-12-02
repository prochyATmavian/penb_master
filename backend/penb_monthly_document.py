"""Evidence-bound A–K document layer over the frozen monthly calculation.

Content completion, numerical replay and specialist/legal issuance are separate.
This module never changes a thermal operand, classification or reference.
"""
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal
import hashlib
import json
import math

from pydantic import Field
from .models import Model
from .penb_normative import Basis, CZ_NREN
from .penb_alternative_models import SourceRef
from . import penb_monthly_project as monthly, penb_alternative_intake as intake, source_data, store
from .penb_document_contract import SECTION_TITLES, SIGNATURE_FIELDS, CURRENT_TEMPLATE_SOURCE

VERSION='source-bound-complete-monthly-document-v1'
REGISTRY='monthly_document_supplements'
ROOT=Path(__file__).resolve().parents[1]
PROTECTED=('penb_monthly_balance.py','penb_monthly_project.py','penb_monthly_boundaries.py',
    'penb_document.py','penb_assessment_pdf.py','penb_monthly_services.py','penb_monthly_fans.py')
IMPLEMENTATION_FILES=(*PROTECTED,'penb_monthly_document.py','penb_monthly_document_pdf.py','penb_monthly_document_api.py')


def hashes():
    return {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()for name in IMPLEMENTATION_FILES}


class LightingFactors(Model):
    source_type_factor: float=Field(ge=0,le=10)
    occupancy_factor: float=Field(ge=0,le=1)
    constant_illuminance_factor: float=Field(ge=0,le=1)
    daylight_factor: float=Field(ge=0,le=1)
    aggregation_basis: str=Field(min_length=10,max_length=2000)


class VentilationFacts(Model):
    operating_hours: list[Annotated[float,Field(ge=0,le=744)]]=Field(min_length=12,max_length=12)
    nominal_total_sfp_ws_m3: float=Field(ge=0,le=1e6)
    control_factor: float=Field(ge=0,le=1)
    system_description: str=Field(min_length=5,max_length=1000)


class GroundReporting(Model):
    required_u_w_m2k: float=Field(gt=0,le=20)
    classification_u_w_m2k: float=Field(gt=0,le=20)
    requirement_u_w_m2k: float|None=Field(default=None,gt=0,le=20)


class Supplement(Model):
    source_basis: Basis
    zone_names: dict[str,str]=Field(default_factory=dict,max_length=200)
    element_names: dict[str,str]=Field(default_factory=dict,max_length=20000)
    profile_descriptions: dict[str,str]=Field(default_factory=dict,max_length=200)
    construction_descriptions: dict[str,str]=Field(default_factory=dict,max_length=20000)
    device_names: dict[str,str]=Field(default_factory=dict,max_length=500)
    ventilation: dict[str,VentilationFacts]=Field(default_factory=dict,max_length=200)
    lighting_factors: dict[str,LightingFactors]=Field(default_factory=dict,max_length=200)
    ground_reporting: dict[str,GroundReporting]=Field(default_factory=dict,max_length=20000)
    implementation_information_sources: list[str]=Field(default_factory=list,max_length=30)


class Request(Model):
    calculation: monthly.Request
    supplement: Supplement
    supplement_ref: SourceRef


class Registration(Model):
    revision: int=Field(ge=0)
    document_id: str=Field(min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_-]+$')
    supplement: Supplement


class Verification(Model):
    request: Request
    protocol_sha256: str=Field(pattern='^[0-9a-f]{64}$')
    pdf_sha256: str|None=Field(default=None,pattern='^[0-9a-f]{64}$')


def register(doc,request):
    intake._revision(doc,request.revision)
    data=deepcopy(doc.penb or {});registry=data.setdefault(REGISTRY,{})
    value=request.supplement.model_dump(mode='json')
    previous=registry.get(request.document_id)
    if previous is not None and intake.digest(previous)!=intake.digest(value):
        raise ValueError('Zvolte nové ID dokumentového podkladu; původní podklad se nepřepisuje.')
    if previous is None:
        registry[request.document_id]=value
        doc=store.save(doc.model_copy(update={'penb':data}),expected=request.revision,
            actor='penb-monthly-document',description='Registrace doplňujících podkladů protokolu A–K')
    return dict(project_id=doc.id,revision=doc.revision,
        target_path=f'/penb/{REGISTRY}/{request.document_id}',supplement=value,
        supplement_sha256=intake.digest(value),source_fact_created=False)


def _same(a,b,label):
    if (type(a)not in(int,float)or type(b)not in(int,float)or not math.isfinite(a)
            or not math.isfinite(b)or not math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-7)):
        raise ValueError('Nesouhlasí nezávislá dokumentová bilance: '+label)


def modes(row):
    """Expand the closed monthly ledger, retaining each mode's own temperature."""
    if row.get('occupancy_states'):
        return [(x['fraction'],x['unoccupied'],x['balance'])for x in row['occupancy_states']]
    if row.get('occupancy_modes'):
        x=row['occupancy_modes'];f=x['unoccupied_fraction']
        return [(1-f,False,x['occupied']),(f,True,x['unoccupied'])]
    return [(1.,False,row)]


def envelope_flows(building,calculated,schedule):
    """Reporting decomposition of already calculated losses, not a new solver.

    Negative summer flows remain signed. Each subtotal must reproduce the
    frozen ledger before it can appear in the formal document.
    """
    groups={key:0. for key in ('wall','roof','floor','window','door','ground','unheated','bridges')}
    kinds={r['id']:r['kind']for r in schedule['exterior']}
    for zid,zone in building.zones.items():
        excluded={sid for n in building.external_unconditioned.values()if zid in n.interfaces
                  for sid in n.interfaces[zid].surface_ids}
        vacancy={x.month:x for x in zone.unoccupied_months}
        for index,row in enumerate(calculated['zones'][zid]['monthly']):
            climate=zone.climate[index];monthly={k:0. for k in groups}
            for fraction,empty,state in modes(row):
                setpoint=vacancy[climate.month].heating_setpoint_c if empty else zone.heating_setpoint_c
                temperature=state.get('heating_calculation_temperature_c',setpoint)
                dt=temperature-climate.temperature_c
                for plane in zone.surfaces:
                    if plane.id not in excluded:
                        monthly[kinds[plane.id]]+=fraction*plane.area_m2*plane.u_w_m2k*dt*climate.hours/1000
                monthly['bridges']+=fraction*zone.outdoor_bridges_w_k*dt*climate.hours/1000
                monthly['unheated']+=fraction*state.get('unconditioned_transmission_kwh',0.)
                monthly['ground']+=fraction*state['ground_transmission_kwh']
            _same(math.fsum(v for k,v in monthly.items()if k!='ground'),row['outdoor_transmission_kwh'],f'E.{zid}.{index+1}.exterior_groups')
            for key,value in monthly.items():groups[key]+=value
    return groups


def assemble(result,request,binding):
    """Called after fresh source-bound calculation, never on client results."""
    p=deepcopy(result['protocol_data']);s=request.supplement
    missing=[]
    def need(section,path,question):missing.append(dict(section=section,path=path,question=question))
    identity=p['identification'].get('formal_identity')
    if not identity:need('A','calculation.document_identity','Doplňte identifikaci budovy, její popis, objem a vnější plochy zón.')
    elif not identity.get('postal_code'):need('A','calculation.document_identity.postal_code','Jaké je PSČ budovy?')
    zones=result['actual']['zones'];declared=request.calculation.comparison.actual
    if s.zone_names.keys()-zones.keys()or s.profile_descriptions.keys()-zones.keys():
        raise ValueError('Popis odkazuje na neexistující hodnocenou zónu.')
    for zid in zones:
        for field,label in [('zone_names','název zóny'),('profile_descriptions','normový profil typického užívání včetně režimů')]:
            if not getattr(s,field).get(zid,'').strip():need('A',f'supplement.{field}.{zid}',f'Doplňte {label} pro {zid}.')
    # Fresh closed mapper already checks row-level gain and carrier balances.
    review=p['document_readiness']
    for section,data in review['sections'].items():
        for field in data['missing']:
            if field.startswith('formal_')or field=='document_identity'or field=='graphical_postal_address':continue
            need(section,'calculation.'+field,'Doplňte doložené údaje pro část '+section+': '+field+'.')
    cases={'actual':result['actual'],**{k:v['building']for k,v in result['references'].items()}}
    annual_rows=[]
    for role,book in cases.items():
        sums={};npe=0.;total=0.
        if [r['month']for r in book['monthly']]!=list(range(1,13)):raise ValueError('Neúplný měsíční kalendář.')
        for row in book['delivered_energy']['monthly']:
            subtotal=0.
            for service,carriers in row['carrier_kwh_by_service'].items():
                for carrier,value in carriers.items():
                    sums[carrier,service]=sums.get((carrier,service),0.)+value
                    subtotal+=value;npe+=value*CZ_NREN[carrier]
            _same(subtotal,row['delivered_kwh'],role+'.monthly_total');total+=subtotal
        _same(total,book['delivered_energy']['annual_delivered_kwh'],role+'.annual_delivered')
        if role=='actual':
            _same(npe,book['delivered_energy']['annual_nonrenewable_primary_kwh'],role+'.annual_primary')
        else:
            # Reference primary reduction has its separate closed M6 ledger;
            # the reference delivered-energy book intentionally has no NPE key.
            _same(total,math.fsum(sums.values()),role+'.annual_reference_carriers')
            _same(npe,result['references'][role]['primary']['unreduced_nonrenewable_primary_kwh'],role+'.unreduced_primary')
        for (carrier,service),value in sums.items():annual_rows.append(dict(role=role,carrier=carrier,service=service,kwh=value))
    e=deepcopy(p['section_E_working'])
    flow=p['heating_flow_by_case']['actual']['annual_building']
    gains=math.fsum(v for v in e['known_useful_gains_kwh'].values()if v is not None)
    adj=e['signed_adjustments']
    additional_gains=math.fsum(adj[k]for k in ('opaque_solar_kwh','sky_kwh','unclassified_internal_kwh'))
    reconstructed=math.fsum((e['losses_kwh']['total'],-gains,-additional_gains,
        adj['interzone_transmission_kwh'],adj['zero_floor_adjustment_kwh'],-adj['heating_cutoff_adjustment_kwh']))
    _same(reconstructed,e['heating_need_kwh'],'E.heating_need')
    _same(flow['heating_need_kwh'],result['actual']['annual_heating_need_kwh'],'E.actual_need')
    groups=envelope_flows(declared,result['actual'],p['envelope_schedule'])
    _same(math.fsum(groups.values()),e['losses_kwh']['envelope'],'E.envelope_groups')
    e['envelope_groups_kwh']=groups
    if any(v is None for v in e['known_useful_gains_kwh'].values()):
        need('E','calculation.comparison.actual.zones.operation.internal_gain_sources',
             'Rozdělte doložené vnitřní zisky na osoby a osvětlení/vybavení pro všechny provozní režimy.')
    e.update(formal_attribution_accepted=not any(v is None for v in e['known_useful_gains_kwh'].values()),
        attribution_convention='Monthly net exterior/ground loss; utilized gains retain signed opaque/sky corrections. Interzone and heating-cutoff terms are shown separately, not hidden in a positive pie.',
        no_hourly_counterfactual_attribution_claimed=True)
    envelope=[];ids=set()
    schedule=p['envelope_schedule']
    for row in schedule['exterior']+schedule['ground']:
        sid=row['id'];ids.add(sid);entry=deepcopy(row)
        if not s.element_names.get(sid,'').strip():need('F','supplement.element_names.'+sid,'Jak se jmenuje konstrukce '+sid+'?')
        if not s.construction_descriptions.get(sid,'').strip():need('F','supplement.construction_descriptions.'+sid,'Doplňte popis nebo doloženou skladbu konstrukce '+sid+'.')
        entry.update(name=s.element_names.get(sid),description=s.construction_descriptions.get(sid))
        if row in schedule['ground']:
            facts=s.ground_reporting.get(sid)
            if facts is None:need('F','supplement.ground_reporting.'+sid,'Doplňte normové a referenční konstrukční U pro zemní konstrukci '+sid+'; zemní H se za U nezaměňuje.')
            else:
                entry.update(required_un20_w_m2k=facts.required_u_w_m2k,
                    reference_u_by_purpose_w_m2k=dict(classification=facts.classification_u_w_m2k,requirement=facts.requirement_u_w_m2k),
                    design_indoor_c=request.calculation.exterior_reference.zone_design_temperatures_c[row['zone_id']],
                    ratio_actual_to_classification_reference=(row['construction_u_w_m2k']/facts.classification_u_w_m2k
                        if row['construction_u_w_m2k'] is not None else None))
                if 'requirement'in cases and facts.requirement_u_w_m2k is None:
                    need('F','supplement.ground_reporting.'+sid+'.requirement_u_w_m2k',
                         'Doplňte konstrukční U požadavkové referenční podlahy '+sid+'.')
                if row['construction_u_w_m2k'] is None:need('F','calculation.mean_envelope.ground_construction_u.'+sid,'Doplňte skutečné konstrukční U celé podlahy '+sid+'.')
        envelope.append(entry)
    if (s.element_names.keys()|s.construction_descriptions.keys()|s.ground_reporting.keys())-ids:
        raise ValueError('Dokumentový soupis obsahuje konstrukci mimo aktuální obálku.')
    # The existing source-owned schedule, including every shared physical
    # source and transfer ledger, is retained instead of making up an eta.
    equipment=deepcopy(p['system_schedule_by_case'])
    # Service-side tables keep useful demand separate from source heat output.
    # DHW distribution efficiency is an annual gross-transfer ratio; pump and
    # trace heat remain explicit and are never treated as fictitious efficiency.
    for row in equipment['actual']['rows']:
        transfer=row.get('thermal_transfer')
        if transfer is None:continue
        source=row.get('source_inputs')or{}
        row['seasonal_generation_efficiency_or_cop']=source.get('efficiency',source.get('cop'))
        row['demand_coverage_fraction']=1. if not row['shared_generation']else None
        if row['service']=='dhw':
            water=declared.zones[row['zone_id']].services.dhw
            vacancies={x.month:x.fraction for x in declared.zones[row['zone_id']].unoccupied_months}
            row['annual_hot_water_m3']=math.fsum(
                (1-vacancies.get(i+1,0.))*v+vacancies.get(i+1,0.)*water.unoccupied_full_month_drawn_l.get(i+1,v)
                for i,v in enumerate(water.drawn_l))/1000
            useful=transfer['useful_heat_kwh'];gross=transfer['gross_storage_and_distribution_loss_kwh']
            row['annual_distribution_storage_ratio']=useful/(useful+gross)if useful+gross else None
    shared_generators=[]
    shared=equipment['actual'].get('shared_sources',[])
    for source in shared:
        for service,entry in source['services'].items():
            fuel=entry['carrier_input_kwh'];q=entry['useful_output_kwh']
            total=math.fsum(x['services'].get(service,{}).get('useful_output_kwh',0.)for x in shared)
            shared_generators.append(dict(source_id=source['id'],service=service,kind=entry['kind'],carrier=entry['carrier'],
                output_kwh=q,carrier_input_kwh=fuel,ambient_input_kwh=entry['ambient_input_kwh'],
                auxiliary_kwh=entry['auxiliary_kwh'],
                seasonal_generation_efficiency_or_cop=q/fuel if fuel else None,
                generation_coverage_fraction=q/total if total else None))
    solar_rows=[]
    schedule=equipment['actual'];solar=schedule.get('solar_thermal')
    if solar is not None:
        if not schedule.get('monthly_solar_thermal_balance_checked'):
            need('G','calculation.comparison.actual.solar_thermal','Uzavřete doloženou bilanci solární soustavy.')
        else:
            tested=schedule.get('solar_thermal_method')=='tested_system_method1'
            method=solar['method1'if tested else'method2']
            ports=schedule.get('solar_thermal_by_zone')or{solar['zone_id']:
                {'dhw':method['annual']}if tested else method['annual_by_service']}
            for zid,services in ports.items():
                for service,annual in services.items():
                    solar_rows.append(dict(zone_id=zid,service=service,method=1 if tested else 2,
                        layout=method.get('layout'),annual_flows_kwh=deepcopy(annual)))
    ratings=p['generator_ratings']['records'];rating_map={}
    for rating in ratings:
        key=rating['service']+'/'+(rating.get('source_id')or rating.get('zone_id'))
        if not s.device_names.get(key,'').strip():need('G','supplement.device_names.'+key,'Doplňte název a umístění zdroje '+key+'.')
        rating_map[key]=dict(rating,name=s.device_names.get(key))
    if s.device_names.keys()-rating_map.keys():raise ValueError('Název zdroje nepatří aktuální měsíční soustavě.')
    ventilation=[];lights=[]
    for zid,data in p['zone_equipment']['ventilation']['records'].items():
        facts=s.ventilation.get(zid)
        if facts is None:
            need('G','supplement.ventilation.'+zid,'Doplňte popis VZT, měsíční doby provozu, jmenovité SFP a činitel regulace pro '+zid+'.');continue
        z=declared.zones[zid];h=[m.hours for m in z.climate]
        fans=z.fans
        if fans is not None and not getattr(fans,'operating_design',None)and getattr(fans,'method',None)!='independent_monthly_fan_systems':
            _same(facts.nominal_total_sfp_ws_m3,fans.count*fans.specific_power_ws_m3,'G.'+zid+'.nominal_SFP')
            _same(facts.control_factor,fans.control_factor,'G.'+zid+'.control_factor')
        if any(a>b for a,b in zip(facts.operating_hours,h)):raise ValueError('Provoz VZT přesahuje kalendářní měsíc.')
        vacant={x.month:x for x in z.unoccupied_months}
        volume=0.;recovered_volume=0.
        for index,row in enumerate(zones[zid]['monthly']):
            for fraction,empty,state in modes(row):
                op=vacant[index+1]if empty else z.operation[index]
                v=fraction*op.mechanical_flow_m3_h*h[index]
                volume+=v;recovered_volume+=v*op.heat_recovery_efficiency
        hours=math.fsum(facts.operating_hours)
        if not hours and volume:raise ValueError('Nenulové větrání má nulovou dobu provozu.')
        average=volume/hours if hours else 0.
        if average>data['nominal_flow_m3_h']+1e-8:raise ValueError('Provozní průtok překračuje doložený jmenovitý průtok VZT.')
        ventilation.append(dict(zone_id=zid,**data,**facts.model_dump(mode='json'),average_operating_flow_m3_h=average,
            operating_fraction=hours/sum(h),annual_electricity_kwh=sum(m['carrier_kwh_by_service'].get('ventilation',{}).get('electricity',0.)for m in zones[zid]['delivered_energy']['monthly']),
            seasonal_recovery_efficiency=recovered_volume/volume if volume else 0.))
    for zid,data in p['zone_equipment']['lighting']['records'].items():
        factors=s.lighting_factors.get(zid)
        if factors is None:need('G','supplement.lighting_factors.'+zid,'Doplňte doložené vykazovací činitele osvětlení pro '+zid+'.')
        else:lights.append(dict(zone_id=zid,**data,**factors.model_dump(mode='json'),
            reference_area_m2=request.calculation.comparison.zones[zid].energy_reference_area_m2))
    if s.ventilation.keys()-p['zone_equipment']['ventilation']['records'].keys()or s.lighting_factors.keys()-p['zone_equipment']['lighting']['records'].keys():
        raise ValueError('Doplněk VZT nebo osvětlení patří k neaktivní soustavě.')
    if not s.implementation_information_sources or any(not v.strip()for v in s.implementation_information_sources):
        need('J','supplement.implementation_information_sources','Uveďte dohledatelné zdroje informací o realizaci opatření, nákladech a financování.')
    signature={field:''for field in SIGNATURE_FIELDS}
    if p['signature_block']!=signature:raise ValueError('Očekává se prázdné pole specialisty; podpis se nevytváří.')
    sections={letter:dict(title=title,status='awaiting_specialist'if letter=='K'else'complete',
        missing=[m for m in missing if m['section']==letter])for letter,title in SECTION_TITLES.items()}
    for row in sections.values():
        if row['missing']:row['status']='incomplete'
    # Client fields never grant normative or legal issuance. The old working
    # protocol remains byte-for-byte data-equivalent and separately available.
    complete=not missing
    protocol=dict(version=VERSION,calculation_interval='monthly',identification=p['identification'],
        energy_reference_area_m2=p['energy_reference_area_m2'],purpose=result.get('requirement_assessment'),
        sections=sections,annual_energy_rows=annual_rows,section_E=e,section_F=envelope,
        section_G=dict(schedules=equipment,generators=rating_map,shared_generators=shared_generators,solar=solar_rows,
            ventilation=ventilation,lighting=lights),
        section_H=p.get('alternative_review'),section_I=p.get('requirement_assessment'),
        section_J=dict(recommendation=p.get('recommendation_review'),
            information_sources=s.implementation_information_sources,
            project_documentation=(identity or {}).get('project_documentation')),
        signature_block=signature,supplement=s.model_dump(mode='json'),source_binding=binding,
        original_calculation_protocol_sha256=result['protocol_sha256'],
        source_calculation_input_sha256=result['input_sha256'],
        geometry_sha256=result['geometry_sha256'],implementation_sha256=hashes(),
        template_source=deepcopy(CURRENT_TEMPLATE_SOURCE),content_complete=complete,
        ready_for_specialist_review=complete,used_methods_independently_accepted=False,
        no_legal_issuance_or_certification_claimed=True,can_issue=False,
        enex=dict(state='TODO_official_XSD_and_import_deferred_by_user',can_submit=False),
        missing=missing)
    return dict(project_id=result['project_id'],revision=result['revision'],
        content_complete=complete,ready_for_specialist_review=complete,can_issue=False,
        missing=missing,protocol=protocol,protocol_sha256=intake.digest(protocol),calculation=result)


def prepare(doc,request):
    intake._revision(doc,request.calculation.revision)
    result=monthly.evaluate(doc,request.calculation)
    review=source_data.require_ready(doc)
    raw,binding=intake._ref(doc,review,request.supplement_ref)
    if not request.supplement_ref.target_path.startswith('/penb/'+REGISTRY+'/'):
        raise ValueError('Doplněk musí mít vlastní registrovaný dokumentový podklad.')
    if intake.digest(raw)!=intake.digest(request.supplement.model_dump(mode='json')):
        raise ValueError('Doplněk se liší od přezkoumaného zdrojového faktu.')
    if request.supplement.source_basis.sha256 not in set(binding['source_hashes'].values()):
        raise ValueError('Doplněk postrádá přezkoumaný originál.')
    return assemble(result,request,binding)


def require_complete(package):
    if not package['content_complete']:
        raise ValueError('Neúplný protokol PENB: '+'; '.join(m['path']for m in package['missing']))
