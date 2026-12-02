"""Current-source composition of a declared battery input book and upstream HVAC.

The HVAC view removes only the downstream battery conversion. It recomputes
the original no-storage service books on the same physical thermal results;
neither a cached PASS nor the new loss-inclusive book certifies HVAC demand.
"""
from copy import deepcopy
import hashlib,json,math,sys
from pathlib import Path
from . import penb_battery_book as book,penb_pv_accounting as base

REVIEWED_BOOK_SHA256='205dfb67353456fcff52e4f8ce22804a552752c43b3e2b359d621c2fdec8eaa2'
DISPATCH_TOTAL_FIELDS = (
    'pv_kwh', 'grid_all_kwh', 'grid_regulated_kwh', 'onsite_regulated_kwh', 'other_load_kwh',
    'battery_charge_kwh', 'battery_discharge_kwh', 'battery_loss_kwh', 'immersion_kwh',
    'preheat_delivered_kwh', 'preheat_loss_kwh', 'export_kwh',
)
DOWNSTREAM_BOOK_FIELDS={'annual_delivered_kwh','annual_nonrenewable_primary_kwh',
    'annual_primary_before_export_kwh','export_credit_kwh','end_uses','carriers',
    'carrier_end_uses_kwh','primary_carrier_end_uses_kwh','iso52000_accounting_audit',
    'hourly','monthly','storage','reference_primary_accounting_kwh',
    'maximum_carrier_use_balance_error_kwh','photovoltaic_accounting',
    'photovoltaic_battery_subsystem'}


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def contract():
    return dict(**book.contract(),building_configuration_field='pv.battery_subsystem',
        workflow_group='renewables',result_path='verification_scope.photovoltaic_accounting_acceptance',
        component_result_path='cases.actual.systems.photovoltaic_battery_subsystem',
        physical_ports_are_not_allocated_service_inputs=True,
        input_preview_is_not_result_acceptance=True,source_facts_are_not_approval=True,
        preheater_and_export_benefit_supported=False)


def presentation(record):
    """A display snapshot never substitutes fresh building acceptance."""
    r=record['calculation'];uses=r['annual']['end_uses_kwh']
    return dict(method=r['method'],source_review=r['source_review'],
        terminal_delivered_kwh=r['terminal_annual']['delivered_kwh'],
        allocated_delivered_kwh=r['annual']['delivered_kwh'],
        annual_charge_input_kwh=r['annual_charge_input_kwh'],
        annual_terminal_battery_output_kwh=r['annual_terminal_battery_output_kwh'],
        annual_battery_loss_kwh=r['annual_battery_loss_kwh'],
        EPB_battery_loss_kwh=math.fsum(r['annual_battery_loss_by_slot_kwh'][u] for u in uses),
        non_EPB_battery_input_kwh=r['annual_battery_input_by_slot_kwh']['non_epb'],
        allocation_weights=r['allocation_weights'],
        allocated_input_is_not_same_hour_generation=True,
        CSN_SOC_equation_claimed=False,calculation_accepted_by_summary=False)


def dispatch(regulated,other,production,pv,generation_audit):
    """Normalize only aggregate physical ports for the existing system loop.

    The final source/service book is recomputed with all real purposes after
    the upstream ledger exists, and is retained separately in the result.
    """
    from . import penb_pv_storage
    request=book.physical_request(pv.battery_subsystem,
        epb_electricity_kwh={'heating':list(map(float,regulated))},
        non_epb_electricity_kwh=list(map(float,other)),
        pv_net_production_kwh=list(map(float,production)))
    physical=penb_pv_storage.calculate(request)
    rows=[]
    for h in physical['hourly']:
        rows.append(dict(pv_kwh=h['pv_net_production_kwh'],
            grid_all_kwh=h['grid_epb_kwh']+h['grid_non_epb_kwh'],
            grid_regulated_kwh=h['grid_epb_kwh'],
            onsite_regulated_kwh=h['pv_epb_direct_kwh']+h['battery_epb_delivered_kwh'],
            other_load_kwh=h['non_epb_electricity_gross_kwh'],
            battery_charge_kwh=h['battery_charge_ac_kwh'],battery_discharge_kwh=h['battery_discharge_ac_kwh'],
            battery_loss_kwh=math.fsum(h[k] for k in ['battery_charge_loss_kwh','battery_discharge_loss_kwh','battery_self_discharge_loss_kwh']),
            battery_soc_kwh=h['battery_soc_kwh'],immersion_kwh=0.,preheat_delivered_kwh=0.,
            preheat_loss_kwh=0.,preheat_soc_kwh=0.,preheat_charging_permitted=False,
            export_kwh=h['grid_export_kwh'],balance_error_kwh=h['electric_balance_error_kwh']))
    return dict(hourly=rows,preheat_operation='not_used',
        periodic_cycles=physical['battery_state_solver']['map_evaluations'],
        periodic_solver=physical['battery_state_solver'],
        initial_battery_kwh=physical['initial_battery_soc_kwh'],final_battery_kwh=physical['final_battery_soc_kwh'],
        initial_preheat_kwh=0.,final_preheat_kwh=0.,
        maximum_balance_error_kwh=physical['maximum_electric_balance_error_kwh'],
        photovoltaic_production_audit=generation_audit,
        totals={k:math.fsum(r[k] for r in rows) for k in DISPATCH_TOTAL_FIELDS})


