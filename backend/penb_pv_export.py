"""Selected current Czech PV-grid-export benefit, without electrical storage.

This is an explicit optional claim only for the modelled physical public-grid
flow of one building. It waives the separate onsite non-EPB-use benefit.
The original gross service/carrier book remains separate: a grid credit is
not negative delivered electricity assigned to an invented end use.
"""
from copy import deepcopy
import hashlib
import math
from pathlib import Path
from typing import Literal

from .models import Model
from .penb_normative import Basis, CZ_NREN
from . import penb_pv_accounting

METHOD = 'CZ264-2024-hourly-PV-grid-export-only-benefit'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE_REVIEW = dict(reviewed_on='2026-10-28',
    official_current_url='https://e-sbirka.gov.cz/sb/2020/264/2024-09-01',
    effective_from='2024-09-01',official_status='AKTUALNI',
    statutory_locators=['§5(2)(b)','§5(3)','§5(4)','Annex3'],
    official_metadata_sha256='4bb05315ea38dfec5fcb6461b9cd41f2346b239fc53f4a7446ddc2796459be5a',
    official_selected_source_sha256='234a35cca365c18614ffe22039066a81cd2a1743825ceebd7545de595a88b08e',
    independent_predeclared_review_sha256='8039a27679e0baa068dc1e3c6ee277ace0b6bbacd535865068eb09dcf68ef094',
    supplied_standard='ČSN EN ISO52000-1:2018 + Opr.1:2023',
    supplied_standard_sha256='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e',
    supplied_correction_sha256='4850f58e149f944119b6670da30e6ebb5bfe27436502ee241b6c5940cad6d90c',
    standard_locators=['§11.6.2 equations19–38','AnnexE E13/E14'],
    selected_route='Full benefit for actual hourly public-grid export only; no onsite nonEPB substitution claim.',
    factors=dict(PV_resource_step_A=0.,substituted_grid_step_B=2.1,
        selected_flow_k_exp=1.,exported_electricity_nonrenewable_factor=-2.1),
    k_exp_represents_selected_flow_not_national_default=True,
    old_double_delivered_cap_not_current_electricity_rule=True,
    annual_import_export_netting_not_used=True,
    zero_floor_not_invented=True,
    implementation_interpretation_not_ministry_approval=True,
    storage_loss_allocation_or_campus_method_accepted=False)


class GridExportEvidence(Model):
    """Source facts about the actual producer and connection, never a PASS."""
    source_basis: Basis
    grid_connection_basis: Basis
    production_location: Literal['on_assessed_building','inside_assessed_system_boundary']
    producer_allocation: Literal['only_assessed_building']
    connection: Literal['surplus_to_public_grid']
    surplus_handling: Literal['all_unconsumed_net_AC_production_exported_to_grid']
    non_epb_local_benefit: Literal['not_claimed']


class Request(Model):
    method: Literal['CZ264-2024-hourly-PV-grid-export-only-benefit']
    assessment_role: Literal['actual']
    benefit_selection: Literal['claim_actual_grid_export_only','waive_optional_grid_export_benefit']
    physical: penb_pv_accounting.Request
    evidence: GridExportEvidence


def _sum(values):
    try:
        value = math.fsum(values)
    except OverflowError as error:
        raise ValueError('Zápočet přetoku překročil konečný číselný rozsah.') from error
    if not math.isfinite(value):
        raise ValueError('Zápočet přetoku není konečný.')
    return value


