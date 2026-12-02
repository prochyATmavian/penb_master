"""Current building source ports -> multi-producer allocation -> M6 book.

Source-side heat offsets are applied BEFORE the original generators run.
Distribution, emitters, physical tapping and their losses are retained.
Electrical feedback is solved only inside this owned dispatch boundary;
the final generator and electrical ports must agree before any result is used.
"""
from copy import deepcopy
import math
from typing import Literal
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis,CZ_NREN
from . import penb_renewable_dispatch as bus


class Binding(Model):
    id:str=Field(min_length=1,max_length=100)
    service:Literal['heating','dhw','humidity']
    zone_ids:list[str]=Field(min_length=1)
    source_basis:Basis
    dhw_system:dict|None=Field(default=None,exclude_if=lambda value:value is None,
        description='Independent TVsys using the existing HotWater schema; its real taps, temperatures, losses and generator are calculated separately before source allocation.')
    nominal_backup_output_kw:float|None=Field(default=None,gt=0,allow_inf_nan=False)

    @model_validator(mode='after')
    def independent_water(self):
        if self.dhw_system is not None:
            if self.service!='dhw':raise ValueError('Samostatné TVsys patří pouze přípravě teplé vody.')
            from .penb_assessment_models import HotWater
            water=HotWater.model_validate(self.dhw_system)
            if not water.enabled:raise ValueError('Neaktivní TVsys se nepřipojuje ke zdroji OZE.')
            self.dhw_system=water.model_dump(mode='json')
        return self


class ProjectHub(Model):
    source_basis:Basis
    producers:list[bus.Producer]=Field(min_length=1,max_length=100)
    electricity_priority:list[str]
    heat_priority:list[str]
    heat_bindings:list[Binding]=Field(default_factory=list)
    thermal_stores:list[bus.ThermalStore]=Field(default_factory=list)
    native_PV_producer_id:str|None=None
    native_CHP_producer_id:str|None=None
    grid_export_benefit:bool=False
    grid_connection_basis:Basis|None=None
    electricity_dispatch_boundary:Literal['physical_building','PENB_assessed_services_only']=Field(
        default='physical_building',exclude_if=lambda value:value=='physical_building')
    grid_export_benefit_limit:Literal['none','declared_double_gross_step_demand']=Field(
        default='none',exclude_if=lambda value:value=='none',
        description='Optional explicit waiver of export benefit matching the native control. Not the current statutory default and never a physical export cap.')

    @model_validator(mode='after')
    def unique(self):
        sources=[p.id for p in self.producers]
        if len(sources)!=len(set(sources)):
            raise ValueError('Fyzický zdroj se nesmí zdvojit.')
        for priority in [self.electricity_priority,self.heat_priority]:
            if len(priority)!=len(sources)or set(priority)!=set(sources):
                raise ValueError('Obě priority musejí obsahovat právě jednou každý zdroj.')
        bindings=[b.id for b in self.heat_bindings]
        if len(bindings)!=len(set(bindings)):
            raise ValueError('Tepelné vazby vyžadují jedinečná ID.')
        ownership=set()
        for b in self.heat_bindings:
            if len(set(b.zone_ids))!=len(b.zone_ids):raise ValueError('Zóna vazby se nesmí opakovat.')
            for zid in b.zone_ids:
                owner=(b.service,zid)
                if owner in ownership:raise ValueError('Stejný tepelný port je přiřazen dvěma soustavám.')
                ownership.add(owner)
        for p in self.producers:
            if len(p.electricity_kwh)!=8760 or len(p.available_heat_kwh)!=8760:
                raise ValueError('Pro budovu se vyžaduje 8760 hodin skutečné výroby.')
            if set(p.direct_heat_sinks)-set(bindings):raise ValueError('Výrobce odkazuje na chybějící soustavu.')
        if self.native_PV_producer_id is not None:
            p=next((p for p in self.producers if p.id==self.native_PV_producer_id),None)
            if p is None or p.kind!='pv' or p.electricity_boundary!='AC_NET_after_internal_auxiliaries':
                raise ValueError('Původní metoda FVE poskytuje čistý AC port; nesmí být označena jako DC před měničem.')
        if self.native_CHP_producer_id is not None:
            p=next((p for p in self.producers if p.id==self.native_CHP_producer_id),None)
            if p is None or p.kind!='chp':raise ValueError('Vazba nativní KVET potřebuje právě její fyzický zdroj.')
            if p.thermal_store_id is not None:
                raise ValueError('Nativní regulátor KVET je deklarovaný bez tepelné akumulace; zásobník vyžaduje vlastní doložený výrobní port.')
        if self.grid_export_benefit and self.grid_connection_basis is None:
            raise ValueError('Zápočet exportu potřebuje doložené připojení do veřejné sítě.')
        return self


class CHPSourceBinding(Model):
    physical_result:dict
    national_policy:dict
    source_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    sink_ids:list[str]
    battery:bus.Battery|None=None


def bind_chp(body):
    request=CHPSourceBinding.model_validate(body.model_dump(mode='python')if isinstance(body,CHPSourceBinding)else body)
    return producer_from_chp_result(request.physical_result,request.national_policy,
        source_id=request.source_id,source_basis=request.source_basis,sink_ids=request.sink_ids,battery=request.battery).model_dump(mode='json')


def subtract_offsets(offsets,ids,heating,dhw):
    arrays=[]
    for service,original in [('heating',heating),('dhw',dhw)]:
        values=offsets.get(service,{})
        if set(values)-set(ids):raise ValueError('OZE odkazuje na neexistující zónový port.')
        result=original.copy()
        for i,z in enumerate(ids):
            q=np.asarray(values.get(z,[0.]*8760),dtype=float)
            if q.shape!=(8760,)or not np.isfinite(q).all()or np.any(q<0)or np.any(q>original[i]+1e-9):
                raise ValueError('OZE překračuje současnou potřebu zdroje nebo má neplatný časový port.')
            result[i]=np.maximum(0.,original[i]-q)
        arrays.append(result)
    return tuple(arrays)


