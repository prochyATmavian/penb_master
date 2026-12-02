"""Compose existing PV self-use proof with a separate actual-grid credit.

The uncredited counterfactual is rebuilt only inside the server review and
does not modify the source configuration, compilation or result. Its proof
still re-derives the PV plane, production, profiles and all service flows.
"""
from copy import deepcopy
import hashlib
import json
import math
import sys
from pathlib import Path
from . import penb_pv_accounting as base,penb_pv_export as export

REVIEWED_EXPORT_SHA256='8f9b15535e4465a6d521d8dc4e80087624a36fef3f8e78216a5e08c1c920962c'


def contract():
    return dict(**export.contract(),building_configuration_field='pv.grid_export_evidence',
        workflow_group='renewables',result_path='verification_scope.photovoltaic_accounting_acceptance',
        component_result_path='cases.actual.systems.photovoltaic_grid_export',
        evidence_schema=export.GridExportEvidence.model_json_schema(),
        source_facts_are_not_approval=True,reference_PV_and_export_inherited=False,
        input_preview_is_not_result_acceptance=True,
        annual_net_service_allocation='ISO52000 AnnexE E13/E14; no invented zero-denominator divisor',
        carrier_net_breakdown='Explicit proportional presentation, not new weighting factors')


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def waiver_evidence(evidence):
    return base.AccountingEvidence(method=base.METHOD,source_basis=evidence.source_basis,
        production_location=evidence.production_location,producer_allocation=evidence.producer_allocation)


def net_annual_service_book(gross,net_total):
    """AnnexE annual service allocation; proportional carrier presentation.

    E13/E14 prescribe the service allocation. Scaling each gross carrier cell
    is an explicit presentation convention, not a new statutory carrier
    factor. The original gross carrier book must remain separately available.
    """
    matrix={k:{u:float(math.fsum(v) if not isinstance(v,(int,float)) else v)
        for u,v in row.items()} for k,row in gross.items()}
    total=math.fsum(v for row in matrix.values() for v in row.values())
    if not math.isfinite(total+net_total) or total<0:
        raise ValueError('Neplatná hrubá kniha pro roční rozdělení primární energie.')
    if total==0 and net_total!=0:return None
    ratio=net_total/total if total else 1.
    return {k:{u:v*ratio for u,v in row.items()} for k,row in matrix.items()}


def _near(a,b,label):
    # Independent gross-minus-credit books round differently near zero.
    absolute_tolerance = 1e-12 if label.startswith('hour') else 1e-9
    if isinstance(a,bool) or not isinstance(a,(int,float)) or not math.isfinite(a) or not math.isclose(a,b,
        rel_tol=256*sys.float_info.epsilon,abs_tol=absolute_tolerance):
        raise ValueError('Změněný výsledek skutečného přetoku: '+label)