def calculate(request: Request):
    c = Request.model_validate(request.model_dump(mode='python') if isinstance(request,Request) else request)
    base = penb_pv_accounting.calculate(c.physical)
    if c.benefit_selection == 'waive_optional_grid_export_benefit':
        return base
    # Fixed reviewed current factors, not client values or fitted coefficients.
    if CZ_NREN['electricity'] != 2.1 or CZ_NREN['onsite_solar'] != 0.:
        raise ValueError('Faktory energie změnily ověřený zdrojový kontrakt zápočtu přetoku.')
    n = base['intervals']
    exports = base['series']['grid_export_kwh']
    credit = [value*2.1 for value in exports]
    net = [gross-value for gross,value in zip(base['series']['nonrenewable_primary_kwh'],credit)]
    if not all(math.isfinite(value) for values in [credit,net] for value in values):
        raise ValueError('Hodinový zápočet přetoku překročil konečný číselný rozsah.')
    result = deepcopy(base)
    result['method'] = METHOD
    result['gross_before_grid_export_benefit'] = base
    result['series']['nonrenewable_primary_before_grid_export_benefit_kwh'] = list(base['series']['nonrenewable_primary_kwh'])
    result['series']['grid_export_benefit_kwh'] = credit
    result['series']['export_benefit_kwh'] = credit
    result['series']['nonrenewable_primary_kwh'] = net
    result['period_totals'] = {key:_sum(values) for key,values in result['series'].items()}
    result['annual'] = result['period_totals'] if n == 8760 else None
    if n == 8760:
        from .penb_hourly import MONTH_HOURS
        monthly=[];start=0
        for month,length in enumerate(MONTH_HOURS,1):
            end=start+length
            monthly.append(dict(month=month,**{key:_sum(values[start:end])
                for key,values in result['series'].items()}))
            start=end
        result['monthly']=monthly
    services = set(c.physical.epb_electricity_kwh)
    services.update(use for row in c.physical.other_carriers_kwh.values() for use in row)
    gross_by_service = {}
    for use in sorted(services):
        electricity=_sum(base['service_grid_kwh'].get(use,[0.]*n))*2.1
        other = [_sum(row.get(use,[0.]*n))*CZ_NREN[carrier]
                 for carrier,row in c.physical.other_carriers_kwh.items()]
        gross_by_service[use]=_sum([electricity,*other])
    result.update(primary_export_benefit_applied=True,
        grid_export_benefit_kwh=_sum(credit),
        grid_export_benefit_ledger=dict(source_flow='physical_hourly_grid_export_kwh',
            gross_EPB_service_or_carrier_ledgers_not_modified=True,
            source_step_A_factor=0.,substituted_step_B_factor=2.1,
            selected_flow_k_exp=1.,signed_export_factor=-2.1,
            benefit_selection=c.benefit_selection,
            onsite_non_epb_benefit_kwh=0.,assessment_export_not_renamed_as_grid_export=True),
        gross_primary_by_end_use_kwh=gross_by_service,
        gross_primary_service_book_is_before_export_benefit=True,
        net_primary_service_allocation_performed=False,
        net_primary_service_allocation_source='ISO52000 AnnexE E13/E14 must be applied separately when publishing net service indicators; EweA=0 has no invented divisor.',
        energy_export_is_not_negative_delivered_service_electricity=True,
        delivered_energy_unchanged_by_optional_export_benefit=True,
        onsite_non_epb_optional_benefit_claimed=False,
        negative_aggregate_primary_result_not_clamped=True,
        no_historical_double_delivered_cap_applied=True,
        production_resource_counted_once=True,
        k_exp_is_selected_flow_equivalence_not_national_default=True,
        electrical_or_thermal_storage_method_accepted=False,
        reference_inherits_actual_export_benefit=False,
        source_review=SOURCE_REVIEW,
        evidence=c.evidence.model_dump(mode='json'),
        building_source_authenticity_or_whole_method_acceptance=False,
        selected_grid_export_route_source_reviewed=True,
        calculation_is_not_legal_policy_acceptance=True,
        calculation_is_not_complete_building_acceptance=True,
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        implementation_sha256=IMPLEMENTATION_SHA256,can_issue=False)
    return result


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),evidence=GridExportEvidence.model_json_schema(),
        source_review=SOURCE_REVIEW,
        explicit_optional_grid_benefit_selection=True,waiver_preserves_old_output_exactly=True,
        other_onsite_non_EPB_use_benefit=False,PV_storage_supported=False,
        reference_PV_and_credit_must_be_zero=True,source_property_facts_not_approval_flags=True,
        gross_service_ledger_preserved_and_credit_separate=True,
        independent_current_building_result_review_required=True,whole_PENB_accepted=False,can_issue=False)
