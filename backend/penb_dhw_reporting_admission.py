"""Bounded normative thermal G reporting, independent of energy acceptance.

All original annual energy methods and values remain untouched. This is a
post-calculation document-admission boundary for every DHW-enabled request,
including legacy main requests without an alternative Study.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

DHW_REPORTING_ID='normative_reporting_DHW_eta_unverified'
DHW_REPORTING_SOURCE='ČSN EN 15316-1:2018, kat.505869, §7, české strany33–34'
DHW_REPORTING_REASON='Ještě je třeba normově ověřit přiřazení sezonních účinností do tabulky G pro použité zapojení TV; čitelný §7 EN15316-1 a ověřená rovnice samy nenahrazují kontrolu hranice tohoto vykazovaného ukazatele.'
G_SCOPE_REVIEW_SHA256='57c7d8af4a0043f66cb182bc46a8674206ec1f71f1dd86f26ae25a849cf2ade8'
G_SCOPE_REVIEW_PATH=Path(__file__).resolve().parent.parent/'reporting-evidence'/'R20-root-G-interpretation068.json'


def _source_scope_review():
    """A sealed server-owned interpretation, never a request approval field."""
    raw=G_SCOPE_REVIEW_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=G_SCOPE_REVIEW_SHA256:
        raise ValueError('Zdrojové rozhodnutí o úzkém rozsahu tabulky G chybí nebo bylo změněno.')
    source=json.loads(raw)
    if source['status']!='accepted_interpretation_for_explicit_bounded_shared_gas_scope':
        raise ValueError('Zdrojové rozhodnutí nepřijímá tento úzký rozsah vykazování G.')
    return dict(method='bounded-source-reviewed-thermal-G-single-shared-gas-v1',
        source_review_sha256=G_SCOPE_REVIEW_SHA256,
        source_review_schema=source['schema'],scope=deepcopy(source['scope']),
        primary_sources=deepcopy(source['sources']),
        actual_port_and_formal_G_checks_required=True,
        full_other_DHW_methods_accepted=False,whole_PENB_accepted=False)


def _distinct_scope(configuration):
    """Name exclusions before reading ports; no unsupported default approval."""
    if configuration.dhw_distribution is not None:return 'detailed_DHW_network'
    if configuration.pv.thermal_preheater is not None:return 'thermal_preheater_or_MethodB'
    if configuration.heating.recoverable_distribution_fraction or configuration.hot_water.recoverable_loss_fraction:
        return 'recoverable_system_heat_or_inferred_auxiliary_recovery'
    shared=configuration.shared_heating_dhw_supply
    if shared is None:return 'no_declared_shared_seasonal_gas_source'
    if len(shared.sources)!=1:return 'multiple_shared_sources'
    source=shared.sources[0]
    if source.kind!='boiler' or source.carrier!='gas':return 'non_gas_boiler_or_HP_CHP'
    if source.performance_basis!='net_calorific_value':return 'non_LHV_source_boundary'
    if source.boiler is not None or source.seasonal_heat_pump is not None:return 'detailed_boiler_or_heat_pump'
    if source.auxiliary_active_w or source.auxiliary_standby_w:return 'nonzero_source_auxiliary'
    if configuration.shared_constant_gas_evidence is None:return 'missing_current_shared_gas_evidence'
    return None


def document_reporting_review(configuration, actual_case=None, original_services=None,
        document_operands=None, formal=None, *, solar_system=None):
    """Reporting admission only; never a year/PDE/source-input hard block.

    The accepted bounded thermal G indicators remain distinct from the
    whole-TV §7 indicator. Missing source/formal inputs or any unsupported
    composition remains pending, without changing annual energy operands.
    """
    raw=configuration.model_dump(mode='json')if hasattr(configuration,'model_dump')else configuration
    enabled=((raw.get('hot_water')or{}).get('enabled')if isinstance(raw,dict)else None)
    # Only explicit False establishes not-applicable; malformed or missing
    # applicability cannot disable a document gate before typed validation.
    active=enabled is not False
    review=dict(id=DHW_REPORTING_ID,status='reporting_pending'if active else'not_applicable',
        reporting_pending=active,calculation_blocking=False,annual_input_blocking=False,
        blocking_for_complete_unsigned=active,normative_DHW_eta_verified=False,
        source_locator=DHW_REPORTING_SOURCE,reason=DHW_REPORTING_REASON if active else'TV není použita.',
        displayed_eta_status='diagnostic_unverified'if active else'not_applicable',
        annual_energy_values_modified=False,source_semantics_certified=False,can_issue=False)
    if not active:return review
    # Rebuild arithmetic from preserved native ports; no cached review or
    # client flag is an input. Missing formal fields preserve the old pending
    # boundary even when the physical source readout itself is sound.
    review.update(indicator_port_status='source_operands_missing',
        normative_G_interpretation_accepted=False,document_gate_override=False,
        whole_DHW_or_PENB_admitted=False,annual_calculation_calls=0)
    if type(enabled)is not bool:
        review.update(indicator_port_status='source_port_review_failed',
            indicator_port_failure='Aktuální příprava TV nemá výslovný platný booleovský stav služby.')
        return review
    try:
        from .penb_assessment_models import Assessment
        current=configuration if isinstance(configuration,Assessment)else Assessment.model_validate(raw)
        exclusion=_distinct_scope(current)
        if exclusion is not None:
            review.update(indicator_port_status='unsupported_reporting_scope',
                unsupported_reporting_scope=exclusion)
            return review
        if actual_case is not None and actual_case['systems'].get('CHP_annual_physical') is not None:
            review.update(indicator_port_status='unsupported_reporting_scope',
                unsupported_reporting_scope='cogeneration_composition')
            return review
        missing=[name for name,value in [('actual_case',actual_case),
            ('original_services',original_services),('document_operands',document_operands)] if value is None]
        if missing:
            review['missing_reporting_operands']=missing
            return review
        from . import penb_dhw_distinct_indicators,penb_dhw_equation33
        readout=penb_dhw_distinct_indicators.readout(current,actual_case,
            original_services,document_operands,equation33_evaluator=penb_dhw_equation33.evaluate,
            solar_system=solar_system)
        review.update(indicator_port_status='source_bound_arithmetic_verified_interpretation_pending',
            distinct_indicators=readout,
            formal_G_comparison_status='not_yet_compared',
            separate_Equation33_indicator=readout['equation33_whole_DHW_system_indicator'],
            separate_Equation33_not_formal_G_columns=True)
        q=readout['thermal_G']
        if any(type(q[name])not in(int,float)or not math.isfinite(q[name])or q[name]<=0
                for name in ('useful_tap_heat_kwh','generator_heat_outlet_kwh','generator_fuel_LHV_kwh')):
            review.update(indicator_port_status='unsupported_reporting_scope',
                unsupported_reporting_scope='zero_actual_TV_flow_or_heat')
            return review
        if formal is None:
            review['missing_reporting_operands']=['formal_G']
            return review
        comparison=verify_formal_G(formal,review)
        review.update(formal_G_comparison=comparison,formal_G_comparison_status=comparison['status'])
        if comparison['status']!='existing_G_thermal_columns_match_current_source_ports':return review
        try:source_scope=_source_scope_review()
        except (OSError,ValueError,KeyError,TypeError) as error:
            review.update(normative_scope_status='source_interpretation_evidence_failed',
                normative_scope_failure=str(error))
            return review
        review.update(status='verified_thermal_G_reporting_for_declared_scope',
            indicator_port_status='source_bound_arithmetic_and_formal_G_verified',
            reporting_pending=False,blocking_for_complete_unsigned=False,
            normative_DHW_eta_verified=True,normative_G_interpretation_accepted=True,
            displayed_eta_status='source_bound_normative_thermal_G_verified',
            normative_source_scope=source_scope,
            reason='Aktuální původní TV vstupy a šest údajů tabulky G souhlasí s přijatým úzkým tepelným rozsahem; celkový ukazatel podle rovnice33 zůstává oddělený.',
            admission_scope='Thermal G generation and distribution/storage fields only; not whole-TV energy methods or PENB.')
    except (ValueError,TypeError,KeyError,AttributeError,IndexError) as error:
        review.update(indicator_port_status='source_port_review_failed',
            indicator_port_failure=str(error))
    return review


def verify_formal_G(formal,review):
    """Compare the existing mapper's G fields; never replace them or use flags."""
    if review.get('indicator_port_status')not in {'source_bound_arithmetic_verified_interpretation_pending',
            'source_bound_arithmetic_and_formal_G_verified'}:
        return dict(status='not_compared',reason=review.get('indicator_port_status','not_applicable'),
            normative_G_interpretation_accepted=False)
    readout=review['distinct_indicators'];expected=readout['thermal_G'];g=formal['G']
    rows=[row for row in g['services'] if row.get('service')=='dhw']
    if len(rows)!=1 or g.get('dhw_systems'):
        raise ValueError('Ověřený souhrnný TV reporting vyžaduje právě jeden skutečný řádek G bez složené soustavy.')
    row=rows[0]
    if row['id']!=readout['source_id']:
        raise ValueError('Řádek G TV neodpovídá právě ověřenému fyzickému zdroji.')
    checked={}
    for name,found,wanted in [
            ('generation_factor',row.get('generation_factor'),expected['generation_factor']),
            ('distribution_storage_efficiency',row.get('distribution_storage_efficiency'),expected['distribution_storage_efficiency']),
            ('generator_input_kwh',row.get('generator_input_kwh'),expected['generator_fuel_LHV_kwh']),
            ('useful_need_kwh',row.get('useful_need_kwh'),expected['useful_tap_heat_kwh']),
            ('dhw_volume_m3',g.get('dhw_volume_m3'),expected['volume_m3']),
            ('dhw_useful_kwh',g.get('dhw_useful_kwh'),expected['useful_tap_heat_kwh'])]:
        if type(found)not in(int,float)or type(wanted)not in(int,float)or not math.isfinite(found)or not math.isfinite(wanted)or not math.isclose(found,wanted,rel_tol=2e-11,abs_tol=2e-9):
            raise ValueError('Vykázaný G TV údaj nesouhlasí s aktuální oddělenou tepelnou hranicí: '+name)
        checked[name]=found
    return dict(status='existing_G_thermal_columns_match_current_source_ports',
        checked_values=checked,source_id=readout['source_id'],
        bindings=deepcopy(readout['bindings']),Equation33_not_substituted=True,
        normative_G_interpretation_accepted=False,document_gate_override=False)


