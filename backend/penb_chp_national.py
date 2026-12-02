"""Explicit Czech CHP service index and ISO resource account, kept separate.

The physical terminal balance is not the Czech delivered service index.
Fuel is LHV and is counted once in the primary-resource account. An explicit
ISO52000 heat/electric allocation criterion is required; no aW default is
inferred from a vendor total and CHP electricity is never free PV.
"""
from __future__ import annotations

from typing import Annotated,Literal
import hashlib,math,sys
from pathlib import Path

from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis,CZ_NREN
from . import penb_chp_annual as physical,penb_iso52000

METHOD='CZ264-2024-CHP-two-ledger-source-aware-1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Share=Annotated[float,Field(strict=True,ge=0,le=1,allow_inf_nan=False)]
Shares=Share|Annotated[list[Share],Field(min_length=8760,max_length=8760)]


class CHPExportEvidence(Model):
    source_basis: Basis
    grid_connection_basis: Basis
    production_location: Literal['on_assessed_building','inside_assessed_system_boundary']
    producer_allocation: Literal['only_assessed_building']
    connection: Literal['surplus_to_public_grid']
    surplus_handling: Literal['all_unconsumed_net_CHP_production_exported_to_grid']
    non_epb_local_benefit: Literal['not_claimed']


class NationalPolicy(Model):
    method: Literal['CZ264-2024-CHP-two-ledger-source-aware-1']
    source_basis: Basis
    assessment_role: physical.Role
    allocation_criterion: str=Field(min_length=10,max_length=2000)
    allocation_basis: Basis
    # ISO52000 equations4–7 require the SAME source-defined allocation for
    # heat and electricity. Both operands are visible; there is no default.
    a_W: Shares
    a_Q: Shares
    factor_source_basis: Basis
    fuel_carrier: str=Field(min_length=1,max_length=100)
    fuel_carrier_basis: Basis
    source_ledger_boundary: Literal['excludes_this_CHP_fuel_before_any_local_electricity_allocation']
    national_delivered_rule: Literal['gross_EPB_electric_service_plus_CHP_fuel_minus_excluded_production_resources']
    fuel_export_exclusion: Literal['allocated_resources_for_grid_and_nonEPB_energy_outside_EPB_boundary_CZ4_9']
    non_epb_boundary_basis: Basis
    zero_output_reference_heat_weights: dict[physical.HeatUse,Annotated[float,Field(strict=True,gt=0,allow_inf_nan=False)]] | None=None
    zero_output_reference_heat_basis: Basis | None=None
    generator_auxiliary_boundary: Literal['NET_production_internal_aux_already_counted_only_terminal_deficit_is_external',
        'gross_product_with_external_auxiliary_service_consumption']
    export_benefit_selection: Literal['claim_actual_grid_export_only','waive_optional_grid_export_benefit']
    export_evidence: CHPExportEvidence | None=None

    @model_validator(mode='after')
    def selected(self):
        if self.fuel_carrier not in CZ_NREN or self.fuel_carrier in {'electricity','onsite_solar','onsite_solar_thermal','ambient','waste_heat_onsite','waste_heat_offsite'}:
            raise ValueError('CHP fuel must select an actual declared current Czech fuel carrier.')
        if self.export_benefit_selection=='claim_actual_grid_export_only' and self.export_evidence is None:
            raise ValueError('CHP grid benefit needs its own physical producer/connection evidence, not PV evidence.')
        if (self.zero_output_reference_heat_weights is None)!=(self.zero_output_reference_heat_basis is None):
            raise ValueError('Zero-output source allocation needs both explicit reference heat weights and their source.')
        aw=self.a_W if isinstance(self.a_W,list) else [self.a_W]*8760
        aq=self.a_Q if isinstance(self.a_Q,list) else [self.a_Q]*8760
        for w,q in zip(aw,aq):
            if abs(math.fsum([w,q])-1.)>64*sys.float_info.epsilon:
                raise ValueError('Explicit CHP heat/electric allocation fractions must sum to one in each hour.')
        return self


