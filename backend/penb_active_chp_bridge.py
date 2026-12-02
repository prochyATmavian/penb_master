"""Compose CHP with the unchanged residual PV/PV-only-battery source book.

CHP is dispatched first; its NET electricity is neither PV production nor a
PV-only battery input. The remaining physical EPB and nonEPB electrical loads
enter the existing solar subsystem. Its energy/resource DIFFERENCE is added
to the complete national CHP baseline. Shared electrical primary costs are
redistributed by AnnexE12 after composition, not by physical source priority.
"""
from copy import deepcopy
import math

from . import penb_chp_annual as physical,penb_chp_national as national
from .penb_normative import CZ_NREN
from .penb_hourly import MONTH_HOURS
from .penb_pv_export_project import net_annual_service_book

METHOD='source-bound-CHP-first-residual-PV-composition-1'
ORDER=national.ORDER


def _plain(matrix):
    if not isinstance(matrix,dict):raise ValueError('A current carrier/service matrix is required.')
    result={}
    for carrier,rows in matrix.items():
        if carrier not in CZ_NREN or not isinstance(rows,dict) or set(rows)-set(ORDER):
            raise ValueError('Unknown residual carrier/service input.')
        if not physical.USES<=set(rows):raise ValueError('Residual matrix must retain the six explicit service rows.')
        result[carrier]={}
        for use in ORDER:
            value=rows.get(use,[0.]*8760)
            if hasattr(value,'tolist'):value=value.tolist()
            result[carrier][use]=physical._vector(value,'Residual matrix/'+carrier+'/'+use)
    if 'electricity' not in result:raise ValueError('Residual EPB electrical book must be explicit.')
    return result


def _as_list(values,label):
    return physical._vector(values.tolist() if hasattr(values,'tolist') else values,label)


def prepare(active,role,case,thermal,services,chp_heat_request,gross_other_ledger,other_nonEPB):
    profiles=getattr(active,'chp',None) if not isinstance(active,dict) else active.get('chp')
    if not profiles or role not in profiles:return None
    policies=getattr(active,'chp_national',None) if not isinstance(active,dict) else active.get('chp_national')
    if not policies or role not in policies:raise ValueError('CHP physical source lacks its own current national policy.')
    profile=physical.AnnualCHP.model_validate(profiles[role]);policy=national.NationalPolicy.model_validate(policies[role])
    before=_plain(gross_other_ledger)
    heat={u:_as_list(v,'Generator heat/'+u) for u,v in chp_heat_request.items()}
    other=_as_list(other_nonEPB,'Original nonEPB load')
    current=physical.calculate_annual_chp(profile,case=case,thermal=thermal,services=services,role=role,
        generator_heat_by_service=heat,electrical_load_by_service={u:before['electricity'][u] for u in physical.USES},
        non_epb_load_kwh=other)
    base=national.calculate_national(policy,chp_result=current,other_carriers_before_CHP_PV=before)
    residual=deepcopy(before);resource_consumption={u:list(before['electricity'][u]) for u in ORDER}
    for u in physical.USES:residual['electricity'][u]=list(current['residual_EPBelectric_by_service_kwh'][u])
    for i,aux in enumerate(current['series']['generator_auxiliary_grid_input_kwh']):
        if not aux:continue
        q=math.fsum(v[i] for v in current['CHP_heat_by_service_kwh'].values())
        if q:weights={u:v[i]/q for u,v in current['CHP_heat_by_service_kwh'].items()}
        else:
            ref=policy.zero_output_reference_heat_weights
            if ref is None:raise ValueError('Standby auxiliary allocation requires sourced AnnexE6/E7 weights.')
            total=math.fsum(ref.values());weights={u:v/total for u,v in ref.items()}
        for use,weight in weights.items():
            residual['electricity'][use][i]+=aux*weight
            resource_consumption[use][i]+=aux*weight
    context=dict(version=METHOD,role=role,physical=current,national=base,policy=policy.model_dump(mode='json'),
        profile=profile.model_dump(mode='json'),gross_other_ledger=before,pv_input_ledger=residual,
        residual_nonEPB_load_kwh=list(current['series']['non_EPB_grid_input_kwh']),
        gross_resource_electricity_by_service=resource_consumption)
    context['context_sha256']=physical.digest(context)
    return context


