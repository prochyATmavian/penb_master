"""Read an owned condenser budget into an existing Method A charging port.

The unchanged store solver commits the accepted heat. This adapter neither
calls the compressor nor substitutes charging for useful DHW withdrawal.
"""
from typing import Annotated, Literal
import math

import numpy as np
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_cooling_heat_allocation import Share
from .penb_cooling_heat_reuse import Vector, physical_rejection_book
from .penb_pv15316 import Number

METHOD = 'source-owned-cooling-rejection-to-MethodA-DHW-store-v1'
COMBINED_METHOD = 'source-owned-cooling-rejection-to-MethodA-combined-store-v1'
SOLAR_METHOD = 'source-owned-cooling-rejection-to-solar-MethodA-store-v1'
Temperature = Annotated[Number, Field(ge=0, le=110)]


class SolarChargingPriority(Model):
    source_basis: Basis
    sequence: Literal['accepted_collector_then_declared_heaters']
    heater_ids_in_priority_order: list[str] = Field(min_length=1,max_length=100)


class Design(Model):
    method: Literal['source-owned-cooling-rejection-to-MethodA-DHW-store-v1',
        'source-owned-cooling-rejection-to-MethodA-combined-store-v1',
        'source-owned-cooling-rejection-to-solar-MethodA-store-v1']
    source_system_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    applicability_basis: Basis
    physical_store_id: str = Field(min_length=1, max_length=100)
    heater_id: str = Field(min_length=1, max_length=100)
    available_fraction: Share
    utilization_efficiency: Annotated[Number, Field(ge=0, le=1)]
    available_supply_temperature_c: Temperature | Annotated[list[Temperature], Field(min_length=8760, max_length=8760)]
    temperature_basis: Basis
    heat_availability_within_hour: Literal['source_declared_uniform_thermal_power']
    within_hour_basis: Basis
    boundary: Literal['one_declared_store_heater_no_compressor_point_change']
    transfer_losses_boundary: Literal['outside_conditioned_zones']
    auxiliary_boundary: Literal['declared_reuse_auxiliaries_outside_store_and_conditioned_zones']
    auxiliary_basis: Basis
    auxiliary_electricity_kwh: Vector
    solar_charging_priority: SolarChargingPriority | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def priority(self):
        if (self.method==SOLAR_METHOD)!=(self.solar_charging_priority is not None):
            raise ValueError('Solární zásobník vyžaduje vlastní doloženou prioritu nabíjení právě v solární metodě.')
        return self


def prepare(design, source_ports, specification):
    """Bind only source availability, retaining the declared store/controller."""
    from .penb_stratified_dhw import StoreInput, CombinedStoreInput
    c = design if isinstance(design, Design) else Design.model_validate(design)
    if c.method==SOLAR_METHOD:
        raise ValueError('Solární zásobník musí převzít společný kolektorový stav přes prepare_solar.')
    input_type=CombinedStoreInput if c.method==COMBINED_METHOD else StoreInput
    s = input_type.model_validate(specification.model_dump(mode='python') if isinstance(specification, StoreInput) else specification)
    if isinstance(s,CombinedStoreInput) and not s.charge_service_by_source:
        raise ValueError('Společná zásoba vyžaduje doložené rozdělení nabíjení po zdrojích a službách.')
    if s.layout.store.physical_store_id != c.physical_store_id:
        raise ValueError('Odpadní teplo musí patřit doloženému fyzickému zásobníku.')
    heater = next((h for h in s.layout.heaters_in_priority_order if h.physical_source_id == c.heater_id), None)
    conversion = s.conversions.get(c.heater_id)
    if (heater is None or not heater.thermal_power_kw or conversion is None
            or conversion.carrier != 'waste_heat_onsite' or conversion.efficiency_to_store_ports != 1.
            or conversion.external_active_auxiliary_w):
        raise ValueError('Nabíjení potřebuje existující tepelný port s výkonem a jedním nosičem odpadního tepla po předání.')
    if c.heater_id in s.initialization.heater_id_by_layer.values():
        raise ValueError('Počáteční zásoba nesmí být vydávána za právě vypočtené odpadní teplo chladiče.')
    source = physical_rejection_book(c.source_system_id, source_ports)
    rejected = np.array([r['rejected_heat_kwh'] for r in source['hourly']])
    fraction = np.broadcast_to(np.asarray(c.available_fraction, dtype=float), (8760,))
    installed = np.asarray(s.available_fraction[c.heater_id], dtype=float)
    available = np.minimum(rejected * fraction * c.utilization_efficiency,
        heater.thermal_power_kw * installed)
    bound = s.model_copy(deep=True)
    bound.available_fraction[c.heater_id] = (available / heater.thermal_power_kw).tolist()
    bound.availability_basis = c.source_basis
    # Preserve authored service chronology. Only this source's uniformly
    # available power changes in each existing subinterval.
    for hour, split in bound.draw_circulation_splits.items():
        split.first_available_heat_kwh[c.heater_id] = float(available[hour-1] * split.first_duration_fraction)
    for hour, schedule in bound.interval_schedules.items():
        for step in schedule.steps:
            step.available_source_heat_kwh[c.heater_id] = float(available[hour-1] * step.duration_fraction)
    bound = input_type.model_validate(bound.model_dump(mode='python'))
    return bound, dict(design=c.model_dump(mode='json'), rejected_heat_kwh=rejected.tolist(),
        available_to_store_kwh=available.tolist(),
        original_receiver_availability_basis=s.availability_basis.model_dump(mode='json'),
        existing_physical_source_book_sha256=source['existing_physical_source_book_sha256'],
        effective_store_input=bound.model_dump(mode='json'))