def _offsets(spec,ports,physical):
    answer={'heating':{},'dhw':{},'humidity':{}}
    for b in spec.heat_bindings:
        needs=ports[b.service+'_required_by_zone_kwh']
        total=[math.fsum(needs[z][i]for z in b.zone_ids)for i in range(8760)]
        remaining=physical['residual_heat_by_sink_kwh'][b.id]
        # Native CHP is already subtracted by its own source method. Only
        # other renewable heat offsets enter that method a second time.
        native=spec.native_CHP_producer_id
        chp=[h['producers'][native]['physical_heat_by_sink_kwh'].get(b.id,0.)for h in physical['hourly']]if native else [0.]*8760
        for z in b.zone_ids:
            answer[b.service][z]=[max(0.,total[i]-remaining[i]-chp[i])*needs[z][i]/total[i]if total[i] else 0. for i in range(8760)]
    return answer


def _request(spec,ports,services,configuration,loads):
    raw=spec.model_dump(mode='json')
    producers=deepcopy(raw['producers'])
    if spec.native_CHP_producer_id is not None:
        native=ports.get('native_CHP')
        if native is None:raise ValueError('Nativní KVET nemá současný normový výrobní port.')
        index=next(i for i,p in enumerate(producers)if p['id']==spec.native_CHP_producer_id)
        declared=spec.producers[index]
        bound=producer_from_chp_result(native['physical'],native['policy'],source_id=declared.id,
            source_basis=declared.source_basis,sink_ids=declared.direct_heat_sinks,battery=declared.battery)
        for field in ['direct_electric_heat','direct_heat_tap','electricity_to_heat_efficiency',
                      'direct_heat_power_kw','heat_position','nominal_heat_output_kw','nominal_electric_output_kw']:
            setattr(bound,field,getattr(declared,field))
        producers[index]=bound.model_dump(mode='json')
    if spec.native_PV_producer_id is not None:
        from .penb_systems import photovoltaic_dispatch
        pv=configuration.pv.model_copy(deep=True)
        pv.battery_subsystem=None;pv.thermal_preheater=None;pv.accounting_evidence=None
        pv.grid_export_evidence=None;pv.stored_export_evidence=None
        pv.battery_kwh=0.;pv.immersion_kw=0.;pv.export_credit=False
        calculated=photovoltaic_dispatch([0.]*8760,[0.]*8760,[0.]*8760,services['pv_irradiation_w_m2'],pv,array_inputs=services.get('pv_array_planes'))
        p=next(p for p in producers if p['id']==spec.native_PV_producer_id)
        p['electricity_kwh']=[h['pv_kwh']for h in calculated['hourly']]
    sinks=[]
    for b in spec.heat_bindings:
        need=ports[b.service+'_required_by_zone_kwh']
        if set(b.zone_ids)-set(need):raise ValueError('Příjemce OZE nemá současný zónový port.')
        sinks.append(dict(id=b.id,service=b.service,source_basis=b.source_basis,
            required_kwh=[math.fsum(need[z][i]for z in b.zone_ids)for i in range(8760)]))
    return bus.Request(source_basis=spec.source_basis,producers=producers,
        electricity_priority=spec.electricity_priority,heat_priority=spec.heat_priority,
        electrical_loads_kwh=loads,non_epb_load_kwh=(list(services['other_electricity_kwh'])
            if spec.electricity_dispatch_boundary=='physical_building'else[0.]*8760),
        heat_sinks=sinks,thermal_stores=spec.thermal_stores,grid_export_benefit=spec.grid_export_benefit)