ORDER=['heating','cooling','ventilation','humidity','dhw','lighting','auxiliary']
SOURCE_REVIEW=dict(standard='ČSN ENISO52000-1:2018 + Opr1:2023',
    standard_sha256='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e',
    locators=['9.6.6.2.3 equations4–7','9.6.6.2.4 equations8–16','11.6.3 equations39–40',
        'AnnexE.2 E3–E7, E12–E14'],
    decree='264/2020 effective222/2024',decree_url='https://e-sbirka.gov.cz/sb/2020/264/2024-09-01',
    decree_locators=['§2(h) LHV','§4(1)–(9)','§5(1)–(4)','Annex3'],
    gas_factor=1.,electricity_factor=2.1,
    allocation_fraction_is_explicit_assessment_criterion_not_automatic_national_default=True,
    delivered_index_derivation=['CZ264 §4(1)–(8): six service consumption indices and their auxiliaries',
        'CZ264 §4(9a): exclude resources for production outside the EPB assessment',
        'CZ264 §5(1), §5(2)(b)(1): own electricity substitution benefit applies to primary energy'],
    source_review_is_not_ministry_approval=True)


def _matrix(raw,label):
    if not isinstance(raw,dict) or 'electricity' not in raw:
        raise ValueError(label+' must include the explicit pre-allocation electrical service book.')
    rows={}
    for carrier,uses in raw.items():
        if carrier not in CZ_NREN or not isinstance(uses,dict) or set(uses)-set(ORDER):
            raise ValueError(label+' contains an unknown Czech carrier or service.')
        if not physical.USES<=set(uses):raise ValueError(label+' must retain all six explicit service rows.')
        rows[carrier]={u:physical._vector(uses[u],label+'/'+carrier+'/'+u) if u in uses else [0.]*8760 for u in ORDER}
        if any(rows[carrier]['auxiliary']):raise ValueError('Auxiliaries must belong to the actual served purpose, not an unassigned seventh index.')
        if carrier=='onsite_solar' and any(v for row in rows[carrier].values() for v in row):
            raise ValueError('The source book is BEFORE local-electricity allocation; already allocated PV cannot be passed as CHP.')
    return rows