def finalize(result_partial,context,pv_input_ledger,pv_output_ledger):
    if context is None:return result_partial
    if context.get('version')!=METHOD or physical.digest({k:v for k,v in context.items() if k!='context_sha256'})!=context.get('context_sha256'):
        raise ValueError('CHP/PV composition context changed after current source dispatch.')
    before=_plain(pv_input_ledger);after=_plain(pv_output_ledger)
    if physical.digest(before)!=physical.digest(context['pv_input_ledger']):
        raise ValueError('PV was not evaluated over this exact CHP residual source input.')
    baseline=national.calculate_national(context['policy'],chp_result=context['physical'],
        other_carriers_before_CHP_PV=context['gross_other_ledger'])
    if physical.digest(baseline)!=physical.digest(context['national']):
        raise ValueError('CHP national baseline differs from its freshly recomputed source book.')
    carriers=sorted(set(before)|set(after)|set(baseline['delivered_carrier_end_use_series_kwh'])|{'onsite_solar'})
    for carrier in carriers:
        if carrier not in before:before[carrier]={u:[0.]*8760 for u in ORDER}
        if carrier not in after:after[carrier]={u:[0.]*8760 for u in ORDER}
        if carrier not in {'electricity','onsite_solar'}:
            if any(before[carrier][u]!=after[carrier][u] for u in ORDER):
                raise ValueError('Residual PV/storage changed a thermal source; preheater feedback needs a separate coupled method.')
    partial_hours=result_partial.get('hourly')
    if not isinstance(partial_hours,list) or len(partial_hours)!=8760:
        raise ValueError('Residual PV source needs a complete current hourly result.')
    delivered={};primary=deepcopy(baseline['primary_step_A_carrier_end_use_series_kwh'])
    for carrier in carriers:
        base=baseline['delivered_carrier_end_use_series_kwh'].get(carrier,{u:[0.]*8760 for u in ORDER})
        delivered[carrier]={u:[base[u][i]+after[carrier][u][i]-before[carrier][u][i] for i in range(8760)] for u in ORDER}
        if carrier not in primary:primary[carrier]={u:[0.]*8760 for u in ORDER}
        if any(v<0 or not math.isfinite(v) for values in delivered[carrier].values() for v in values):
            raise ValueError('CHP/PV source composition produced negative/nonfinite national delivered energy.')
    totals=[];uses=[];PE=[];stepA=[];rawPV=[];prePV=[]
    for i,hour in enumerate(partial_hours):
        if type(hour.get('hour_of_year')) is not int or hour['hour_of_year']!=i+1:
            raise ValueError('Residual PV clock is not the current contiguous8760 hours.')
        pre=math.fsum(before[k][u][i]*CZ_NREN[k] for k in before for u in ORDER)
        post=math.fsum(after[k][u][i]*CZ_NREN[k] for k in after for u in ORDER)
        current_DEL=math.fsum(after[k][u][i] for k in after for u in ORDER)
        physical._close(hour.get('delivered_kwh'),current_DEL,'PV-only residual hourly delivered index')
        pv_pe=physical._number(hour.get('nonrenewable_primary_kwh'),'Residual PV primary result')
        PE.append(baseline['series']['nonrenewable_primary_kwh'][i]+pv_pe-pre)
        stepA.append(baseline['series']['primary_step_A_kwh'][i]+post-pre)
        # E12 applies one common electric mix to the actual electrical
        # consumption. Physical source priority is not a service PE factor.
        demand=context['gross_resource_electricity_by_service']
        denominator=math.fsum(demand[u][i] for u in ORDER)
        grid_cost=math.fsum(after['electricity'][u][i] for u in ORDER)*CZ_NREN['electricity']
        if not denominator and grid_cost:raise ValueError('Post-PV electrical source cost has no actual consumer; no invented mix divisor.')
        for use in ORDER:primary['electricity'][use][i]=grid_cost*demand[use][i]/denominator if denominator else 0.
        # Other source matrices stay in the checked baseline. The solar
        # resource has its current statutory nonrenewable factor zero.
        for use in ORDER:primary['onsite_solar'][use][i]=0.
        physical._close(stepA[-1],math.fsum(primary[k][u][i] for k in primary for u in ORDER),'CHP/PV common-mix StepA matrix')
        totals.append(math.fsum(delivered[k][u][i] for k in delivered for u in ORDER))
        uses.append({u:math.fsum(delivered[k][u][i] for k in delivered) for u in ORDER})
        rawPV.append(post);prePV.append(pre)
    physical._close(result_partial.get('annual_primary_before_export_kwh'),math.fsum(rawPV),'Residual PV raw weighted source book')
    physical._close(result_partial.get('annual_nonrenewable_primary_kwh'),math.fsum(physical._number(h['nonrenewable_primary_kwh'],'Residual PV primary') for h in partial_hours),'Residual PV annual primary result')
    result=deepcopy(result_partial)
    matrix={k:{u:math.fsum(v) for u,v in row.items()} for k,row in delivered.items()}
    primary_matrix={k:{u:math.fsum(v) for u,v in row.items()} for k,row in primary.items()}
    annual_PE=math.fsum(PE);annual_A=math.fsum(stepA)
    result.update(annual_delivered_kwh=math.fsum(totals),annual_nonrenewable_primary_kwh=annual_PE,
        annual_primary_before_export_kwh=annual_A,export_credit_kwh=annual_A-annual_PE,
        carrier_end_uses_kwh=matrix,carriers={k:math.fsum(row.values()) for k,row in matrix.items()},
        end_uses={u:math.fsum(row[u] for row in matrix.values()) for u in ORDER},
        primary_carrier_end_uses_kwh=primary_matrix,
        net_primary_carrier_end_uses_kwh=net_annual_service_book(primary_matrix,annual_PE))
    for i,hour in enumerate(result['hourly']):
        hour.update(delivered_kwh=totals[i],nonrenewable_primary_kwh=PE[i],
            **{u+'_kwh':uses[i][u] for u in ORDER},
            CHP_physical_grid_export_kwh=context['physical']['series']['physical_grid_export_kwh'][i],
            total_physical_grid_export_kwh=context['physical']['series']['physical_grid_export_kwh'][i]+hour.get('export_kwh',0.))
    months=[];start=0
    for month,count in enumerate(MONTH_HOURS,1):
        end=start+count
        months.append(dict(month=month,delivered_kwh=math.fsum(totals[start:end]),nonrenewable_primary_kwh=math.fsum(PE[start:end]),
            end_uses={u:math.fsum(row[u] for row in uses[start:end]) for u in ORDER},
            carriers={k:math.fsum(v for values in delivered[k].values() for v in values[start:end]) for k in delivered},
            carrier_end_uses_kwh={k:{u:math.fsum(v[start:end]) for u,v in row.items()} for k,row in delivered.items()}));start=end
    result['monthly']=months
    result['CHP_annual_physical']=context['physical'];result['CHP_national_accounting']=baseline
    result['CHP_PV_composition']=dict(method=METHOD,context_sha256=context['context_sha256'],
        residual_input_sha256=physical.digest(context['pv_input_ledger']),residual_output_sha256=physical.digest(after),
        source_order='CHP_NET_before_PV_then_PV_only_battery',CHP_export_is_not_PV_export=True,
        CHP_fuel_is_not_onsite_solar=True,thermal_preheat_feedback_included=False,
        CHP_physical_book_stage='after_CHP_before_PV_not_final_building_grid_import',
        final_physical_grid_import_port='unchanged_residual_PV_hourly_grid_all_kwh',
        electric_primary_pool_reallocated_by_common_ISO_E12=True,
        annual_net_service_allocation='ISO52000 E13/E14 over complete combined StepA/B',
        PV_original_accounting_audit=deepcopy(result_partial.get('iso52000_accounting_audit')),
        whole_building_methods_accepted=False,can_issue=False)
    result['iso52000_accounting_audit']=dict(status='CHP_source_aware_plus_closed_PV_residual_composition',
        method=METHOD,national_delivered_index_is_not_automatically_grid_import=True,
        source_CHP=national.SOURCE_REVIEW,source_PV=result['CHP_PV_composition']['PV_original_accounting_audit'],
        weighted_result_used_in_primary_indicator=True,whole_PENB_or_system_method_accepted=False)
    return result