def calculate_main(thermal,services,configuration,calculator,**kwargs):
    spec=ProjectHub.model_validate(configuration.renewable_hub.model_dump(mode='json'))
    for s in spec.thermal_stores:
        if s.room_zone_id is not None:
            if s.room_zone_id not in services['zones']:raise ValueError('Zásobník nemá skutečnou zónu umístění.')
            s.ambient_c=[h['zones'][s.room_zone_id]['air_temperature_c']for h in thermal['hourly']]
    if configuration.pv.stored_export_evidence is not None:
        raise ValueError('Společná kniha má vlastní jediné rozhodnutí o exportu; nelze přidat druhý zápočet FVE.')
    cfg=configuration.model_copy(deep=True);cfg.renewable_hub=None
    # This path owns ALL local production and storage. Keep the original
    # production specification for binding, but suppress its old dispatch.
    from .penb_assessment_models import Photovoltaic
    cfg.pv=Photovoltaic()
    calculator=_separate_water_systems(calculator,spec,cfg,thermal,kwargs)
    current_services=dict(services,_renewable_hub_capture=True)
    base=calculator(thermal,current_services,cfg,**kwargs)
    ports=base.get('renewable_source_ports')
    if ports is None:raise ValueError('Výpočet soustav neposkytl současné porty pro společnou bilanci OZE.')
    if (ports.get('native_CHP')is not None)!=(spec.native_CHP_producer_id is not None):
        raise ValueError('Nativní KVET a společná kniha musejí mít jedinou výslovnou vazbu native_CHP_producer_id.')
    matrix=ports['before_PV_carrier_end_uses_kwh']
    loads=deepcopy(matrix['electricity'])
    # A bounded internal system coupling. A physical mismatch is never
    # replaced by copied totals or by approving an old receipt.
    for iteration in range(64):
        request=_request(spec,ports,services,configuration,loads)
        physical=bus.calculate(request)
        offsets=_offsets(spec,ports,physical)
        fresh=calculator(thermal,dict(current_services,_renewable_hub_offsets=offsets),cfg,**kwargs)
        updated=fresh['renewable_source_ports']['before_PV_carrier_end_uses_kwh']['electricity']
        error=max(abs(updated[u][i]-loads[u][i])for u in updated for i in range(8760))
        new_ports=fresh['renewable_source_ports']
        native_stable=(spec.native_CHP_producer_id is None or
            bus.digest(new_ports.get('native_CHP'))==bus.digest(ports.get('native_CHP')))
        if error<1e-9 and native_stable:
            break
        # Damping resolves on/off aggregate auxiliary discontinuities without
        # changing physical source equations; final equality remains required.
        causal_heat_first=not any(p.direct_electric_heat and p.heat_position=='after_electricity'for p in spec.producers)
        loads=deepcopy(updated)if causal_heat_first else{u:[.5*(a+b)for a,b in zip(loads[u],updated[u])]for u in loads}
        ports=new_ports
    else:raise ArithmeticError('Společná elektrická a tepelná bilance OZE nekonverguje; výsledek se nesmí vydat.')
    result=_post(fresh,request,physical,export_benefit_limit=spec.grid_export_benefit_limit)
    result['renewable_dispatch']['electricity_dispatch_boundary']=spec.electricity_dispatch_boundary
    result['renewable_dispatch']['surplus_represents_measured_building_grid_export']=False
    result['renewable_dispatch']['non_EPB_electrical_demand_in_dispatch']=(spec.electricity_dispatch_boundary=='physical_building')
    result['renewable_dispatch']['coupling_iterations']=iteration+1
    result['renewable_dispatch']['maximum_current_source_electricity_residual_kwh']=error
    result['renewable_dispatch']['source_heat_offsets_by_zone_kwh']=offsets
    return result


def _separate_water_systems(calculator,spec,cfg,thermal,kwargs):
    bindings=[b for b in spec.heat_bindings if b.dhw_system is not None]
    if not bindings:return calculator
    from .penb_assessment_models import HotWater
    from . import penb_systems
    assigned={z for b in bindings for z in b.zone_ids}
    designs={}
    for b in bindings:
        branch=cfg.model_copy(deep=True)
        branch.document_data=None;branch.shared_heating_dhw_supply=None;branch.dedicated_dhw_supply=None
        branch.shared_constant_gas_evidence=None;branch.stratified_dhw_store=None;branch.combined_stratified_store=None
        branch.dhw_distribution=None;branch.heating_supply=None;branch.heating_circuits=[]
        branch.heating_emission=None;branch.heating_emissions_by_zone=None
        branch.heating.recoverable_distribution_fraction=0.;branch.heating.seasonal_gas_heating=None
        branch.hot_water=HotWater.model_validate(b.dhw_system)
        designs[b.id]=branch

    def run(t,services,c,**call_kwargs):
        parent_services=deepcopy(services)
        offsets=services.get('_renewable_hub_offsets',{})
        for z in assigned:
            if z not in parent_services['zones']:raise ValueError('Samostatná TVsys odkazuje na neexistující zónu.')
            parent_services['zones'][z]['dhw_l']=[0.]*8760
        if offsets:
            parent_services['_renewable_hub_offsets']=dict(heating=offsets.get('heating',{}),
                humidity=offsets.get('humidity',{}),
                dhw={z:v for z,v in offsets.get('dhw',{}).items()if z not in assigned})
        parent=c.model_copy(deep=True)
        if assigned==set(services['zones']):parent.hot_water.enabled=False
        answer=calculator(t,parent_services,parent,**call_kwargs)
        reference=call_kwargs.get('reference',False)
        ports=answer.get('renewable_source_ports');matrix=ports['before_PV_carrier_end_uses_kwh']if ports else None
        audits={}
        for b in bindings:
            branch_services=deepcopy(services)
            branch_services['_independent_reference_water']=reference
            branch_services['_renewable_hub_offsets']=dict(heating={},
                dhw={z:v for z,v in offsets.get('dhw',{}).items()if z in b.zone_ids})
            for z in branch_services['zones']:
                if z not in b.zone_ids:branch_services['zones'][z]['dhw_l']=[0.]*8760
            branch=penb_systems._calculate(t,branch_services,designs[b.id],reference=reference,
                reference_purpose=call_kwargs.get('reference_purpose'))
            book=branch.get('renewable_source_ports')
            if book is not None:
                for z in b.zone_ids:ports['dhw_required_by_zone_kwh'][z]=book['dhw_required_by_zone_kwh'][z]
                for carrier,row in book['before_PV_carrier_end_uses_kwh'].items():
                    matrix.setdefault(carrier,{u:[0.]*8760 for u in bus.USES})
                    matrix[carrier]['dhw']=[a+b for a,b in zip(matrix[carrier]['dhw'],row['dhw'])]
            if reference:_merge_reference_water(answer,branch)
            # DHW-only room recovery is recomputed independently; heating
            # feedback from this extra source calculation is not duplicated.
            for z in answer['recoverable_zone_kwh']:
                heating_part=branch['recoverable_zone_kwh'][z]
                answer['recoverable_zone_kwh'][z]=[a+b for a,b in zip(answer['recoverable_zone_kwh'][z],heating_part)]
            for z in b.zone_ids:answer['zones'][z]['dhw_generator_input_kwh']=branch['zones'][z]['dhw_generator_input_kwh']
            audits[b.id]=dict(zone_ids=b.zone_ids,hot_water=designs[b.id].hot_water.model_dump(mode='json'),
                source_dhw_input_kwh=math.fsum(row['dhw']for row in branch['carrier_end_uses_kwh'].values()),
                demand_port_before_renewables_kwh=math.fsum(v for z in b.zone_ids for v in book['dhw_required_by_zone_kwh'][z])if book else None,
                reference_purpose=call_kwargs.get('reference_purpose'))
        answer['independent_renewable_TVsys']=audits
        return answer
    return run


