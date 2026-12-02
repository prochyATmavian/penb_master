"""Explicit EN 15316-1 operating-condition components, not equipment models.

Authored from the reviewed 2017 clauses and the public EPB 2021 example.
Temperatures, energy, available time and capacities are never guessed here.
The Czech C.9 sign and the EPB bypass mixing-cell error are reported instead
of reproduced in the physical implementation. No protected text is retained.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Circuit(Model):
    method: Literal['EN-15316-1:2017-operating-conditions']
    source_basis: Basis
    control: Literal['constant_flow','variable_flow','on_off','bypass']
    energy_input_kwh: float = Field(ge=0,le=1e9)
    available_hours: float = Field(ge=0,le=8760)
    internal_c: float = Field(ge=5,le=25)
    nominal_power_kw: float = Field(gt=0,le=1e6)
    nominal_emitter_air_delta_k: float = Field(ge=1,le=70)
    nominal_water_delta_k: float = Field(ge=2,le=40)
    emitter_exponent: float = Field(ge=1,le=1.5)
    water_capacity_kwh_m3k: float = Field(gt=0,le=2)
    mixing_valve: bool
    mixing_delta_k: float = Field(ge=0,le=10)
    node_supply_c: float | None = Field(default=None,ge=0,le=110)
    target_return_c: float | None = Field(default=None,ge=10,le=40)
    maximum_supply_c: float | None = Field(default=None,ge=30,le=95)
    maximum_water_delta_k: float | None = Field(default=None,ge=5,le=60)
    target_duty_fraction: float | None = Field(default=None,ge=.2,le=1)
    minimum_supply_c: float | None = Field(default=None,ge=30,le=90)
    set_supply_c: float | None = Field(default=None,ge=30,le=90)

    @model_validator(mode='after')
    def complete_control(self):
        if self.energy_input_kwh and not self.available_hours:
            raise ValueError('Kladné teplo vyžaduje kladnou dostupnou provozní dobu.')
        needed = (['target_return_c','maximum_supply_c','maximum_water_delta_k'] if self.control=='variable_flow'
            else ['target_duty_fraction'] if self.control=='on_off'
            else ['target_duty_fraction','minimum_supply_c','set_supply_c'] if self.control=='bypass' else [])
        if any(getattr(self,k) is None for k in needed):
            raise ValueError('Chybí výslovné parametry regulace: '+', '.join(needed))
        return self


def circuit(c: Circuit):
    """One interval, emitter input already includes emission/control losses.

    Flow on the primary side is interval-average for cycling circuits; emitter
    flow when ON is distinct. Zero demand keeps declared standby temperatures
    and returns zero primary flow, power, duty and runtime.
    """
    power=c.energy_input_kwh/c.available_hours if c.available_hours else 0.
    if not math.isfinite(power):raise ValueError('Požadovaný výkon není konečný; provozní interval je neplatný.')
    nominal_flow=c.nominal_power_kw/(c.nominal_water_delta_k*c.water_capacity_kwh_m3k)
    ratio=power/c.nominal_power_kw
    mean=c.internal_c+c.nominal_emitter_air_delta_k*ratio**(1/c.emitter_exponent)
    if c.control=='constant_flow':
        delta=c.nominal_water_delta_k*ratio
        supply,ret=mean+delta/2,mean-delta/2
    elif c.control=='variable_flow':
        supply=min(c.maximum_supply_c,mean+c.maximum_water_delta_k/2,
            2*mean-max(c.internal_c,c.target_return_c))
        ret=2*mean-supply
        if power and supply<=ret:
            raise ValueError('Omezení teploty přívodu neumožňuje předat požadované teplo; záporný průtok se nepřipouští.')
    else:
        supply=c.internal_c+(c.nominal_emitter_air_delta_k+c.nominal_water_delta_k/2)*(ratio/c.target_duty_fraction)**(1/c.emitter_exponent)
        if c.control=='bypass':supply=max(supply,c.minimum_supply_c,c.set_supply_c)
        ret=None
    required=supply+(c.mixing_delta_k if c.mixing_valve else 0)
    if required>110:raise ValueError('Požadovaná teplota překračuje podporovaný rozsah vodního okruhu 110 °C.')
    node=c.node_supply_c if c.node_supply_c is not None else required
    if power and node<required-1e-9:
        raise ValueError('Dostupná teplota uzlu je nižší než požadavek okruhu; nesplněný výkon se nesmí vydávat za dodaný.')
    auto_mix=c.control=='constant_flow' and not c.mixing_valve and node>supply+1e-9
    mixing=c.mixing_valve or auto_mix
    runtime=c.available_hours if power else 0.
    duty=ratio if power else 0.
    emitter_flow=nominal_flow if power else 0.
    on_power=power
    if c.control=='variable_flow':
        # C.32 governs the unmixed return; use it on both sides of the
        # distribution energy audit, avoiding the inconsistent C.36 shortcut.
        if not mixing: supply=node;ret=max(c.internal_c,2*mean-node)
        emitter_flow=power/(c.water_capacity_kwh_m3k*(supply-ret)) if power else 0.
    elif c.control in ['on_off','bypass']:
        if not mixing:supply=node
        if c.control=='on_off':
            on_power=c.nominal_power_kw*(max(0,supply-c.internal_c)/(c.nominal_emitter_air_delta_k+c.nominal_water_delta_k/2))**c.emitter_exponent if power else 0.
            ret=supply-on_power/(c.water_capacity_kwh_m3k*nominal_flow)
            runtime=c.energy_input_kwh/on_power if power else 0.
            duty=runtime/c.available_hours if c.available_hours else 0.
        else:
            ret=supply-power/(c.water_capacity_kwh_m3k*nominal_flow)
            mean=(supply+ret)/2
            on_power=c.nominal_power_kw*(max(0,mean-c.internal_c)/c.nominal_emitter_air_delta_k)**c.emitter_exponent if power else 0.
            duty=power/on_power if on_power else 0.
            runtime=duty*c.available_hours
        if duty>1+1e-9:
            raise ValueError('Požadovaný provozní cyklus přesahuje dostupnou dobu; požadavek není pokrytý.')
    primary_flow=power/(c.water_capacity_kwh_m3k*(node-ret)) if power else 0.
    if power and (primary_flow<=0 or ret<c.internal_c-1e-9):
        raise ValueError('Provozní podmínky nedávají fyzikálně přípustné vytápění.')
    primary_heat=primary_flow*c.water_capacity_kwh_m3k*(node-ret)*c.available_hours
    distribution_heat=(emitter_flow*c.water_capacity_kwh_m3k*(supply-ret)*runtime
        if c.control=='on_off' else emitter_flow*c.water_capacity_kwh_m3k*(supply-ret)*c.available_hours)
    errors=[abs(primary_heat-c.energy_input_kwh),abs(distribution_heat-c.energy_input_kwh)]
    if max(errors)>1e-8*max(1,c.energy_input_kwh):raise ArithmeticError('Neuzavřená tepelná bilance okruhu.')
    conflicts=[]
    if c.control=='constant_flow':conflicts.append('Czech C.9 prints plus for return temperature; the EPB example uses minus, consistent with water energy conservation.')
    if c.control=='variable_flow' and not mixing:conflicts.append('Unmixed distribution return follows the actual C.32 return to conserve energy; the C.36 shortcut is not silently applied.')
    if c.control=='bypass':conflicts.append('EPB Method_calculation row 219 references a blank cell for mixing; this component uses the declared mixing valve as in C.64/C.65.')
    return dict(control=c.control,average_power_kw=power,nominal_flow_m3_h=nominal_flow,
        required_node_supply_c=required,node_supply_c=node,circuit_return_c=ret,
        circuit_flow_m3_h=primary_flow,distribution_supply_c=supply,distribution_return_c=ret,
        emitter_flow_when_on_m3_h=emitter_flow,power_when_on_kw=on_power,
        runtime_hours=runtime,duty_fraction=duty,mixing_valve_used=mixing,
        automatic_mixing_required=auto_mix,maximum_energy_balance_error_kwh=max(errors),
        source_conflicts=conflicts,source_basis=c.source_basis.model_dump(),
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),implementation_sha256=IMPLEMENTATION_SHA256,
        reviewed_clause_scope='EN 15316-1:2017 annex C.2–C.5; explicit physical treatment of recorded source conflicts',
        full_czech_penb_validated=False,can_issue=False)


def allocate(required,capacities,mode):
    """6.7.1, equations 22–25: supplied and unmet heat, no invented power.

    Capacities are available energies for this interval, not nameplate power.
    The caller must obtain them at the actual temperatures from equipment data.
    """
    if mode not in ['priority','parallel']:raise ValueError('Neznámé pravidlo řazení zdrojů.')
    if not capacities or any(not math.isfinite(x) or x<0 for x in [required,*capacities]):raise ValueError('Neplatná potřeba nebo dostupné energie zdrojů.')
    available=math.fsum(capacities);served=min(required,available)
    if mode=='parallel':values=[served*x/available if available else 0. for x in capacities]
    else:
        left=required;values=[]
        for cap in capacities:
            q=min(left,cap);values.append(q);left-=q
    return values,max(0.,required-math.fsum(values))
