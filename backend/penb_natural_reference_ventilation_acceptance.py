"""Natural outdoor-air reference boundary and the separate H30 diagnostic.

ISO52016 §6.5.10 Eq61 gives each outdoor stream rho*cp*q and outdoor supply
temperature, including infiltration. This directly supports the BASIC0
physical operator. Current Table 1 lists 30% under mechanical ventilation.
Applying it to a natural outdoor-air stream remains a diagnostic variant.

Both operators can be checked without changing physical flow or inventing a
fan/AHU. Residential natural0 is not blocked by an unused nonresidential30
question. This component performs no annual thermal simulation or normative
choice for an entire nonresidential reference building.
"""
import hashlib
import json
import math
from numbers import Real
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis


METHOD='natural-reference-outdoor-air-and-current-H-candidate-v1'
BASIC='ISO52016-natural-outdoor-basic0'
CANDIDATE='CZ264-nonres-annual-H30-current-coefficient-candidate'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
MONTH_HOURS=(744,672,744,720,744,720,744,744,720,744,720,744)
SOURCE_REVIEW=[
    dict(source='ČSN EN ISO52016-1:2019 catalogue508210',
        primary='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210',
        locator='Root primary visual reading2026-10-28, §6.5.10.1 Eq61 and note1, §6.5.10.2 printed86–87',
        established='Separate Hve=rho*cp*q for mechanical, slot, infiltration, combustion and window streams; outdoor streams including infiltration have outdoor supply temperature. Other supply temperature requires upstream M5-6.',
        not_established='An installed AHU or a legal override for hypothetical naturally ventilated nonresidential reference.'),
    dict(source='Current264/2020 amended222/2024',primary='https://e-sbirka.gov.cz/sb/2020/264/2024-09-01',
        locator='§2(a), Annex1(2), Table1 fan row827 and annual-H0/30 rows873–890 in primary readback',
        established='Reference keeps actual parameters except listed reference parameters; residential annual-H0 and nonresidential30 rows; fan SFP explicitly applies to mechanical ventilation.',
        interpretation='Under §2(e)–(f) and Annex 1(2), Table 1 mechanical-ventilation parameters do not create a mechanical system or alter natural outdoor supply.'),
]
H30_OUTSIDE_SCOPE=dict(code='natural_reference_H30_outside_mechanical_scope',
    detail='Diagnostických 30 % snižuje tepelný tok přirozeného přívodu mimo oddíl Nucené větrání tabulky 1.',
    proposed_resolution='Pro přirozený přívod použít venkovní teplotu bez rekuperace a s oddělenou infiltrací.',
    no_vendor_fitting=True)


class ZoneChoice(Model):
    purpose: Literal['classification','requirement']
    zone_id: str = Field(min_length=1,max_length=100)
    residential: bool
    source_basis: Basis
    operator: Literal['ISO52016-natural-outdoor-basic0',
        'CZ264-nonres-annual-H30-current-coefficient-candidate']

    @model_validator(mode='after')
    def applicable_candidate(self):
        if self.residential and self.operator==CANDIDATE:
            raise ValueError('Kandidátní30% větev nepatří obytné zóně.')
        return self


class Selection(Model):
    method: Literal['natural-reference-outdoor-air-and-current-H-candidate-v1']
    source_basis: Basis
    choices: dict[Literal['classification','requirement'],dict[str,ZoneChoice]] = Field(min_length=1,max_length=2)

    @model_validator(mode='after')
    def identity(self):
        if 'classification' not in self.choices:
            raise ValueError('Chybí klasifikační přirozená reference.')
        for purpose,rows in self.choices.items():
            if not rows or any(row.purpose!=purpose or row.zone_id!=zid for zid,row in rows.items()):
                raise ValueError('Účel a zóna přirozeného referenčního kontextu nejsou totožné s jeho klíčem.')
        return self