def _merge_reference_water(parent,branch):
    """Only one independent TVsys's DHW columns; H/C/VZT are not copied."""
    delta=branch['end_uses']['dhw']
    primary=math.fsum(r['dhw']for r in branch['primary_carrier_end_uses_kwh'].values())
    parent['annual_delivered_kwh']+=delta;parent['end_uses']['dhw']+=delta
    parent['annual_nonrenewable_primary_kwh']+=primary;parent['annual_primary_before_export_kwh']+=primary
    for key in ['carrier_end_uses_kwh','primary_carrier_end_uses_kwh']:
        for k,row in branch[key].items():
            parent[key].setdefault(k,{u:0. for u in bus.USES})['dhw']+=row['dhw']
    for k,row in branch['carrier_end_uses_kwh'].items():parent['carriers'][k]=parent['carriers'].get(k,0.)+row['dhw']
    for a,b in zip(parent['monthly'],branch['monthly'],strict=True):
        pe=math.fsum(row['dhw']*branch['carrier_factors'][k]for k,row in b['carrier_end_uses_kwh'].items())
        a['delivered_kwh']+=b['end_uses']['dhw'];a['end_uses']['dhw']+=b['end_uses']['dhw'];a['nonrenewable_primary_kwh']+=pe
        for k,row in b['carrier_end_uses_kwh'].items():
            a['carriers'][k]=a['carriers'].get(k,0.)+row['dhw']
            a['carrier_end_uses_kwh'].setdefault(k,{u:0. for u in bus.USES})['dhw']+=row['dhw']
    ports=branch.get('reference_DHW_hourly_carriers_kwh')
    if ports is None:raise ValueError('Referenční TVsys potřebuje současné hodinové nosičové porty.')
    for i,(a,b)in enumerate(zip(parent['hourly'],branch['hourly'],strict=True)):
        q=b['dhw_kwh'];pe=math.fsum(values[i]*branch['carrier_factors'][k]for k,values in ports.items())
        a['dhw_kwh']+=q;a['delivered_kwh']+=q;a['nonrenewable_primary_kwh']+=pe
    parent['auxiliary_by_end_use_kwh']['dhw']+=branch['auxiliary_by_end_use_kwh']['dhw']
    for key in ['dhw','auxiliary']:parent['reference_primary_accounting_kwh'][key]+=branch['reference_primary_accounting_kwh'][key]


def reference_main(thermal,services,configuration,calculator,**kwargs):
    cfg=configuration.model_copy(deep=True);spec=cfg.renewable_hub;cfg.renewable_hub=None
    runner=_separate_water_systems(calculator,spec,cfg,thermal,kwargs)
    result=runner(thermal,services,cfg,reference=True,**kwargs)
    result['independent_reference_TVsys']=deepcopy(result.pop('independent_renewable_TVsys'))
    return result