def upstream_view(configuration,compiled,system_cases=None,*,include_direct_PV=True):
    if configuration.pv.battery_subsystem is None:
        return configuration,compiled,system_cases
    pv=configuration.pv
    raw=pv.model_dump(mode='json');raw.pop('battery_subsystem')
    if not include_direct_PV:
        # The selected HP verifier accepts a generator input book before any
        # PV conversion. Battery/PV ownership stays a separate proof below.
        raw=type(pv)().model_dump(mode='json')
    # This is a downstream replay of a source-owned case. A parent obtained
    # by removing its preheater can be a valid physical operand even when
    # it would fail the public admission rules for a new installation.
    without=configuration.model_copy(deep=True)
    without.pv=type(pv).model_validate(raw)
    mapped=dict(compiled,configuration_sha256=digest(without.model_dump(mode='json')))
    cases=None
    if system_cases is not None:
        from . import penb_systems
        cases={key:dict(row) for key,row in system_cases.items()}
        # Loss heat is expressly outside conditioned space, so removing only
        # this downstream electrical converter leaves the thermal operands.
        actual = cases['actual']
        solar = compiled.get('pipeline_solar_thermal')
        active = compiled.get('pipeline_active_systems') or {}
        if solar is not None:
            from . import penb_solar_thermal_main, penb_solar_thermal_services
            context = penb_solar_thermal_main.context(without, solar)
            fresh = penb_solar_thermal_services.calculate(
                actual['thermal'], compiled['services'], without, solar_context=context)
        elif any(active.get(key) for key in ('local_generation', 'local_generation_network', 'cold_storage')):
            from . import penb_local_cold_main
            fresh = penb_local_cold_main.recalculate_bound(without, compiled, actual)
        else:
            fresh = penb_systems.calculate(actual['thermal'], compiled['services'], without)
        # Preserve original HVAC records for their own fresh verifiers. Only
        # downstream book fields are projected: a modified original pump or
        # source audit cannot disappear inside this counterfactual recompute.
        original=cases['actual']['systems']
        projected={k:v for k,v in original.items() if k not in DOWNSTREAM_BOOK_FIELDS}
        projected.update({k:v for k,v in fresh.items() if k in DOWNSTREAM_BOOK_FIELDS})
        cases['actual']=dict(cases['actual'],systems=projected)
    return without,mapped,cases


def _near(a,b,label):
    if isinstance(a,bool) or not isinstance(a,(int,float)) or not math.isfinite(a) or not math.isclose(a,b,
        rel_tol=512*sys.float_info.epsilon,abs_tol=1e-9 if label.startswith(('annual','month')) else 1e-12):
        raise ValueError('Změněný vstup nebo výsledek bateriového subsystému: '+label)