def _sha(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _number(value):
    # Existing zero-flow fan audit may contain NumPy real scalars from max().
    # Accept real numeric operands, never bools or coercible numeric strings.
    return isinstance(value,Real) and not isinstance(value,bool) and math.isfinite(value)


def _need(condition,message):
    if not condition:raise ValueError(message)


def _close(actual,expected,label):
    _need(_number(actual) and math.isclose(actual,expected,rel_tol=2e-11,abs_tol=2e-9),
        'Neshodná přirozená větrací bilance: '+label)


def _series(value,label):
    _need(isinstance(value,list) and len(value)==8760 and
        all(_number(v) and v>=0 for v in value),'Chybí konečná nezáporná řada8760: '+label)
    return value


def _building(value):
    from .epb_building import Building
    _need(isinstance(value,Building),'Chybí živý typovaný fyzický případ přirozeného větrání.')
    raw=value.model_dump(mode='python')
    for zone in raw['zones']:
        _need(type(zone['warmup_hours']) is int and zone['warmup_hours']==744,
            'Přirozená hranice vyžaduje celočíselných744hodin inicializace.')
        for hour in zone['hours']:
            _need(type(hour['month']) is int and type(hour['hour_ending']) is int,
                'Hodinový kalendář přirozeného přívodu musí mít přísně celočíselné položky.')
    case=Building.model_validate(raw)
    _need(case.directed_airflow is None and not case.air_links,
        'Jednosměrná nebo mezizónová vzduchová síť vyžaduje vlastní přejímku.')
    months=[12]*744+[m for m,length in enumerate(MONTH_HOURS,1) for _ in range(length)]
    for zone in case.zones:
        _need(len(zone.hours)==9504,'Přirozený přívod vyžaduje744+8760hodin.')
        for n,(hour,month) in enumerate(zip(zone.hours,months)):
            _need(hour.month==month and hour.hour_ending==n%24+1,'Nesouvislý kalendář přirozeného přívodu.')
        _need(zone.heating_capacity_w>0 and not zone.unconditioned,'Tato hranice je vymezena pro vytápěné zóny.')
        _need(zone.cooling_capacity_w==0 and not any(h.cooling_enabled for h in zone.hours),
            'RočníH hranice nepřijímá současnou větev chlazení.')
        _need(zone.pressure_infiltration is None and zone.ventilation_heat_recovery is None and
            zone.ventilation_supply_profile is None and zone.passive_balanced_heat_recovery is None and
            not any(h.mechanical_airflow_m3_h for h in zone.hours),
            'Přirozená hranice nemůže převzít tlakový, mechanický ani předepsaný přívod.')
        fields=('month','hour_ending','temperature_c','airflow_m3_h','mechanical_airflow_m3_h',
            'reference_ventilation_airflow_m3_h','heating_enabled','cooling_enabled')
        _need(all(all(getattr(a,key)==getattr(b,key) for key in fields)
            for a,b in zip(zone.hours[:744],zone.hours[-744:])),
            'Inicializace přirozeného přívodu neopakuje stejné poslední744hodinové operandy.')
    return case


def _operator_digest(case):
    return _sha(dict(zones={zone.id:dict(air_capacity_wh_m3k=zone.air_capacity_wh_m3k,
        reference_ventilation_recovery=zone.reference_ventilation_recovery.model_dump(mode='json')
            if zone.reference_ventilation_recovery else None,
        hours=[dict(month=h.month,hour_ending=h.hour_ending,outdoor_c=h.temperature_c,
            physical_flow_m3_h=h.airflow_m3_h,eligible_flow_m3_h=h.reference_ventilation_airflow_m3_h,
            mechanical_flow_m3_h=h.mechanical_airflow_m3_h) for h in zone.hours]) for zone in case.zones}))


def _result(row,expected,services,choices,role):
    """Check receiving-temperature ledgers, never the source of those temperatures."""
    _need(isinstance(row,dict),'Chybí aktuální výsledková role: '+role)
    physical=_building(row.get('physical_input'))
    _need(_operator_digest(physical)==_operator_digest(expected),'Výsledek patří jinému aktuálnímu větracímu operátoru: '+role)
    thermal=row['thermal'];systems=row['systems']
    _need(thermal.get('input_sha256')==hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
        'Tepelný vstupní otisk neodpovídá aktuálnímu fyzickému případu.')
    _need(type(thermal.get('hours_calculated')) is int and thermal['hours_calculated']==8760 and
        type(thermal.get('warmup_hours')) is int and thermal['warmup_hours']==744,
        'Chybí přesná hodinová totožnost výsledku744/8760.')
    rows=thermal.get('hourly');ledger=systems.get('hourly')
    _need(isinstance(rows,list) and isinstance(ledger,list) and len(rows)==len(ledger)==8760,
        'Chybí všechny hodinové výsledky přirozeného větrání.')
    ids={zone.id for zone in physical.zones}
    carriers=systems.get('carrier_end_uses_kwh')
    _need(isinstance(carriers,dict) and 'electricity' in carriers,
        'Chybí explicitní elektrický energonositel s nulovou ventilátorovou spotřebou.')
    annual_net=0.;monthly_net=[0.]*12;observed={}
    for zone in physical.zones:
        service=services[zone.id];choice=choices.get(zone.id) if choices else None
        eta=.3 if choice is not None and choice.operator==CANDIDATE else 0.
        recovered=[];eligible_net=[];infiltration_net=[]
        for n,(hour,result) in enumerate(zip(zone.hours[744:],rows)):
            _need(set(result.get('zones',{}))==ids,'Výsledkové zóny nejsou shodné s fyzickým případem.')
            air=result['zones'][zone.id].get('air_temperature_c')
            _need(_number(air),'Chybí konečná přijímací teplota vnitřního vzduchu.')
            q=service['outdoor_flow_m3_h'][n];infiltration=service['infiltration_flow_m3_h']
            dtheta=hour.temperature_c-air
            recovery=zone.air_capacity_wh_m3k*q*eta*(-dtheta)/1000
            hygiene=zone.air_capacity_wh_m3k*q*(1-eta)*dtheta/1000
            leakage=zone.air_capacity_wh_m3k*infiltration*dtheta/1000
            recovered.append(recovery);eligible_net.append(hygiene);infiltration_net.append(leakage)
            monthly_net[hour.month-1]+=hygiene+leakage
        net=math.fsum(eligible_net)+math.fsum(infiltration_net);annual_net+=net
        if zone.reference_ventilation_recovery is not None:
            audit=thermal.get('reference_ventilation_recovery_audit',{}).get(zone.id)
            _need(isinstance(audit,dict),'Chybí samostatný výsledkový účet referenčníhoH operátoru.')
            for key,value in dict(eligible_annual_volume_m3=math.fsum(service['outdoor_flow_m3_h']),
                    physical_outdoor_annual_volume_m3=math.fsum(service['outdoor_flow_m3_h'])+8760*service['infiltration_flow_m3_h'],
                    recovered_heat_kwh=math.fsum(recovered),eligible_ventilation_net_heat_kwh=math.fsum(eligible_net)).items():
                _close(audit.get(key),value,role+'/'+zone.id+'/'+key)
            _need(audit.get('infiltration_recovered') is False and audit.get('hourly_heating_power_gate') is False,
                'Referenční účet nesmí rekuperovat infiltraci ani používat hodinovou bránu vytápění.')
        observed[zone.id]=dict(coefficient=1-eta,recovered_heat_kwh=math.fsum(recovered),
            eligible_net_heat_kwh=math.fsum(eligible_net),unrecovered_infiltration_net_heat_kwh=math.fsum(infiltration_net))
    boundary=thermal.get('boundary_flow_audit',{})
    _close(boundary.get('annual',{}).get('ventilation_net_kwh'),annual_net,role+'/annualventilation')
    months=boundary.get('monthly');sm=systems.get('monthly')
    _need(isinstance(months,list) and isinstance(sm,list) and len(months)==len(sm)==12,'Chybí12měsíčních větracích účtů.')
    for m,(boundary_row,system_row) in enumerate(zip(months,sm),1):
        _need(boundary_row.get('month')==system_row.get('month')==m,'Nesouvislé měsíční větrací účty.')
        _close(boundary_row.get('ventilation_net_kwh'),monthly_net[m-1],role+'/month'+str(m))
        _close(system_row['end_uses'].get('ventilation'),0.,role+'/monthlyfan')
        _need(set(system_row.get('carrier_end_uses_kwh',{}))==set(carriers),
            'Měsíční a roční energonositele přirozeného větrání nejsou shodné.')
        for carrier,uses in system_row['carrier_end_uses_kwh'].items():_close(uses.get('ventilation'),0.,role+'/'+carrier+'/monthlyfan')
    for n,row in enumerate(ledger,1):
        _need(type(row.get('hour_of_year')) is int and row['hour_of_year']==n,'Nesouvislý soustavový větrací kalendář.')
        _close(row.get('ventilation_kwh'),0.,role+'/hourlyfan')
    _close(systems['end_uses'].get('ventilation'),0.,role+'/annualfan')
    for carrier,uses in carriers.items():_close(uses.get('ventilation'),0.,role+'/'+carrier+'/annualfan')
    fan_audit=systems.get('reference_ventilation_fan_audit',{})
    if fan_audit:
        _need(set(fan_audit)==ids,'Neshodná množina nevyužitých ventilátorových záznamů.')
        for zid,audit in fan_audit.items():
            _need(audit.get('source_basis') is None,'Přirozená zóna nesmí mít podstrčený jmenovitý zdroj ventilátoru.')
            for key in ('nominal_flow_m3_h','profile_peak_flow_m3_h','annual_electricity_kwh'):
                _close(audit.get(key),0.,role+'/'+zid+'/'+key)
    return dict(physical_operator_sha256=_operator_digest(physical),ventilation_net_kwh=annual_net,
        zones=observed,fan_electricity_kwh=0.,hours_checked=8760,
        receiving_air_temperature_prediction_accepted=False)


def evaluate(configuration,compiled,references,selection,*,system_cases=None):
    """Audit explicit BASIC0/H30 choices without altering the reference builder."""
    from .penb_assessment_models import Assessment
    from .penb_assessment_calc import reference_plan
    from . import penb_reference_ventilation as rv
    from .penb_air_properties import calculate as air_properties
    result=dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,
        phase='results' if system_cases is not None else 'inputs_and_operator_only',
        status='input_context_missing',operator_verified=False,results_checked=False,
        normative_physical_BASIC_operator_verified=False,legal_reference_application_verified=False,
        candidate_H30_is_nominal_product_efficiency=False,AHU_or_fan_installation_created=False,
        actual_thermal_method_accepted=False,whole_reference_accepted=False,can_issue=False,
        observations_by_role={},source_review=SOURCE_REVIEW,reasons=[],accepted_scope_sha256=None)
    try:
        _need(isinstance(configuration,Assessment) and isinstance(selection,Selection),'Chybí typované zadání nebo výslovná volba přirozené reference.')
        for use in configuration.zones.values():
            _need(type(use.mechanical_ventilation) is bool and not use.mechanical_ventilation and type(use.residential) is bool,
                'Tato přejímka patří jen výslovně přirozenému větrání se známou typologií.')
        cfg=Assessment.model_validate(configuration.model_dump(mode='python'))
        selected=Selection.model_validate(selection.model_dump(mode='python'))
        actual=_building(compiled['actual']);services=compiled['services']['zones']
        zones={z.id:z for z in actual.zones};ids=set(zones)
        _need(ids==set(cfg.zones)==set(services),'Neshodné aktuální zóny přirozeného větrání.')
        _need(cfg.directed_airflow is None and not cfg.reference_ventilation_supply_profiles and not cfg.reference_passive_balanced_heat_recovery,
            'Jiný přívod či vzduchová síť vyžadují samostatnou přejímku.')
        props=air_properties(cfg.air_properties)
        expected_c=props['density_kg_m3']*props['specific_heat_j_kgk']/3600
        for zid,zone in zones.items():
            service=services[zid];use=cfg.zones[zid]
            _need(use.heating_enabled and not use.cooling_enabled,
                'Aktuální typované zadání musí mít stejný vytápěný provoz bez chlazení jako tato ročníH hranice.')
            _need(service.get('mechanical_ventilation') is False and type(service.get('residential')) is bool and
                service['residential']==use.residential,'Neshodná přirozená služba nebo typologie.')
            _need(zone.reference_ventilation_recovery is None,'Skutečný přirozený přívod nesmí zdědit referenčníH úpravu.')
            hygiene=_series(service.get('outdoor_flow_m3_h'),zid+'/hygiene')
            fan=_series(service.get('mechanical_flow_m3_h'),zid+'/fan')
            leakage=service.get('infiltration_flow_m3_h')
            _need(not any(fan) and _number(leakage) and leakage>=0,'Chybí samostatná infiltrace nebo je podstrčený ventilátorový průtok.')
            _need(service.get('profile_id')==use.profile_id,
                'Aktuální typovaný profil přirozeného větrání se liší od zkompilované služby.')
            volume=service.get('volume_m3')
            _need(_number(volume) and volume>0,'Chybí konečný doložený vzduchový objem služby.')
            _close(leakage,use.infiltration_air_changes*volume,zid+'/infiltration-setting')
            _close(zone.air_capacity_wh_m3k,expected_c,zid+'/Cvol')
            for n,h in enumerate(zone.hours):
                _close(h.airflow_m3_h,hygiene[(n-744)%8760]+leakage,zid+'/actualphysicalq')
                _close(h.reference_ventilation_airflow_m3_h,0.,zid+'/actualeligibleq')
        plan=reference_plan(compiled,cfg)
        purposes=['classification']+(['requirement'] if plan['requirement_applicable'] else [])
        result['required_purposes']=purposes
        basic=True;ref_cases={}
        for purpose in purposes:
            _need(purpose in selected.choices and set(selected.choices[purpose])==ids,'Chybí přesné zdrojové volby pro použitý referenční účel.')
            ref=references[purpose]
            if isinstance(ref,dict):
                _need(ref.get('purpose')==purpose,'Referenční fyzický případ patří jinému účelu.')
                ref=ref.get('case')
            ref=_building(ref);refzones={z.id:z for z in ref.zones}
            _need(set(refzones)==ids,'Neshodné fyzické referenční zóny.')
            role='reference' if purpose=='classification' else 'reference_requirement'
            observations={}
            for zid,zone in refzones.items():
                choice=selected.choices[purpose][zid];service=services[zid]
                _need(choice.residential==cfg.zones[zid].residential,'Zdrojová referenční typologie není shodná s aktuálním zadáním.')
                eta=.3 if choice.operator==CANDIDATE else 0.
                basic &= eta==0
                model=zone.reference_ventilation_recovery
                if eta:
                    convention=cfg.reference_ventilation_convention
                    _need(convention is not None and purpose in convention.references and zid in convention.references[purpose],
                        'KandidátníH30 vyžaduje výslovná zdrojová fakta aktuálníhoH koeficientu.')
                    fact=convention.references[purpose][zid]
                    _need(fact.fan_design is None and not fact.residential,'Přirozená kandidátní reference nesmí mít jmenovitý ventilátor ani obytnou30% typologii.')
                    expected=rv.current_heating_rule(fact)
                    _need(model is not None and model.model_dump(mode='json')==expected.model_dump(mode='json'),
                        'KandidátníH30 nemá aktuální zdrojově svázaný current-air operátor.')
                else:
                    _need(model is None or model.sensible_efficiency==0.,'BASIC0 nesmí obsahovat nenulovou referenční rekuperaci.')
                _close(zone.air_capacity_wh_m3k,zones[zid].air_capacity_wh_m3k,zid+'/referenceCvol')
                maximum=0.
                for n,hour in enumerate(zone.hours):
                    original=zones[zid].hours[n];q=service['outdoor_flow_m3_h'][(n-744)%8760]
                    _close(hour.temperature_c,original.temperature_c,zid+'/referenceweather')
                    _close(hour.airflow_m3_h,q+service['infiltration_flow_m3_h'],zid+'/referencephysicalq')
                    _close(hour.reference_ventilation_airflow_m3_h,q if model is not None else 0.,zid+'/referenceeligibleq')
                    expected_reduction=zone.air_capacity_wh_m3k*q*eta
                    for previous in (-1000.,1000.):
                        reduction,forcing=rv.adjustment(zone,hour,previous)
                        _close(reduction,expected_reduction,zid+'/currentreduction')
                        _close(forcing,0.,zid+'/nopreviousairforcing')
                        maximum=max(maximum,abs(reduction-expected_reduction))
                observations[zid]=dict(operator=choice.operator,eta_H_reference=eta,
                    physical_hygiene_flow_sha256=_sha(service['outdoor_flow_m3_h']),
                    unrecovered_infiltration_m3_h=service['infiltration_flow_m3_h'],
                    source_fact_sha256=_sha(choice.model_dump(mode='json')),
                    maximum_operator_roundoff_w_k=maximum,previous_air_or_heating_power_gate_used=False,
                    nominal_fan_created=False,product_efficiency_inferred=False)
            result['observations_by_role'][role]=dict(operator_sha256=_operator_digest(ref),zones=observations)
            ref_cases[purpose]=ref
        result['operator_verified']=True
        result['normative_physical_BASIC_operator_verified']=basic
        result['legal_reference_application_verified']=basic
        result['main_reference_builder_modified']=False
        result['nonres_natural_reference_choice_resolved']=True
        if system_cases is not None:
            result['observations_by_role']['actual']=_result(system_cases['actual'],actual,services,None,'actual')
            for purpose in purposes:
                role='reference' if purpose=='classification' else 'reference_requirement'
                result['observations_by_role'][role]['results']=_result(system_cases[role],ref_cases[purpose],services,selected.choices[purpose],role)
            result['results_checked']=True
        result['status']='verified_component_for_declared_scope' if result['legal_reference_application_verified'] else 'method_evidence_missing'
        result['physical_operator_status']='verified_component_for_declared_scope' if basic else 'parametric_current_H_operator_verified'
        if not result['legal_reference_application_verified']:result['reasons']=[H30_OUTSIDE_SCOPE]
        result['operator_proof_sha256']=_sha(dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,
            selection=selected.model_dump(mode='json'),configuration=cfg.model_dump(mode='json'),
            actual_operator=_operator_digest(actual),observations=result['observations_by_role'],phase=result['phase']))
        if result['legal_reference_application_verified']:result['accepted_scope_sha256']=result['operator_proof_sha256']
    except (ValueError,KeyError,TypeError,AttributeError) as error:
        result.update(status='input_context_missing',operator_verified=False,results_checked=False,
            normative_physical_BASIC_operator_verified=False,legal_reference_application_verified=False,
            accepted_scope_sha256=None,reasons=[dict(code='current_natural_context_or_results',detail=str(error))])
    return result