def _post(source_result,request,physical,*,export_benefit_limit='none'):
    if export_benefit_limit not in ['none','declared_double_gross_step_demand']:
        raise ValueError('Neznámá výslovná volba omezení přínosu exportu.')
    out=deepcopy(source_result)
    matrix=deepcopy(source_result['renewable_source_ports']['before_PV_carrier_end_uses_kwh'])
    zero=lambda:{u:[0.]*8760 for u in matrix['electricity']}
    local_primary={}
    chp_delivered={u:[0.]*8760 for u in matrix['electricity']}
    heat_sinks={s.id:s.service for s in request.heat_sinks}
    store_weights={}
    for ident,record in physical['thermal_stores'].items():
        outputs=record['output_by_sink_kwh'];total=math.fsum(outputs.values())
        if not total and math.fsum(record['source_input_kwh'].values()):
            raise ValueError('Zásoba bez výstupu nemá doložené referenční váhy pro přiřazení vstupů a ztrát.')
        store_weights[ident]={u:math.fsum(q for s,q in outputs.items()if heat_sinks[s]==u)/total if total else 0. for u in ['heating','dhw','humidity']}
    for p in request.producers:
        if p.kind=='chp':
            carrier=p.fuel_carrier
            matrix.setdefault(carrier,zero())
            local_primary.setdefault(carrier,zero())
            discharge=math.fsum(h['producers'][p.id]['battery_discharge_output_kwh']for h in physical['hourly'])
            standing_resource=math.fsum(h['producers'][p.id]['storage_resource_loss_kwh']for h in physical['hourly'])
            for i,h in enumerate(physical['hourly']):
                r=h['producers'][p.id]
                f=p.thermal_resource_fraction[i]if isinstance(p.thermal_resource_fraction,list)else p.thermal_resource_fraction
                heat_resource=p.fuel_input_lhv_kwh[i]*CZ_NREN[carrier]*f
                heat={u:math.fsum(q for s,q in r['heat_by_sink_kwh'].items()if heat_sinks[s]==u)for u in ['heating','dhw','humidity']}
                total=math.fsum(heat.values())
                if p.thermal_store_id is not None:weights=store_weights[p.thermal_store_id]
                elif total:weights={u:q/total for u,q in heat.items()}
                elif heat_resource:
                    weights=p.zero_output_heat_weights
                    if not weights or not math.fsum(weights.values()):
                        raise ValueError('Nevyužité teplo KVET potřebuje doložené rozdělení vstupů podle přílohy E, nikoli smazání paliva.')
                    den=math.fsum(weights.values());weights={u:v/den for u,v in weights.items()}
                else:weights={}
                retained_electric_resource=0.
                converted_heat=math.fsum(r['electric_heat_by_sink_kwh'].values())
                electric_heat_native=r['electricity_to_heat_input_kwh']/(
                    p.inverter_efficiency if p.direct_heat_tap=='AC_after_inverter'else 1.)
                for sink,value in r['electric_heat_by_sink_kwh'].items():
                    if converted_heat:
                        u=heat_sinks[sink];share=value/converted_heat
                        resource=electric_heat_native*r['production_resource_factor']*share
                        local_primary[carrier][u][i]+=resource
                        retained_electric_resource+=resource
                        chp_delivered[u][i]+=r['electricity_to_heat_input_kwh']*share
                if p.thermal_store_id is not None:
                    for u,share in store_weights[p.thermal_store_id].items():
                        resource=electric_heat_native*r['production_resource_factor']*share
                        local_primary[carrier][u][i]+=resource
                        retained_electric_resource+=resource
                        chp_delivered[u][i]+=r['electricity_to_heat_input_kwh']*share
                for u in matrix['electricity']:
                    direct=r['direct_electricity_by_service_kwh'].get(u,0.)
                    buffered=r['battery_electricity_by_service_kwh'].get(u,0.)
                    resource=direct*r['production_resource_factor']
                    output=r['battery_discharge_output_kwh']
                    if output:resource+=r.get('battery_delivered_resource_kwh',0.)*buffered/output
                    if discharge:resource+=standing_resource*buffered/discharge
                    local_primary[carrier][u][i]+=resource
                    retained_electric_resource+=resource
                    chp_delivered[u][i]+=direct+buffered
                # §4 index retains the electricity service demand. Source fuel
                # is included once, with outside electric production removed.
                retained_fuel=(heat_resource+retained_electric_resource)/CZ_NREN[carrier]
                if retained_fuel and not weights:
                    # Battery electricity may be consumed in an hour when
                    # the heat-led generator is stopped. There is no new
                    # standby fuel in that hour. Allocate this retained
                    # electrical source resource over its actual annual heat
                    # outputs, separately from the physical fuel clock.
                    annual_outputs={u:math.fsum(q for sid,q in physical['producers'][p.id]['heat_by_sink_kwh'].items()
                        if heat_sinks[sid]==u)for u in ('heating','dhw','humidity')}
                    allocation=p.zero_output_heat_weights or annual_outputs
                    if not math.fsum(allocation.values()):
                        raise ValueError('KVET palivo bez tepelného odběru potřebuje referenční váhy E.6/E.7.')
                    den=math.fsum(allocation.values());weights={u:v/den for u,v in allocation.items()}
                for u,weight in weights.items():
                    matrix[carrier][u][i]+=retained_fuel*weight
                    local_primary[carrier][u][i]+=heat_resource*weight
                    if p.external_generator_auxiliary_kwh is not None:
                        chp_delivered[u][i]+=(p.external_generator_auxiliary_kwh[i]-p.generator_auxiliary_deficit_kwh[i])*weight
            continue
        carrier={'pv':'onsite_solar','other_electric_renewable':'onsite_renewable_electricity',
                 'solar_thermal':'onsite_solar_thermal','waste_heat':'waste_heat_onsite'}[p.kind]
        matrix.setdefault(carrier,zero())
        discharge=math.fsum(h['producers'][p.id]['battery_discharge_output_kwh']for h in physical['hourly'])
        charge=math.fsum(h['producers'][p.id]['battery_charge_input_kwh']for h in physical['hourly'])
        # Service allocation of common storage INPUT includes its losses.
        # Physical charge/time stays separately available in the hourly book.
        battery_ratio=charge/discharge if discharge else 0.
        for i,h in enumerate(physical['hourly']):
            r=h['producers'][p.id]
            for u in matrix['electricity']:
                direct=r['direct_electricity_by_service_kwh'].get(u,0.)/p.inverter_efficiency
                buffered=r['battery_electricity_by_service_kwh'].get(u,0.)*battery_ratio
                matrix[carrier][u][i]+=direct+buffered
            q=math.fsum(r['heat_by_sink_kwh'].values())
            native_heat=r['electricity_to_heat_input_kwh']/(
                p.inverter_efficiency if p.direct_heat_tap=='AC_after_inverter'else 1.)
            total_heat_input=native_heat+r['physical_heat_production_kwh']-r['unused_heat_kwh']
            for sink,value in r['heat_by_sink_kwh'].items():
                if q:matrix[carrier][heat_sinks[sink]][i]+=total_heat_input*value/q
            if p.thermal_store_id is not None:
                for u,share in store_weights[p.thermal_store_id].items():matrix[carrier][u][i]+=total_heat_input*share
            if any(_v>0 for _v in [r['generation_resource_kwh'],r['direct_heat_resource_kwh']]):
                raise ValueError('Nulový environmentální nosič nesmí vymazat nenulový zdrojový vstup.')
    original_fuel_primary={k:{u:[v*CZ_NREN[k]for v in row[u]]for u in row}for k,row in
        source_result['renewable_source_ports']['before_PV_carrier_end_uses_kwh'].items()if k!='electricity'}
    for u in matrix['electricity']:
        matrix['electricity'][u]=[h['grid_by_service_kwh'].get(u,0.)+chp_delivered[u][i]for i,h in enumerate(physical['hourly'])]
    factors={**CZ_NREN,'onsite_renewable_electricity':0.}
    from .penb_iso52000 import weighted_ledger
    exports=[h['physical_grid_export_kwh']for h in physical['hourly']]
    options=dict(exported={'public_grid':exports},export_step_a_factors={'public_grid':0.},
                 export_step_b_factors={'public_grid':2.1},k_exp=1.)if request.grid_export_benefit else {}
    weighted=weighted_ledger(matrix,{k:factors[k]for k in matrix})
    if any(p.kind=='chp'for p in request.producers):
        # E.12 source-weighted electricity mix is separate from the §4 index.
        primary={k:zero()for k in matrix}
        for k,row in original_fuel_primary.items():primary[k]=row
        for u in matrix['electricity']:
            primary['electricity'][u]=[h['grid_by_service_kwh'].get(u,0.)*2.1 for h in physical['hourly']]
        for k,row in local_primary.items():
            for u,v in row.items():primary[k][u]=[a+b for a,b in zip(primary[k][u],v)]
        weighted['weighted_matrix']={k:{u:np.asarray(v)for u,v in row.items()}for k,row in primary.items()}
        gross=np.array([math.fsum(row[u][i]for row in primary.values()for u in row)for i in range(8760)])
        weighted['series']['weighted_delivered_kwh']=gross
    else:gross=weighted['series']['weighted_delivered_kwh']
    # Gross source matrix is Step A after resource exclusion for nonEPB and
    # grid exports. Step B adds only (grid factor - actual export fA).
    # The currently applicable Czech rule has no old double-delivered cap.
    # A separately selected, more conservative optional benefit waiver is
    # retained for reproducing a user's declared native export setting.
    # It changes neither generated energy, grid flow nor the storage book.
    credited={p.id:[]for p in request.producers};export_increment=[]
    for i,h in enumerate(physical['hourly']):
        base=source_result['renewable_source_ports']['before_PV_carrier_end_uses_kwh']
        gross_step=math.fsum(row[u][i]for row in base.values()for u in row)
        gross_step+=math.fsum(p.fuel_input_lhv_kwh[i]for p in request.producers if p.kind=='chp')
        gross_step+=math.fsum(r['electricity_to_heat_output_kwh']for ident,r in h['producers'].items()
            if next(p for p in request.producers if p.id==ident).kind!='chp')
        remaining=2*gross_step if export_benefit_limit=='declared_double_gross_step_demand'else math.inf
        increment=0.
        for ident in request.electricity_priority:
            r=h['producers'][ident];quantity=min(r['export_kwh'],remaining)if request.grid_export_benefit else 0.
            remaining=max(0.,remaining-quantity)
            credited[ident].append(quantity)
            share=quantity/r['export_kwh']if r['export_kwh']else 0.
            increment+=2.1*quantity-r['export_resource_kwh']*share
        export_increment.append(increment)
    export_increment=np.asarray(export_increment)
    weighted['series']['weighted_net_kwh']=gross-export_increment
    weighted['series']['weighted_exported_kwh']=export_increment
    from .penb_hourly import MONTH_HOURS
    uses={u:[math.fsum(row[u][i]for row in matrix.values())for i in range(8760)]for u in matrix['electricity']}
    delivered=[math.fsum(row[i]for row in uses.values())for i in range(8760)]
    PE=weighted['series']['weighted_net_kwh'];gross=weighted['series']['weighted_delivered_kwh']
    out.update(annual_delivered_kwh=math.fsum(delivered),annual_nonrenewable_primary_kwh=math.fsum(PE),
        annual_primary_before_export_kwh=math.fsum(gross),export_credit_kwh=math.fsum(gross-PE),
        carrier_factors={k:factors[k]for k in matrix},
        carrier_end_uses_kwh={k:{u:math.fsum(v)for u,v in row.items()}for k,row in matrix.items()},
        primary_carrier_end_uses_kwh={k:{u:math.fsum(v)for u,v in row.items()}for k,row in weighted['weighted_matrix'].items()},
        end_uses={u:math.fsum(v)for u,v in uses.items()},
        carriers={k:math.fsum(v for values in row.values()for v in values)for k,row in matrix.items()})
    from .penb_pv_export_project import net_annual_service_book
    out['net_primary_carrier_end_uses_kwh']=net_annual_service_book(out['primary_carrier_end_uses_kwh'],out['annual_nonrenewable_primary_kwh'])
    for i,h in enumerate(out['hourly']):
        h.update(delivered_kwh=delivered[i],nonrenewable_primary_kwh=float(PE[i]),
            **{u+'_kwh':v[i]for u,v in uses.items()},export_kwh=exports[i],
            grid_regulated_kwh=math.fsum(physical['hourly'][i]['grid_by_service_kwh'].values()),
            grid_all_kwh=math.fsum(physical['hourly'][i]['grid_by_service_kwh'].values())+physical['hourly'][i]['non_epb_grid_kwh'])
    monthly=[];start=0
    for month,n in enumerate(MONTH_HOURS,1):
        end=start+n
        cell={k:{u:math.fsum(v[start:end])for u,v in row.items()}for k,row in matrix.items()}
        monthly.append(dict(month=month,delivered_kwh=math.fsum(delivered[start:end]),nonrenewable_primary_kwh=math.fsum(PE[start:end]),
            end_uses={u:math.fsum(v[start:end])for u,v in uses.items()},
            carriers={k:math.fsum(row.values())for k,row in cell.items()},carrier_end_uses_kwh=cell))
        start=end
    out['monthly']=monthly
    recovery_base=deepcopy(source_result.get('renewable_dispatch',{}).get('source_recoverable_zone_kwh',
        out.get('recoverable_zone_kwh',{})))
    out['recoverable_zone_kwh']=deepcopy(recovery_base)
    native_chp=source_result['renewable_source_ports'].get('native_CHP')
    if native_chp is not None:
        for zid,watts in native_chp['physical']['recoverable_generation_gain_w_by_zone'].items():
            if zid not in out['recoverable_zone_kwh']:raise ValueError('Ztráty KVET nemají skutečnou zónu příjmu.')
            out['recoverable_zone_kwh'][zid]=[q+w/1000 for q,w in zip(out['recoverable_zone_kwh'][zid],watts)]
    for s in request.thermal_stores:
        if s.room_zone_id is not None:
            recovery=out.get('recoverable_zone_kwh',{}).get(s.room_zone_id)
            if recovery is None:raise ValueError('Chybí skutečný tepelný port zóny zásobníku.')
            out['recoverable_zone_kwh'][s.room_zone_id]=[q+h['thermal_stores'][s.id]['calculation']['recoverable_to_room_kwh']for q,h in zip(recovery,physical['hourly'])]
    out['renewable_dispatch']=dict(physical=physical,input=request.model_dump(mode='json'),
        export_benefit_limit=export_benefit_limit,credited_export_by_producer_kwh=credited,
        export_limit_is_physical=False,export_limit_is_current_statutory_default=False,
        source_method='Source-side heat credit before the unchanged generator, then actual electrical bus',
        heat_production_counted_once=True,grid_export_after_all_sources_and_stocks=True,
        source_recoverable_zone_kwh=recovery_base,
        source_summary=physical['producers'],source_review=bus.SOURCE_REVIEW,
        thermal_service_coverage=thermal_service_coverage(request,physical),
        whole_PENB_accepted=False,can_issue=False)
    out['iso52000_accounting_audit']=dict(status='current_multi_producer_renewable_source_book',
        source_review=weighted['source_review'],weighted_result_used_in_primary_indicator=True,
        hourly_resources_and_physical_production_separate=True)
    return out