def finalize(context, physical_book):
    """Read committed uptake once; unused rejection never becomes stock."""
    c = Design.model_validate(context['design'])
    native_input = physical_book.get('input', {})
    if native_input.get('layout') != context['effective_store_input']['layout']:
        raise ValueError('Přijaté teplo musí pocházet ze stejného fyzického zásobníku a řízení.')
    native_budget = native_input.get('available_source_heat_kwh', {}).get(c.heater_id)
    if native_budget is None or not np.allclose(native_budget, context['available_to_store_kwh'], rtol=1e-12, atol=1e-12):
        raise ValueError('Fyzický zásobník nepřevzal právě tento rozpočet odpadního tepla.')
    rows = physical_book.get('hourly', [])
    if len(rows) != 8760:
        raise ValueError('Přejímka tepla vyžaduje úplný hodinový účet jediného zásobníku.')
    temperature = np.broadcast_to(np.asarray(c.available_supply_temperature_c, dtype=float), (8760,))
    out = []
    allocation=physical_book.get('combined_source_service_accounting')
    if c.method==COMBINED_METHOD and (allocation is None or c.heater_id not in allocation['sources']):
        raise ValueError('Společná zásoba nemá vlastní účet nabíjení pro oba účely.')
    for k, row in enumerate(rows):
        if row.get('interval') != k+1:
            raise ValueError('Účet nabíjení zásobníku má jiné pořadí hodin.')
        parts = row.get('subintervals') or [row]
        stored = direct = 0.
        for part in parts:
            matches = [h for h in part['heaters'] if h['physical_source_id'] == c.heater_id]
            if len(matches) != 1:
                raise ValueError('Fyzický nabíjecí port musí mít právě jeden účet v každém dílčím kroku.')
            h, = matches
            q = h['total_source_heat_kwh']
            if q:
                required = max(h['source_mean_fluid_c'] if h['stored_input_heat_kwh'] else 0.,
                    context['effective_store_input']['layout']['required_dhw_c'] if h['simultaneous_dhw_heat_kwh'] else 0.)
                if temperature[k] + 1e-8 < required:
                    raise ValueError(f'Hodina {k+1}: doložená teplota odpadního tepla nepokryla nabíjecí port; změna pracovního bodu není součástí metody.')
            stored += h['stored_input_heat_kwh']
            direct += h['simultaneous_dhw_heat_kwh']
        q = stored + direct
        budget = context['available_to_store_kwh'][k]
        if not math.isfinite(q) or q < 0. or q > budget + 1e-8:
            raise ArithmeticError('Zásobník odebral více než vlastní fyzický rozpočet tepla chladiče.')
        withdrawn = q / c.utilization_efficiency if c.utilization_efficiency else 0.
        rejected = context['rejected_heat_kwh'][k]
        loss = withdrawn - q
        unused = max(0., rejected - withdrawn)
        residual = rejected - q - loss - unused
        if abs(residual) > 1e-8:
            raise ArithmeticError('Nabíjení zásobníku neuzavírá rozpočet odpadního tepla.')
        auxiliary=c.auxiliary_electricity_kwh[k]
        aux_by_service=dict(heating=0.,dhw=auxiliary)
        if c.method==COMBINED_METHOD:
            account=allocation['sources'][c.heater_id]['intervals'][k]
            if (account['interval']!=k+1 or account['storage_charge_service']!=
                    context['effective_store_input']['charge_service_by_source'][c.heater_id][k]):
                raise ValueError('Rozdělení nabíjení neodpovídá vlastnímu řídicímu rozpisu zásobníku.')
            heat_by_service={use:account['by_service'][use]['carrier_input_kwh'] for use in ('heating','dhw')}
            if not math.isclose(math.fsum(heat_by_service.values()),q,rel_tol=1e-10,abs_tol=1e-8):
                raise ArithmeticError('Rozdělení služeb nezachovalo jediné přijaté odpadní teplo.')
            if q:
                aux_by_service={use:auxiliary*heat/q for use,heat in heat_by_service.items()}
            else:
                mode=account['storage_charge_service']
                operating={'heating':('heating',),'dhw':('dhw',),'parallel':('heating','dhw'),'off':()}[mode]
                if not operating and auxiliary:
                    raise ValueError('Pomocná elektřina vypnutého společného portu nemá provozovanou technickou funkci.')
                aux_by_service={use:auxiliary/len(operating) if use in operating else 0. for use in ('heating','dhw')}
        out.append(dict(hour_of_year=k+1, rejected_heat_kwh=rejected, available_to_store_kwh=budget,
            stored_input_heat_kwh=stored, simultaneous_DHW_heat_kwh=direct,
            committed_receiver_heat_kwh=q, withdrawn_from_condenser_kwh=withdrawn,
            transfer_loss_kwh=loss, unused_rejected_heat_kwh=unused,
            additional_reuse_electricity_kwh=auxiliary,
            additional_reuse_electricity_by_service_kwh=aux_by_service,
            physical_heat_balance_residual_kwh=residual))
    return dict(method=c.method, design=c.model_dump(mode='json'), hourly=out,
        annual={key:math.fsum(r[key] for r in out) for key in out[0]
            if key.endswith('_kwh') and not isinstance(out[0][key],dict)},
        additional_reuse_electricity_by_service_kwh={use:math.fsum(
            r['additional_reuse_electricity_by_service_kwh'][use] for r in out) for use in ('heating','dhw')},
        maximum_heat_balance_error_kwh=max(abs(r['physical_heat_balance_residual_kwh']) for r in out),
        existing_physical_source_book_sha256=context['existing_physical_source_book_sha256'],
        original_receiver_availability_basis=context['original_receiver_availability_basis'],
        effective_store_input=context['effective_store_input'],
        source_generation_calculated_again=False, compressor_operation_unchanged=True,
        charging_is_not_useful_DHW_delivery=True, source_runtime_is_nominal_equivalent_not_measured=True,
        source_runtime_not_used_to_infer_reuse_auxiliaries=True,
        service_allocation='EN15316-1 6.8.2/6.8.3 and auxiliary6.9.2: sourced charging modes; positive output shares, zero-output operating functions')