def _current_physical(result,role):
    if not isinstance(result,dict) or result.get('method')!=physical.METHOD or result.get('implementation_sha256')!=physical.IMPLEMENTATION_SHA256:
        raise ValueError('National CHP needs the current annual physical-source implementation result.')
    if result.get('role')!=role:raise ValueError('National CHP must preserve the actual/reference role of its own physical book.')
    if result.get('delivered_fuel_energy_basis')!='net_calorific_value':raise ValueError('National fuel must already be converted exactly once to LHV.')
    boundary=result.get('electrical_output_boundary')
    if boundary not in {'gross_product_output_with_separate_auxiliary','net_product_output_active_aux_already_included'}:
        raise ValueError('Missing or unknown actual CHP electrical product boundary.')
    is_gross=boundary=='gross_product_output_with_separate_auxiliary'
    s=result.get('series');hours=result.get('hourly')
    if not isinstance(s,dict) or not isinstance(hours,list) or len(hours)!=8760:
        raise ValueError('National CHP requires the complete physical8760-hour result.')
    required=['fuel_input_source_basis_kwh','fuel_input_lhv_kwh','useful_heat_output_kwh',
        'gross_or_NET_product_electricity_kwh','external_generator_auxiliary_kwh','usable_NET_electricity_kwh',
        'generator_auxiliary_grid_input_kwh','EPB_self_use_kwh','non_EPB_self_use_kwh','physical_grid_export_kwh',
        'EPB_grid_input_kwh','non_EPB_grid_input_kwh','total_grid_input_kwh','source_generation_loss_kwh']
    for key in required:
        if key not in s:raise ValueError('Missing physical CHP port '+key)
        physical._vector(s[key],key)
    expected_total=math.fsum(s['gross_or_NET_product_electricity_kwh'])
    populated='gross_electric_output_kwh' if is_gross else 'net_product_electric_output_kwh'
    empty='net_product_electric_output_kwh' if is_gross else 'gross_electric_output_kwh'
    if result.get(empty) is not None:raise ValueError('CHP product boundary must not fabricate the unknown gross or NET quantity.')
    physical._close(result.get(populated),expected_total,'CHP retained annual product boundary')
    heat=result.get('CHP_heat_by_service_kwh');backup=result.get('backup_heat_by_service_kwh')
    own=result.get('CHP_electricity_by_service_kwh');grid=result.get('residual_EPBelectric_by_service_kwh')
    if not isinstance(heat,dict) or not heat or set(heat)-{'heating','dhw','humidity'} or set(heat)!=set(backup or {}):
        raise ValueError('CHP heat/backup service inventories do not match.')
    if not isinstance(own,dict) or not isinstance(grid,dict) or set(own)!=physical.USES or set(grid)!=physical.USES:
        raise ValueError('CHP electrical service inventory must contain all six current services.')
    for mapping in (heat,backup,own,grid):
        for key,values in mapping.items():physical._vector(values,'Physical service/'+key)
    gross={u:[a+b for a,b in zip(own[u],grid[u])] for u in physical.USES}
    requested={u:[a+b for a,b in zip(heat[u],backup[u])] for u in heat}
    other=[a+b for a,b in zip(s['non_EPB_self_use_kwh'],s['non_EPB_grid_input_kwh'])]
    ports=dict(generator_heat_by_service=requested,electrical_load_by_service=gross,non_epb_load_kwh=other)
    original=result.get('current_downstream_ports')
    if not isinstance(original,dict) or set(original)!=set(ports) or physical.digest(original)!=result.get('current_downstream_ports_sha256'):
        raise ValueError('Physical CHP downstream input-book digest has changed.')
    for key in ['generator_heat_by_service','electrical_load_by_service']:
        if not isinstance(original[key],dict) or set(original[key])!=set(ports[key]):
            raise ValueError('Physical CHP original downstream source inventory has changed.')
        for use in ports[key]:
            vector=physical._vector(original[key][use],'Original downstream/'+key+'/'+use)
            for a,b in zip(vector,ports[key][use]):physical._close(a,b,'Original current CHP downstream/'+use)
    for a,b in zip(physical._vector(original['non_epb_load_kwh'],'Original nonEPB load'),other):
        physical._close(a,b,'Original CHP nonEPB load')
    conversion=result.get('fuel_conversion')
    if not isinstance(conversion,dict) or conversion.get('output_basis')!='net_calorific_value' or conversion.get('input_basis')!=result.get('original_fuel_energy_basis'):
        raise ValueError('Physical CHP lost its explicit original-to-LHV conversion boundary.')
    if conversion['input_basis']=='net_calorific_value':
        if conversion.get('fuel_hhv_lhv_ratio') is not None:raise ValueError('Already-LHV CHP fuel must not be converted twice.')
        expected_factor=1.
    elif conversion['input_basis']=='gross_calorific_value':
        ratio=physical._number(conversion.get('fuel_hhv_lhv_ratio'),'CHP original HHV/LHV ratio')
        if not 1<=ratio<=1.5:raise ValueError('Invalid sourced CHP HHV/LHV ratio.')
        expected_factor=1/ratio
    else:raise ValueError('Unknown original CHP fuel basis.')
    physical._close(conversion.get('conversion_factor'),expected_factor,'CHP one-time fuel conversion factor')
    for i,hour in enumerate(hours):
        if not isinstance(hour,dict) or hour.get('hour_of_year')!=i+1 or type(hour.get('hour_of_year')) is not int:
            raise ValueError('National CHP clock contains missing/repeated/misidentified hours.')
        for key in required:physical._close(hour.get(key),s[key][i],'Current physical CHP '+key)
        for key in required:
            physical._close(result['annual'].get(key),math.fsum(s[key]),'Annual physical CHP '+key) if i==0 else None
        q,e,loss,f=[s[k][i] for k in ['useful_heat_output_kwh','gross_or_NET_product_electricity_kwh','source_generation_loss_kwh','fuel_input_source_basis_kwh']]
        if hour.get(empty) is not None:raise ValueError('CHP hourly product boundary fabricated an unavailable gross/NET quantity.')
        physical._close(hour.get(populated),e,'CHP retained hourly product boundary')
        physical._close(f,math.fsum([q,e,loss]),'CHP fuel/product/loss balance')
        physical._close(s['fuel_input_lhv_kwh'][i],f*expected_factor,'CHP source/LHV fuel boundary')
        net=s['usable_NET_electricity_kwh'][i];deficit=s['generator_auxiliary_grid_input_kwh'][i]
        physical._close(e-s['external_generator_auxiliary_kwh'][i],net-deficit,'CHP NET product and external auxiliary boundary')
        physical._close(net,math.fsum([s['EPB_self_use_kwh'][i],s['non_EPB_self_use_kwh'][i],s['physical_grid_export_kwh'][i]]),'CHP source electricity destinations')
        physical._close(q,math.fsum(v[i] for v in heat.values()),'CHP allocated heat outputs')
        physical._close(s['EPB_self_use_kwh'][i],math.fsum(v[i] for v in own.values()),'CHP own-use service sum')
        physical._close(s['EPB_grid_input_kwh'][i],math.fsum(v[i] for v in grid.values()),'CHP EPB grid-service sum')
        physical._close(s['total_grid_input_kwh'][i],math.fsum([s['EPB_grid_input_kwh'][i],s['non_EPB_grid_input_kwh'][i],deficit]),'CHP physical total grid input')
    # Consume the retained source operands, not a potentially one-ULP-different
    # value reconstructed by adding self-use to the residual subtraction.
    return s,heat,{u:list(original['electrical_load_by_service'][u]) for u in physical.USES}