def thermal_service_coverage(request,physical):
    """G coverage uses useful source-side outputs, never fuel or battery input.

    Shared-store source shares are annual input-proportional allocations,
    not a claim that heat origin was measured in each stratified layer.
    Unexplained opening stocks remain a separate reporting item.
    """
    sink_uses={s.id:s.service for s in request.heat_sinks}
    by_source={p.id:{u:math.fsum(q for k,q in physical['producers'][p.id]['heat_by_sink_kwh'].items()
        if sink_uses[k]==u)for u in ('heating','dhw','humidity')}for p in request.producers}
    opening={u:0. for u in ('heating','dhw','humidity')}
    for s in request.thermal_stores:
        r=physical['thermal_stores'][s.id];inputs=r['source_input_kwh'];total=math.fsum(inputs.values())
        for k,output in r['output_by_sink_kwh'].items():
            for source,value in inputs.items():
                by_source[source][sink_uses[k]]+=output*value/total if total else 0.
            if not total:opening[sink_uses[k]]+=output
    result={}
    for u in ('heating','dhw','humidity'):
        sinks=[s for s in request.heat_sinks if s.service==u]
        need=math.fsum(v for s in sinks for v in s.required_kwh)
        backup=math.fsum(v for s in sinks for v in physical['residual_heat_by_sink_kwh'][s.id])
        served={sid:uses[u]for sid,uses in by_source.items()if uses[u]}
        bus._close(need,backup+math.fsum(served.values())+opening[u],'G annual source coverage '+u)
        result[u]=dict(source_output_need_kwh=need,renewable_output_by_source_kwh=served,
            residual_backup_output_kwh=backup,unattributed_initial_or_ambient_store_output_kwh=opening[u],
            coverage_by_source={sid:q/need if need else 0. for sid,q in served.items()},
            residual_backup_share=backup/need if need else 0.,
            shared_store_allocation='annual_common_input_proportional_not_hourly_layer_origin')
    return result