def evaluate(configuration,compiled,*,system_cases=None,view=None):
    result=dict(status='input_context_missing',phase='inputs',results_checked=False,
        scope='method6_PV_declared_cyclic_battery_input_book_no_export_benefit',
        accepted_scope_sha256=None,required_reference_purposes=[],reasons=[],
        upstream_service_methods_accepted=False,CSN_SOC_equation_claimed=False,
        whole_PENB_accepted=False,can_issue=False)
    try:
        if digest(configuration.model_dump(mode='json'))!=compiled.get('configuration_sha256'):
            raise ValueError('Bateriový překlad není svázaný s aktuální konfigurací.')
        if hashlib.sha256(Path(book.__file__).read_bytes()).hexdigest()!=REVIEWED_BOOK_SHA256:
            raise ValueError('Bateriová kniha zatím nemá nezávisle schválený současný operátor.')
        cfg,base_compiled,cases=view or upstream_view(configuration,compiled,system_cases)
        review=base.evaluate(cfg,base_compiled,system_cases=cases)
        result.update(required_reference_purposes=review.get('required_reference_purposes',[]),
            uncredited_physical_method_review=review,source_review=book.SOURCE_REVIEW)
        if review['status']!='verified_component_for_declared_scope':
            result.update(status=review['status'],reasons=review.get('reasons',[]))
            return result
        if system_cases is None:return result
        record=system_cases['actual']['systems'].get('photovoltaic_battery_subsystem')
        if not isinstance(record,dict):raise ValueError('Chybí původ bateriových portů a účetní knihy.')
        source=cases['actual']['systems']['photovoltaic_accounting']['input']
        request=book.Request(method=book.METHOD,spec=configuration.pv.battery_subsystem,
            physical=book.physical_request(configuration.pv.battery_subsystem,
                epb_electricity_kwh=source['epb_electricity_kwh'],
                non_epb_electricity_kwh=source['non_epb_electricity_kwh'],
                pv_net_production_kwh=source['pv_net_production_kwh'],
                other_carriers_kwh=source['other_carriers_kwh']))
        if digest(request.model_dump(mode='json'))!=digest(record.get('input')):
            raise ValueError('Bateriové vstupy se liší od současných služeb, výroby nebo zdrojového řízení.')
        calculated=book.calculate(request)
        if digest(calculated)!=digest(record.get('calculation')):
            raise ValueError('Uložená bateriová kniha není čerstvým výsledkem současných vstupů.')
        if record.get('upstream_service_methods_accepted_by_this_record') is not False:
            raise ValueError('Bateriový subsystém nesmí sám schvalovat výrobu tepla či větrání.')
        actual=system_cases['actual']['systems'];annual=calculated['annual']
        series=calculated['allocated_carrier_end_uses_kwh']
        # Reconcile the original result, not the no-battery HVAC projection.
        # The existing validator covers both energy matrices, factors and all
        # month/year sums. Exact inventories and hourly service operands below
        # additionally prevent an omitted/extra reporting row from passing.
        base._a_matrix_totals(actual,'battery.actual',expected=series)
        carriers=set(series);uses=set(request.physical.epb_electricity_kwh)
        def keys(value,wanted,label):
            if not isinstance(value,dict) or set(value)!=wanted:
                raise ValueError('Neúplná nebo nadbytečná bateriová kniha: '+label)
        keys(actual['carriers'],carriers,'annual.carriers')
        keys(actual['end_uses'],uses,'annual.end_uses')
        keys(actual['carrier_factors'],carriers,'annual.factors')
        for name in ['carrier_end_uses_kwh','primary_carrier_end_uses_kwh']:
            keys(actual[name],carriers,'annual.'+name)
            for carrier,row in actual[name].items():keys(row,uses,'annual.'+name+'.'+carrier)
        if len(actual['hourly'])!=8760 or [r['hour_of_year'] for r in actual['hourly']]!=list(range(1,8761)):
            raise ValueError('Chybí úplná hodinová osa bateriového výsledku.')
        for carrier,row in annual['carrier_end_uses_kwh'].items():
            for use,value in row.items():
                _near(actual['carrier_end_uses_kwh'][carrier][use],value,'annual.matrix.'+carrier+'.'+use)
                _near(actual['primary_carrier_end_uses_kwh'][carrier][use],value*base.CZ_NREN[carrier],'annual.primary.'+carrier+'.'+use)
        _near(actual['annual_delivered_kwh'],annual['delivered_kwh'],'annual.delivered')
        _near(actual['annual_nonrenewable_primary_kwh'],annual['nonrenewable_primary_kwh'],'annual.primary')
        _near(actual['export_credit_kwh'],0.,'annual.waived_export')
        for n,(h,p) in enumerate(zip(actual['hourly'],calculated['physical']['hourly'])):
            keys({k:v for k,v in h.items() if k in {u+'_kwh' for u in base.USES}},
                {u+'_kwh' for u in uses},'hour.services')
            for use in uses:
                _near(h[use+'_kwh'],math.fsum(row[use][n] for row in series.values()),'hour.service.'+use)
            for name,key in [('pv_kwh','pv_net_production_kwh'),('battery_charge_kwh','battery_charge_ac_kwh'),
                ('battery_discharge_kwh','battery_discharge_ac_kwh'),('battery_soc_kwh','battery_soc_kwh'),
                ('export_kwh','grid_export_kwh')]:_near(h[name],p[key],'hour.'+str(n)+'.'+name)
            for name,value in dict(grid_all_kwh=p['grid_epb_kwh']+p['grid_non_epb_kwh'],
                grid_regulated_kwh=p['grid_epb_kwh'],
                onsite_regulated_kwh=p['pv_epb_direct_kwh']+p['battery_epb_delivered_kwh'],
                other_load_kwh=p['non_epb_electricity_gross_kwh'],
                battery_loss_kwh=math.fsum(p[k] for k in ['battery_charge_loss_kwh','battery_discharge_loss_kwh','battery_self_discharge_loss_kwh']),
                immersion_kwh=0.,preheat_delivered_kwh=0.,preheat_loss_kwh=0.,preheat_soc_kwh=0.,
                balance_error_kwh=p['electric_balance_error_kwh']).items():_near(h[name],value,'hour.'+name)
            if h.get('preheat_charging_permitted') is not False:raise ValueError('Baterie nesmí skrytě povolit předehřev.')
            _near(h['delivered_kwh'],calculated['hourly_delivered_kwh'][n],'hour.delivered'+str(n))
            _near(h['nonrenewable_primary_kwh'],calculated['hourly_nonrenewable_primary_kwh'][n],'hour.primary'+str(n))
        if len(actual['monthly'])!=12 or [m['month'] for m in actual['monthly']]!=list(range(1,13)):
            raise ValueError('Chybí všech dvanáct měsíců bateriové knihy.')
        for month,wanted in zip(actual['monthly'],calculated['monthly']):
            keys(month['carriers'],carriers,'month.carriers')
            keys(month['end_uses'],uses,'month.end_uses')
            keys(month['carrier_end_uses_kwh'],carriers,'month.matrix')
            for carrier,row in month['carrier_end_uses_kwh'].items():keys(row,uses,'month.matrix.'+carrier)
            _near(month['delivered_kwh'],wanted['delivered_kwh'],'month.delivered')
            _near(month['nonrenewable_primary_kwh'],wanted['nonrenewable_primary_kwh'],'month.primary')
            for carrier,row in wanted['carrier_end_uses_kwh'].items():
                for use,value in row.items():_near(month['carrier_end_uses_kwh'][carrier][use],value,'month.matrix')
        storage=actual['storage'];physical=calculated['physical']
        wanted_generation=dict(cases['actual']['systems']['storage']['photovoltaic_production_audit'],
            allocation='Declared PV-only battery subsystem; physical ports separate from allocated service-input/loss book.')
        if digest(storage.get('photovoltaic_production_audit'))!=digest(wanted_generation):
            raise ValueError('Změněná zdrojová metadata výroby FVE v bateriovém protokolu.')
        from . import penb_iso52000
        weighted=penb_iso52000.weighted_ledger(series,{k:base.CZ_NREN[k] for k in series})
        audit=actual['iso52000_accounting_audit']
        if set(audit.get('annual',{}))!=set(weighted['annual']):
            raise ValueError('Neúplná souhrnná metadata vážení ISO52000.')
        for key,value in weighted['annual'].items():_near(audit['annual'][key],value,'annual.ISO52000.'+key)
        for key,value in dict(factors={k:base.CZ_NREN[k] for k in series},
            status='selected_PV_declared_cyclic_battery_subsystem_input_book',
            source_battery_review=book.SOURCE_REVIEW,source_review=penb_iso52000.source_review(),
            interval_audit=weighted['audit'],
            weighted_result_used_in_primary_indicator=True,battery_loss_in_delivered_input=True,
            allocated_solar_is_not_same_hour_production=True,CSN_SOC_equation_claimed=False,
            export_benefit_applied=False,export_step_A_factor=0.).items():
            if digest(audit.get(key))!=digest(value):raise ValueError('Změněná metadata vážení baterie: '+key)
        for name,value in dict(initial_battery_kwh=physical['initial_battery_soc_kwh'],
            final_battery_kwh=physical['final_battery_soc_kwh'],initial_preheat_kwh=0.,final_preheat_kwh=0.,
            maximum_balance_error_kwh=physical['maximum_electric_balance_error_kwh']).items():_near(storage[name],value,'annual.storage.'+name)
        expected_totals={k:math.fsum(h[k] for h in actual['hourly']) for k in DISPATCH_TOTAL_FIELDS}
        keys(storage['totals'],set(expected_totals),'storage.totals')
        for key,value in expected_totals.items():_near(storage['totals'][key],value,'annual.storage.total.'+key)
        if storage.get('periodic_solver')!=physical['battery_state_solver'] or storage.get('preheat_operation')!='not_used':
            raise ValueError('Chybí aktuální periodický stav baterie bez tepelného předehřevu.')
        for role in ['reference','reference_requirement']:
            if role in system_cases:
                systems=system_cases[role]['systems']
                if 'photovoltaic_battery_subsystem' in systems:raise ValueError('Reference zdědila skutečnou baterii.')
                base._a_reference(system_cases[role],request.physical.non_epb_electricity_kwh,role)
        result.update(status='verified_component_for_declared_scope',phase='results',results_checked=True,
            accepted_scope_sha256=digest(dict(configuration=configuration.model_dump(mode='json'),
                upstream_PV=review['accepted_scope_sha256'],record=record)),
            independently_assessed_upstream_demand_required=True,
            annual_battery_loss_kwh=calculated['annual_battery_loss_kwh'],
            annual_non_EPB_battery_input_kwh=calculated['annual_battery_input_by_slot_kwh']['non_epb'])
    except (ValueError,KeyError,TypeError,ArithmeticError) as error:
        result.update(status='method_evidence_missing',results_checked=False,
            reasons=[dict(code='battery_subsystem_composition_not_verified',detail=str(error))])
    return result