def prepare_solar(design, source_ports, system):
    """Own one existing heater of the same collector/store; never a second tank."""
    from .penb_solar_thermal_hourly import System
    c=design if isinstance(design,Design) else Design.model_validate(design)
    if c.method!=SOLAR_METHOD:
        raise ValueError('Společný solární stav potřebuje výslovně solární metodu nabíjení.')
    s=System.model_validate(system.model_dump(mode='python') if isinstance(system,System) else system)
    p=s.method_a_store
    if p is None or p.layout.store.physical_store_id!=c.physical_store_id:
        raise ValueError('Odpadní teplo musí patřit témuž jedinému solárnímu zásobníku metody A.')
    if c.solar_charging_priority.heater_ids_in_priority_order!=[h.physical_source_id for h in p.layout.heaters_in_priority_order]:
        raise ValueError('Priorita nabíjení neodpovídá skutečnému pořadí zdrojů solárního zásobníku.')
    heater=next((h for h in p.layout.heaters_in_priority_order if h.physical_source_id==c.heater_id),None)
    conversion=(p.source_conversions or {}).get(c.heater_id)
    if (heater is None or not heater.thermal_power_kw or conversion is None
            or conversion.carrier!='waste_heat_onsite' or conversion.efficiency_to_store_ports!=1.
            or conversion.external_active_auxiliary_w):
        raise ValueError('Solární nabíjení potřebuje existující port odpadního tepla s vlastním výkonem a převodem po předání.')
    if p.initialization is not None and c.heater_id in p.initialization.heater_id_by_layer.values():
        raise ValueError('Počáteční zásoba nemůže být připsána právě vypočtenému odpadnímu teplu.')
    source=physical_rejection_book(c.source_system_id,source_ports)
    rejected=np.array([r['rejected_heat_kwh'] for r in source['hourly']])
    installed=np.asarray(p.available_fractions_hourly[c.heater_id])
    if installed.shape!=(8760,):
        raise ValueError('Solární příjemce potřebuje stejný úplný roční kalendář jako zdroj chladu.')
    available=np.minimum(rejected*np.asarray(c.available_fraction)*c.utilization_efficiency,
        heater.thermal_power_kw*installed)
    bound=s.model_dump(mode='python')
    bp=bound['method_a_store']
    bp['available_fractions_hourly'][c.heater_id]=(available/heater.thermal_power_kw).tolist()
    bp['availability_basis']=c.source_basis.model_dump(mode='python')
    bp.setdefault('source_temperature_supplies',{})[c.heater_id]=dict(
        source_basis=c.temperature_basis.model_dump(mode='python'),
        available_c=np.broadcast_to(c.available_supply_temperature_c,(8760,)).tolist())
    bound=System.model_validate(bound)
    return bound,dict(design=c.model_dump(mode='json'),rejected_heat_kwh=rejected.tolist(),
        available_to_store_kwh=available.tolist(),
        existing_physical_source_book_sha256=source['existing_physical_source_book_sha256'],
        original_receiver_availability_basis=p.availability_basis.model_dump(mode='json'),
        effective_store_input=bound.model_dump(mode='json'))