def validate_output(systems):
    """Recompute arithmetic from current typed ports; never approve upstream methods."""
    record=systems.get('renewable_dispatch')
    if not isinstance(record,dict):return False
    request=bus.Request.model_validate(record['input'])
    physical=bus.calculate(request)
    if bus.digest(physical)!=bus.digest(record['physical']):
        raise ValueError('Současná společná bilance OZE neodpovídá zadaným portům.')
    expected=_post(systems,request,physical,
        export_benefit_limit=record.get('export_benefit_limit','none'))
    for key in ['annual_delivered_kwh','annual_nonrenewable_primary_kwh','annual_primary_before_export_kwh',
                'export_credit_kwh','carrier_end_uses_kwh','primary_carrier_end_uses_kwh','net_primary_carrier_end_uses_kwh',
                'end_uses','carriers','monthly','recoverable_zone_kwh']:
        if bus.digest(systems[key])!=bus.digest(expected[key]):
            raise ValueError('Změněný účet OZE ve výstupu PENB: '+key)
    for actual,wanted in zip(systems['hourly'],expected['hourly'],strict=True):
        for key in ['delivered_kwh','nonrenewable_primary_kwh','export_kwh','grid_regulated_kwh','grid_all_kwh']:
            if actual[key]!=wanted[key]:raise ValueError('Změněný hodinový účet OZE: '+key)
    return True