def calculate_national(policy:NationalPolicy|dict,*,chp_result:dict,other_carriers_before_CHP_PV:dict):
    """Compute two source-aware service/resource books without annual netting.

    ``other_carriers_before_CHP_PV`` is the present EPB service input book:
    electricity is gross service consumption, other fuels EXCLUDE this CHP.
    Heat-generator resource allocation is proportional to useful heat outputs
    (E3/E4), with explicit reference weights if output is zero (E6/E7).
    E12 weights the shared electric mix for all services; physical dispatch
    priorities are retained only in the separate physical book. E13/E14 is
    applied to ANNUAL service totals, never by inventing a zero divisor.
    """
    c=NationalPolicy.model_validate(policy.model_dump(mode='python') if isinstance(policy,NationalPolicy) else policy)
    s,heat,gross_el=_current_physical(chp_result,c.assessment_role)
    gross_product=chp_result.get('electrical_output_boundary')=='gross_product_output_with_separate_auxiliary'
    expected_aux=('gross_product_with_external_auxiliary_service_consumption' if gross_product else
        'NET_production_internal_aux_already_counted_only_terminal_deficit_is_external')
    if c.generator_auxiliary_boundary!=expected_aux:
        raise ValueError('National auxiliary index boundary does not match the actual GROSS/separate or NET/included product data.')
    if chp_result.get('declared_fuel_carrier')!=c.fuel_carrier:
        raise ValueError('Physical and national CHP fuel carriers differ.')
    code=chp_result.get('source_fuel_code')
    compatible={'NG':{'gas'},'OI':{'fuel_oil'},'BM':{'wood','pellets'}}
    if code not in compatible or c.fuel_carrier not in compatible[code]:
        raise ValueError('No current source-reviewed code-to-Czech-carrier mapping for this CHP fuel; no guessed green or generic factor.')
    if CZ_NREN['gas']!=1. or CZ_NREN['electricity']!=2.1:
        raise ValueError('Current Czech factor table changed; re-review this national CHP operator.')
    before=_matrix(other_carriers_before_CHP_PV,'Current pre-CHP/PV service book')
    for use in physical.USES:
        for a,b in zip(before['electricity'][use],gross_el[use]):physical._close(a,b,'Gross EPB electrical input vs current CHP source book')
    weights=c.zero_output_reference_heat_weights
    if weights is not None and set(weights)!=set(heat):raise ValueError('Reference heat weights must cover exactly this CHP thermal-service inventory.')
    aw=c.a_W if isinstance(c.a_W,list) else [c.a_W]*8760
    aq=c.a_Q if isinstance(c.a_Q,list) else [c.a_Q]*8760
    carriers=set(before)|{c.fuel_carrier,'electricity'}
    for carrier in carriers:
        if carrier not in before:before[carrier]={u:[0.]*8760 for u in ORDER}
    delivered={k:{u:[0.]*8760 for u in ORDER} for k in sorted(carriers)}
    primary={k:{u:[0.]*8760 for u in ORDER} for k in sorted(carriers)}
    physical_import={k:[0.]*8760 for k in sorted(carriers) if k not in {'ambient','onsite_solar','onsite_solar_thermal','waste_heat_onsite'}}
    fields=['national_delivered_kwh','physical_boundary_import_kwh','unique_primary_resource_input_kwh',
        'primary_step_A_kwh','nonrenewable_primary_kwh','excluded_CHP_fuel_lhv_kwh',
        'CHP_non_EPB_resource_credit_kwh','CHP_grid_step_A_credit_kwh','CHP_grid_step_B_increment_kwh',
        'CHP_final_grid_export_credit_kwh','retained_CHP_fuel_lhv_kwh',
        'weighted_service_delivered_before_own_electricity_benefit_kwh',
        'CHP_own_EPB_electricity_primary_benefit_kwh',
        'CHP_own_producer_auxiliary_primary_benefit_kwh',
        'primary_step_A_from_weighted_service_index_kwh']
    series={k:[] for k in fields};mix_factors=[];source_factors=[];hourly=[]
    fuel_factor=CZ_NREN[c.fuel_carrier];grid_factor=CZ_NREN['electricity']
    k_exp=1. if c.export_benefit_selection=='claim_actual_grid_export_only' else 0.
    for i in range(8760):
        fuel=s['fuel_input_lhv_kwh'][i];produced=s['usable_NET_electricity_kwh'][i]
        used=s['EPB_self_use_kwh'][i];non_epb=s['non_EPB_self_use_kwh'][i];export=s['physical_grid_export_kwh'][i]
        aux_grid=s['generator_auxiliary_grid_input_kwh'][i];epb_grid=s['EPB_grid_input_kwh'][i]
        indexed_aux=s['external_generator_auxiliary_kwh'][i] if gross_product else aux_grid
        qtotal=math.fsum(v[i] for v in heat.values())
        if qtotal:
            heat_weights={u:v[i]/qtotal for u,v in heat.items()}
        elif fuel or indexed_aux or aux_grid:
            if weights is None:raise ValueError('Positive standby fuel/auxiliary with zero useful output needs sourced AnnexE6/E7 reference heat weights.')
            denominator=math.fsum(weights.values());heat_weights={u:v/denominator for u,v in weights.items()}
        else:heat_weights={u:0. for u in heat}
        weighted_el_resource=fuel*fuel_factor*aw[i]
        if produced==0 and weighted_el_resource:
            raise ValueError('Positive source resources cannot be allocated to zero CHP electrical output; no invented StepA divisor.')
        fA=weighted_el_resource/produced if produced else None
        unweighted_electric_resource=fuel*aw[i]
        # 1-own_fraction preserves exact all-export unity while retaining the
        # separately verified physical nonEPB/grid flows; no annual netting.
        # A physical bus with exact zero outside destinations uses all NET
        # production for EPB. Its six floating allocations can sum one ULP
        # above the source operand. This exact boundary branch does not
        # clip a positive export or a genuine capacity/resource deficit.
        all_NET_production_for_EPB=produced>0 and non_epb==0. and export==0.
        own_fraction=1. if all_NET_production_for_EPB else used/produced if produced else 0.
        non_fraction=non_epb/produced if produced else 0.
        grid_fraction=export/produced if produced else 0.
        if any(not 0<=f<=1 for f in [own_fraction,non_fraction,grid_fraction]):
            raise ValueError('CHP source destinations exceed its same-hour usable NET production.')
        physical._close(own_fraction+non_fraction+grid_fraction,1. if produced else 0.,'CHP same-hour destination fractions')
        excluded=unweighted_electric_resource*(1-own_fraction) if produced else 0.
        retained=fuel-excluded
        physical._close(excluded,unweighted_electric_resource*(non_fraction+grid_fraction),'Excluded CHP production resources')
        if retained<0:raise ValueError('Excluded production resources exceed the actual CHP fuel input.')
        non_credit=weighted_el_resource*non_fraction
        grid_A=weighted_el_resource*grid_fraction
        grid_increment=k_exp*(grid_factor*export-grid_A)
        final_grid_credit=grid_A+grid_increment
        total_el=math.fsum(gross_el[u][i] for u in physical.USES)
        mix_numerator=math.fsum([weighted_el_resource*own_fraction,epb_grid*grid_factor])
        mix=mix_numerator/total_el if total_el else None
        if total_el==0 and mix_numerator:raise ValueError('Nonzero electric source cost has no EPB electric consumption to receive it.')
        raw_other_primary=0.
        for carrier in carriers:
            for use in ORDER:
                value=before[carrier][use][i]
                delivered[carrier][use][i]=value
                if carrier!='electricity':
                    weighted=value*CZ_NREN[carrier];primary[carrier][use][i]=weighted;raw_other_primary+=weighted
                if carrier in physical_import and carrier!='electricity':physical_import[carrier][i]+=value
        for use in heat:
            share=heat_weights[use]
            delivered[c.fuel_carrier][use][i]+=retained*share
            delivered['electricity'][use][i]+=indexed_aux*share
            primary[c.fuel_carrier][use][i]+=fuel*fuel_factor*aq[i]*share
            primary['electricity'][use][i]+=aux_grid*grid_factor*share
        for use in physical.USES:
            fraction=gross_el[use][i]/total_el if total_el else 0.
            primary[c.fuel_carrier][use][i]+=weighted_el_resource*own_fraction*fraction
            primary['electricity'][use][i]+=epb_grid*grid_factor*fraction
        physical_import[c.fuel_carrier][i]+=fuel
        physical_import['electricity'][i]=s['total_grid_input_kwh'][i]
        resource=math.fsum([raw_other_primary,fuel*fuel_factor,(epb_grid+aux_grid)*grid_factor])
        step_A=resource-non_credit-grid_A
        step_B=resource-non_credit-final_grid_credit
        matrix_A=math.fsum(primary[k][u][i] for k in primary for u in ORDER)
        physical._close(step_A,matrix_A,'National CHP AnnexE StepA service/source matrix')
        # Additive proof of the existing six-service index, not a switch
        # to a physical meter index. §5 subtracts own electricity after §4
        # forms gross service consumption. GROSS separate producer aux
        # receives this benefit only to the extent internally supplied;
        # NET package data already include internal active auxiliaries.
        weighted_delivered=math.fsum(delivered[k][u][i]*CZ_NREN[k] for k in delivered for u in ORDER)
        own_electric_benefit=used*grid_factor
        own_producer_aux=indexed_aux-aux_grid
        if own_producer_aux<0:raise ValueError('Imported CHP auxiliary cannot exceed its indexed external auxiliary.')
        own_auxiliary_benefit=own_producer_aux*grid_factor
        primary_from_service_index=math.fsum([weighted_delivered,-own_electric_benefit,-own_auxiliary_benefit])
        physical._close(primary_from_service_index,step_A,'CZ §4/§5 service index and source-aware StepA equivalence')
        values=dict(national_delivered_kwh=math.fsum(delivered[k][u][i] for k in delivered for u in ORDER),
            physical_boundary_import_kwh=math.fsum(v[i] for v in physical_import.values()),
            unique_primary_resource_input_kwh=resource,primary_step_A_kwh=step_A,
            nonrenewable_primary_kwh=step_B,excluded_CHP_fuel_lhv_kwh=excluded,
            CHP_non_EPB_resource_credit_kwh=non_credit,CHP_grid_step_A_credit_kwh=grid_A,
            CHP_grid_step_B_increment_kwh=grid_increment,CHP_final_grid_export_credit_kwh=final_grid_credit,
            retained_CHP_fuel_lhv_kwh=retained,
            weighted_service_delivered_before_own_electricity_benefit_kwh=weighted_delivered,
            CHP_own_EPB_electricity_primary_benefit_kwh=own_electric_benefit,
            CHP_own_producer_auxiliary_primary_benefit_kwh=own_auxiliary_benefit,
            primary_step_A_from_weighted_service_index_kwh=primary_from_service_index)
        if any(not math.isfinite(v) for v in values.values()):raise ValueError('National CHP balance exceeded finite arithmetic.')
        for key in fields:series[key].append(values[key])
        mix_factors.append(mix);source_factors.append(fA)
        hourly.append(dict(hour_of_year=i+1,**values,CHP_electricity_resource_factor_step_A=fA,
            shared_EPB_electricity_mix_factor=mix,heat_allocation_fraction=aq[i],electric_allocation_fraction=aw[i]))
    annual={k:math.fsum(v) for k,v in series.items()}
    delivered_annual={k:{u:math.fsum(v) for u,v in row.items()} for k,row in delivered.items()}
    primary_A_annual={k:{u:math.fsum(v) for u,v in row.items()} for k,row in primary.items()}
    # Existing generic AnnexE annual arithmetic is reused unchanged. It
    # does not label CHP as PV; it scales the given source matrix only.
    from .penb_pv_export_project import net_annual_service_book
    net_book=net_annual_service_book(primary_A_annual,annual['nonrenewable_primary_kwh'])
    totals_by_carrier={k:math.fsum(row.values()) for k,row in delivered_annual.items()}
    total_by_use={u:math.fsum(row[u] for row in delivered_annual.values()) for u in ORDER}
    return dict(method=METHOD,role=c.assessment_role,implementation_sha256=IMPLEMENTATION_SHA256,
        policy_sha256=physical.digest(c.model_dump(mode='json')),physical_result_sha256=physical.digest(chp_result),
        pre_allocation_service_ledger_sha256=physical.digest(other_carriers_before_CHP_PV),
        policy=c.model_dump(mode='json'),source_review=SOURCE_REVIEW,
        annual=annual,series=series,hourly=hourly,
        annual_delivered_kwh=annual['national_delivered_kwh'],annual_nonrenewable_primary_kwh=annual['nonrenewable_primary_kwh'],
        carrier_end_uses_kwh=delivered_annual,carriers=totals_by_carrier,end_uses=total_by_use,
        delivered_carrier_end_use_series_kwh=delivered,
        primary_step_A_carrier_end_use_series_kwh=primary,primary_carrier_end_uses_kwh=primary_A_annual,
        net_primary_carrier_end_uses_kwh=net_book,
        physical_carrier_import_series_kwh=physical_import,
        annual_physical_carrier_import_kwh={k:math.fsum(v) for k,v in physical_import.items()},
        source_resource_factors_step_A=source_factors,shared_electricity_mix_factors=mix_factors,
        statutory_nonrenewable_carrier_factors={k:CZ_NREN[k] for k in carriers},
        primary_service_matrix_boundary='StepA after source-resource exclusion; optional grid substitution applied only by annual AnnexE13/E14 net book',
        annual_primary_before_export_kwh=annual['primary_step_A_kwh'],
        annual_primary_step_A_kwh=annual['primary_step_A_kwh'],
        export_credit_kwh=annual['CHP_grid_step_B_increment_kwh'],
        source_resource_export_credit_kwh=math.fsum([annual['CHP_non_EPB_resource_credit_kwh'],annual['CHP_final_grid_export_credit_kwh']]),
        grid_export_benefit_applied=c.export_benefit_selection=='claim_actual_grid_export_only',
        audit=dict(hours=8760,physical_import_is_not_national_delivered_index=True,
            all_source_fuel_counted_once=True,no_free_PV_alias=True,
            unknown_allocation_defaults_inferred=False,source_allocation_criterion_must_be_reviewed=True,
            current_Czech_carrier_factors_used=True,constant_gas_factor_1_1_not_used=True,
            actual_same_hour_exports_only=True,non_EPB_optional_substitution_not_claimed=True,
            StepA_not_assumed_zero_for_CHP=True,raw_resource_book_and_StepA_book_are_distinct=True,
            annual_net_service_allocation_defined=net_book is not None,
            upstream_non_CHP_source_ownership_must_be_revalidated=True,
            statutory_service_index_is_not_physical_imports=True,
            primary_StepA_rederived_from_weighted_DEL_and_own_electricity_benefits=True,
            producer_auxiliary_own_supply_benefit_applied_once=True,
            thermal_service_derivation_or_full_building_not_accepted_by_this_operator=True),
        whole_PENB_verified=False,can_issue=False)