def finalize_solar(context, physical_book):
    """Account only the heat committed by the one collector/MethodA solve."""
    c=Design.model_validate(context['design'])
    if c.method!=SOLAR_METHOD or physical_book.get('input')!=context['effective_store_input']:
        raise ValueError('Přejímka potřebuje právě tento společný solární vstup a rozpočet.')
    rows=physical_book.get('hourly',[])
    if len(rows)!=8760:
        raise ValueError('Přejímka solárního využití tepla potřebuje úplný společný roční účet.')
    output=[]
    for k,row in enumerate(rows):
        if row['hour_of_year']!=k+1:
            raise ValueError('Solární rozpočet má jiné pořadí hodin.')
        account=row['source_carrier_accounting'][c.heater_id]
        receiver=row['source_receiver_ports'][c.heater_id]
        q=receiver['stored_input_heat_kwh']+receiver['simultaneous_dhw_heat_kwh']
        budget=context['available_to_store_kwh'][k]
        if (not math.isfinite(q) or q<0 or q>budget+1e-8
                or not math.isclose(q,account['carrier_input_kwh'],rel_tol=1e-10,abs_tol=1e-8)):
            raise ArithmeticError('Přijaté solární odpadní teplo nesouhlasí s jedním zdrojovým rozpočtem.')
        withdrawn=q/c.utilization_efficiency if c.utilization_efficiency else 0.
        rejected=context['rejected_heat_kwh'][k];loss=withdrawn-q;unused=max(0.,rejected-withdrawn)
        aux=c.auxiliary_electricity_kwh[k]
        mode=account.get('controlled_service','dhw')
        if 'carrier_input_by_service_kwh' in account:
            shares=account['carrier_input_by_service_kwh']
            if not q and aux:
                raise ValueError('Pomocná elektřina nulového paralelního nabíjení vyžaduje doložené provozované funkce.')
            aux_services={use:aux*shares[use]/q if q else 0. for use in ('heating','dhw')}
        else:
            if mode=='off' and aux:
                raise ValueError('Pomocná elektřina vypnutého nabíjecího portu nemá provozovanou funkci.')
            aux_services={use:aux if use==mode else 0. for use in ('heating','dhw')}
        residual=rejected-q-loss-unused
        if abs(residual)>1e-8:
            raise ArithmeticError('Společný solární zásobník neuzavírá fyzické odpadní teplo.')
        output.append(dict(hour_of_year=k+1,rejected_heat_kwh=rejected,available_to_store_kwh=budget,
            committed_receiver_heat_kwh=q,withdrawn_from_condenser_kwh=withdrawn,
            transfer_loss_kwh=loss,unused_rejected_heat_kwh=unused,
            additional_reuse_electricity_by_service_kwh=aux_services,physical_heat_balance_residual_kwh=residual,
            **receiver))
    return dict(method=c.method,design=c.model_dump(mode='json'),hourly=output,
        annual={key:math.fsum(r[key] for r in output) for key in
            ('rejected_heat_kwh','committed_receiver_heat_kwh','transfer_loss_kwh','unused_rejected_heat_kwh')},
        maximum_heat_balance_error_kwh=max(abs(r['physical_heat_balance_residual_kwh']) for r in output),
        existing_physical_source_book_sha256=context['existing_physical_source_book_sha256'],
        original_receiver_availability_basis=context['original_receiver_availability_basis'],
        source_generation_calculated_again=False,compressor_operation_unchanged=True,
        carrier_counted_by_single_solar_store=True,charging_is_not_useful_DHW_delivery=True,
        solar_charging_priority=c.solar_charging_priority.model_dump(mode='json'))