def producer_from_chp_result(physical,policy,*,source_id,source_basis,sink_ids,battery=None):
    """Bind an already calculated EN15316 CHP terminal; never fit its fuel.

    The source profile owns heat-led runtime and manufacturer performance.
    This adapter only transfers its current NET electricity, useful heat,
    LHV fuel and the SAME declared aQ/aW criterion to the allocation bus.
    """
    from . import penb_chp_national as national
    p=national.NationalPolicy.model_validate(policy)
    series,heat,_=national._current_physical(physical,p.assessment_role)
    q=list(series['useful_heat_output_kwh']);e=list(series['usable_NET_electricity_kwh'])
    fuel=list(series['fuel_input_lhv_kwh'])
    aq=p.a_Q if isinstance(p.a_Q,list)else[p.a_Q]*8760
    aw=p.a_W if isinstance(p.a_W,list)else[p.a_W]*8760
    factor=CZ_NREN[p.fuel_carrier]
    external=(list(series['external_generator_auxiliary_kwh'])if physical['electrical_output_boundary']=='gross_product_output_with_separate_auxiliary'else
              list(series['generator_auxiliary_grid_input_kwh']))
    return bus.Producer(id=source_id,kind='chp',source_basis=source_basis,
        electricity_kwh=e,electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,
        available_heat_kwh=q,direct_heat_sinks=sink_ids,battery=battery,
        heat_service_priority=list(physical['heat_service_priority'])+[u for u in ['dhw','heating','humidity']if u not in physical['heat_service_priority']],
        fuel_carrier=p.fuel_carrier,fuel_input_lhv_kwh=fuel,thermal_resource_fraction=aq,
        electricity_resource_factor=[fuel[i]*factor*aw[i]/e[i]if e[i]else 0. for i in range(8760)],
        heat_resource_factor=[fuel[i]*factor*aq[i]/q[i]if q[i]else 0. for i in range(8760)],
        external_generator_auxiliary_kwh=external,
        generator_auxiliary_deficit_kwh=list(series['generator_auxiliary_grid_input_kwh']),
        zero_output_heat_weights=p.zero_output_reference_heat_weights)


def equipment_rows(configuration,systems,original):
    """G reports the selected physical devices, never inferred nameplates."""
    spec=ProjectHub.model_validate(configuration['renewable_hub'])
    rows=deepcopy(original)
    bindings=[b for b in spec.heat_bindings if b.dhw_system is not None]
    if {z for b in bindings for z in b.zone_ids}==set(configuration['zones']):
        rows=[r for r in rows if r['branch']!='hot_water.generator']
    sink_service={b.id:b.service for b in spec.heat_bindings}
    def add(branch,sid,kind,carrier,services,nominal,basis,factors):
        rows.append(dict(branch=branch,source_id=sid,binding_id=branch+':'+sid,services=services,
            shared_between_services=len(services)>1,kind=kind,carrier=carrier,
            nominal_output_kw=nominal,nominal_output_origin='explicit_source_operand'if nominal is not None else'missing',
            nominal_output_source_path=branch+':'+sid,source_basis=basis,
            generation_factors=factors,generation_factor_origins={u:'explicit_source_operand'for u in factors},
            missing_fields=[]if nominal is not None else['nominal_output_kw'],
            nameplate_compared_to_available_power=False,known_model_nameplate_path=None,
            known_model_nameplate_consistency_checked=False,not_compared_to_model_full_load_where_unknown=True))
    for b in bindings:
        g=b.dhw_system['generator'];factor=g['performance']
        if g.get('seasonal_heat_pump')is not None:
            from .penb_heat_pump_seasonal import SeasonalHeatPump
            factor=SeasonalHeatPump.model_validate(g['seasonal_heat_pump']).dhw.factor()
        add('renewable_hub_dhw',b.id,g['kind'],g['carrier'],['dhw'],b.nominal_backup_output_kw,
            b.source_basis.model_dump(mode='json'),{'dhw':factor})
    stores={s.id:s for s in spec.thermal_stores}
    for p in spec.producers:
        targets=p.direct_heat_sinks if p.thermal_store_id is None else stores[p.thermal_store_id].sink_ids
        uses=sorted({sink_service[k]for k in targets})
        carrier=p.fuel_carrier if p.kind=='chp'else{'pv':'onsite_solar','solar_thermal':'onsite_solar_thermal',
            'other_electric_renewable':'onsite_renewable_electricity','waste_heat':'waste_heat_onsite'}[p.kind]
        if uses:
            add('renewable_hub',p.id,p.kind,carrier,uses,p.nominal_heat_output_kw,
                p.source_basis.model_dump(mode='json'),{u:p.electricity_to_heat_efficiency if p.direct_electric_heat else None for u in uses})
    return rows


def capture_offsets(services,ids,heating,dhw,humidity=None):
    """Shared opt-in handoff for ordinary, cooling and active-AHU paths."""
    if not services.get('_renewable_hub_capture'):
        return heating,dhw,None
    sensible=heating if humidity is None else heating-humidity
    moisture=np.zeros_like(heating)if humidity is None else humidity.copy()
    ports=dict(heating_required_by_zone_kwh={z:sensible[i].tolist()for i,z in enumerate(ids)},
               humidity_required_by_zone_kwh={z:moisture[i].tolist()for i,z in enumerate(ids)},
               dhw_required_by_zone_kwh={z:dhw[i].tolist()for i,z in enumerate(ids)})
    if services.get('_renewable_hub_offsets'):
        sensible,dhw=subtract_offsets(services['_renewable_hub_offsets'],ids,sensible,dhw)
        values=services['_renewable_hub_offsets'].get('humidity',{})
        if set(values)-set(ids):raise ValueError('Tepelný odběr vlhkosti odkazuje na cizí zónu.')
        for i,z in enumerate(ids):
            offset=np.asarray(values.get(z,[0.]*8760),dtype=float)
            if offset.shape!=(8760,)or not np.isfinite(offset).all()or np.any(offset<0)or np.any(offset>moisture[i]+1e-9):
                raise ValueError('OZE překračuje skutečný tepelný odběr vlhkosti.')
            moisture[i]=np.maximum(0.,moisture[i]-offset)
        heating=sensible+moisture
    ports['residual_humidity_by_zone_kwh']={z:moisture[i].tolist()for i,z in enumerate(ids)}
    return heating,dhw,ports