def evaluate(configuration,compiled,*,system_cases=None):
    evidence=configuration.pv.grid_export_evidence
    if evidence is None:return None
    result=dict(status='input_context_missing',scope='method6_PV_actual_public_grid_export_only_no_storage',
        phase='inputs',results_checked=False,accepted_scope_sha256=None,reasons=[],
        required_reference_purposes=[],upstream_service_methods_accepted=False,
        whole_PENB_accepted=False,can_issue=False)
    try:
        observed=hashlib.sha256(Path(export.__file__).read_bytes()).hexdigest()
        if observed!=REVIEWED_EXPORT_SHA256:
            raise ValueError('Exportní operátor se změnil proti nezávisle přezkoumané verzi.')
        if compiled.get('configuration_sha256')!=digest(configuration.model_dump(mode='json')):
            raise ValueError('Překlad není svázaný s aktuálním zadáním.')
        # The waiver is a known counterfactual selection of identical physical
        # inputs, never a client approval or a substituted building result.
        raw=configuration.model_dump(mode='json')
        raw['pv'].pop('grid_export_evidence',None)
        raw['pv']['accounting_evidence']=waiver_evidence(evidence).model_dump(mode='json')
        no_credit=type(configuration).model_validate(raw)
        countercompiled=dict(compiled,configuration_sha256=digest(no_credit.model_dump(mode='json')))
        countercases=None
        record=None
        if system_cases is not None:
            actual=system_cases['actual']['systems']
            record=actual.get('photovoltaic_grid_export')
            if not isinstance(record,dict):raise ValueError('Chybí aktuální vstupy a výsledek zápočtu přetoku.')
            request=export.Request.model_validate(record['input'])
            if request.evidence.model_dump(mode='json')!=evidence.model_dump(mode='json') or request.benefit_selection!='claim_actual_grid_export_only':
                raise ValueError('Připojení nebo výběr benefitu neodpovídá současnému zadání.')
            if request.physical.source_basis.model_dump(mode='json')!=evidence.source_basis.model_dump(mode='json'):
                raise ValueError('Původ fyzických vstupů přetoku se změnil.')
            if request.physical.model_dump(mode='json')!=actual['photovoltaic_accounting']['input']:
                raise ValueError('Zápočet přetoku má jiné fyzické operandy než vlastní spotřeba FVE.')
            fresh=export.calculate(request)
            if digest(fresh)!=digest(record.get('calculation')):
                raise ValueError('Uložený zápočet přetoku není čerstvým výsledkem současného operátoru.')
            if record.get('upstream_service_methods_accepted_by_this_record') is not False:
                raise ValueError('Zápočet přetoku nesmí schválit ostatní soustavy.')
            for n,(hour,expected) in enumerate(zip(actual['hourly'],fresh['series']['nonrenewable_primary_kwh']),1):
                _near(hour['nonrenewable_primary_kwh'],expected,'hour'+str(n))
            if len(actual['hourly'])!=8760:raise ValueError('Chybí všech8760 hodin přetoku.')
            _near(actual['export_credit_kwh'],fresh['annual']['grid_export_benefit_kwh'],'annual_credit')
            _near(actual['annual_nonrenewable_primary_kwh'],fresh['annual']['nonrenewable_primary_kwh'],'annual_primary')
            if len(actual['monthly'])!=12 or [m.get('month') for m in actual['monthly']]!=list(range(1,13)):
                raise ValueError('Chybí chronologická úplná roční řada dvanácti měsíců přetoku.')
            for month,expected in zip(actual['monthly'],fresh['monthly']):
                _near(month['nonrenewable_primary_kwh'],expected['nonrenewable_primary_kwh'],'month'+str(expected['month']))
            wanted=net_annual_service_book(actual['primary_carrier_end_uses_kwh'],actual['annual_nonrenewable_primary_kwh'])
            actual_net=actual.get('net_primary_carrier_end_uses_kwh')
            if wanted is None:
                if actual_net is not None:raise ValueError('Nulová hrubá základna nesmí dostat vymyšlené čisté účely.')
            else:
                if not isinstance(actual_net,dict) or set(actual_net)!=set(wanted):
                    raise ValueError('Čistá roční matice má jiné energonositele.')
                for carrier,row in wanted.items():
                    if set(actual_net[carrier])!=set(row):raise ValueError('Čistá roční matice má jiné účely.')
                    for use,value in row.items():_near(actual_net[carrier][use],value,'annual_service.'+carrier+'.'+use)
            for key,row in system_cases.items():
                if key in ('reference','reference_requirement') and 'photovoltaic_grid_export' in row['systems']:
                    raise ValueError('Reference zdědila skutečný zápočet přetoku.')
            countercases=deepcopy(system_cases)
            systems=countercases['actual']['systems']
            uncredited=fresh['gross_before_grid_export_benefit']
            systems['export_credit_kwh']=0.
            systems['annual_nonrenewable_primary_kwh']=uncredited['annual']['nonrenewable_primary_kwh']
            for h,value in zip(systems['hourly'],uncredited['series']['nonrenewable_primary_kwh']):
                h['nonrenewable_primary_kwh']=value
            for m,value in zip(systems['monthly'],uncredited['monthly']):
                m['nonrenewable_primary_kwh']=value['nonrenewable_primary_kwh']
        review=base.evaluate(no_credit,countercompiled,system_cases=countercases)
        result.update(status=review['status'],phase=review.get('phase','inputs'),
            results_checked=review.get('results_checked',False),
            required_reference_purposes=review.get('required_reference_purposes',[]),
            uncredited_physical_method_review=review,source_review=export.SOURCE_REVIEW)
        if review['status']=='verified_component_for_declared_scope' and system_cases is not None:
            result['accepted_scope_sha256']=digest(dict(configuration=configuration.model_dump(mode='json'),
                base_scope=review['accepted_scope_sha256'],record=record,export_core=observed))
            result['net_annual_service_allocation_available']=wanted is not None
            result['zero_gross_primary_with_export_resolution']=None if wanted is not None else 'Aggregate valid; E14 service allocation undefined without a source-backed zero-denominator choice.'
        else:result['reasons']=review.get('reasons',[])
    except (ValueError,KeyError,TypeError,ArithmeticError) as error:
        result.update(status='method_evidence_missing',results_checked=False,
            reasons=[dict(code='grid_export_composition_not_verified',detail=str(error))])
    return result