def annotate_reporting_formal(formal,review):
    result=deepcopy(formal)
    if not review['reporting_pending']:
        if review.get('normative_DHW_eta_verified')is True:
            g=result.setdefault('G',{});g[DHW_REPORTING_ID]=False
            for row in g.get('services',[]):
                if row.get('service')=='dhw':
                    row['eta_reporting_status']='normative_thermal_G_verified_for_declared_scope'
                    row['normative_DHW_eta_verified']=True
        return result
    g=result.setdefault('G',{});g[DHW_REPORTING_ID]=True
    for row in g.get('services',[]):
        if row.get('service')=='dhw':
            row['eta_reporting_status']='diagnostic_normative_definition_unverified'
            row['normative_DHW_eta_verified']=False
    for system in g.get('dhw_systems',{}).values():
        system['eta_reporting_status']='heat_only_diagnostic_not_verified_normative_eta'
        system['normative_DHW_eta_verified']=False
    return result


def reporting_document_blockers(missing):
    """Preserve all document issues; name the new reporting admission once."""
    result=[]
    for row in missing:
        if row.get('path',row.get('field'))==DHW_REPORTING_ID:
            result.append(dict(id=DHW_REPORTING_ID,scope='document',reason=row['reason'],
                calculation_blocking=False,reporting_pending=True,source_locator=DHW_REPORTING_SOURCE))
        else:result.append(dict(id='document.'+str(row.get('field',row.get('id','missing'))),scope='document',reason=row.get('reason',str(row))))
    return result
