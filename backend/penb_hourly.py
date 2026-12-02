"""Sensible ISO 52016-1 nodal balance, explicit inputs, no EnergyPlus.

Equations 38–43: air/furniture plus five opaque / two transparent nodes,
backward Euler, surface radiation, operative-temperature ideal control. This
bounded solver is not a complete Czech PENB. Ground, interzone coupling,
latent loads and system performance are deliberately rejected. Source-bound
hourly thermal shutters use explicit states and independently prepared optics.
Six current-edition ISO cases and independent component checks are reported
separately; reproducing EPB demo arithmetic never accepts a normative suite.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal

import numpy as np
from scipy.linalg import lu_factor, lu_solve
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from . import penb_window_shutters
from .penb_temperature_control import TemperatureControl, operator as control_operator, audit as control_audit, IMPLEMENTATION_SHA256 as CONTROL_SHA256
from .epb_arithmetic import Policy, fractions
from .epb_arithmetic import IMPLEMENTATION_SHA256 as ARITHMETIC_SHA256
from .penb_hourly_trace import trace_hour, IMPLEMENTATION_SHA256 as TRACE_SHA256

VERSION = 'iso52016-hourly-outdoor-2'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()+ARITHMETIC_SHA256.encode()+TRACE_SHA256.encode()+CONTROL_SHA256.encode()+penb_window_shutters.IMPLEMENTATION_SHA256.encode()).hexdigest()
MONTH_HOURS = [744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744]


class NodalConductance(Model):
    """An explicit, source-backed four-link opaque network, outer to inner.

    The resistance of the network must equal the supplied surface resistance;
    a prescribed verification network must never silently retain another R.
    """
    conductances_w_m2k: list[float] = Field(min_length=4, max_length=4)
    source_basis: Basis

    @model_validator(mode='after')
    def finite_positive(self):
        if any(not np.isfinite(v) or v <= 0 or v > 1e8 for v in self.conductances_w_m2k):
            raise ValueError('Uzlové vodivosti musí být konečné a kladné.')
        return self


class HourlySurface(Model):
    id: str = Field(min_length=1, max_length=100)
    kind: Literal['opaque', 'window']
    boundary: Literal['outdoors']
    area_m2: float = Field(gt=0, le=1e6)
    resistance_m2k_w: float = Field(gt=0, le=200)
    capacity_j_m2k: float = Field(ge=0, le=1e7)
    mass_class: Literal['I', 'E', 'IE', 'D', 'M']
    solar_absorptance: float = Field(ge=0, le=1)
    # Whole-window effective transmittance, including frame and correction;
    # never apply another implicit 0.9 correction or 25% frame fraction.
    window_solar_transmittance: float = Field(ge=0, le=1)
    solar_plane: str = Field(min_length=1, max_length=100)
    hci_w_m2k: float = Field(gt=0, le=100)
    hri_w_m2k: float = Field(gt=0, le=100)
    hce_w_m2k: float = Field(gt=0, le=500)
    hre_w_m2k: float = Field(gt=0, le=100)
    sky_view: float = Field(ge=0, le=1)
    nodal_conductance: NodalConductance | None = None
    thermal_shutter: penb_window_shutters.ShutterControl | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def supported(self):
        if self.thermal_shutter is not None and (self.kind!='window' or self.boundary!='outdoors'):
            raise ValueError('Hodinová okenice patří pouze venkovní dvouuzlové výplni.')
        if self.nodal_conductance is not None:
            if self.kind != 'opaque':
                raise ValueError('Výslovné čtyři vodivosti patří pouze pětiuzlové neprůsvitné konstrukci.')
            equivalent = sum(1 / h for h in self.nodal_conductance.conductances_w_m2k)
            if not np.isclose(equivalent, self.resistance_m2k_w, rtol=1e-10, atol=1e-12):
                raise ValueError('Odpor konstrukce neodpovídá součtu odporů výslovné uzlové sítě.')
        if self.kind == 'window' and self.capacity_j_m2k != 0:
            raise ValueError('Dvouuzlové okno musí mít nulovou akumulační kapacitu.')
        if self.kind == 'opaque' and self.window_solar_transmittance != 0:
            raise ValueError('Neprůsvitný prvek nemůže propouštět sluneční záření do zóny.')
        return self


class Hour(Model):
    month: int = Field(ge=1, le=12)
    hour_ending: int = Field(ge=1, le=24)
    temperature_c: float = Field(ge=-80, le=80)
    irradiation_w_m2: dict[str, float] = Field(min_length=1, max_length=100)
    heating_setpoint_c: float = Field(ge=-50, le=60)
    cooling_setpoint_c: float = Field(ge=-50, le=80)
    airflow_m3_h: float = Field(ge=0, le=1e7)
    internal_gains_w: float = Field(ge=0, le=1e8)

    @model_validator(mode='after')
    def values(self):
        if self.heating_setpoint_c > self.cooling_setpoint_c:
            raise ValueError('Teplota vytápění nesmí být vyšší než teplota chlazení.')
        if any(not np.isfinite(v) or v < -100 or v > 3000 for v in self.irradiation_w_m2.values()):
            raise ValueError('Ozáření je mimo přípustný numerický rozsah −100 až 3000 W/m².')
        return self


class HourlyZone(Model):
    name: str = Field(min_length=1, max_length=200)
    method: Literal['ISO-52016-1:2017-6.5-sensible']
    scope: Literal['single_zone_outdoor_sensible']
    source_basis: Basis
    temperature_control: TemperatureControl | None = Field(default=None, exclude_if=lambda v: v is None)
    solar_data_policy: Literal['nonnegative', 'signed_published_reference']
    floor_area_m2: float = Field(gt=0, le=1e6)
    air_furniture_capacity_j_m2k: float = Field(gt=0, le=1e7)
    air_capacity_wh_m3k: float = Field(gt=0, le=1)
    internal_convective_fraction: float = Field(ge=0, le=1)
    solar_convective_fraction: float = Field(ge=0, le=1)
    heating_convective_fraction: float = Field(ge=0, le=1)
    cooling_convective_fraction: float = Field(ge=0, le=1)
    heating_capacity_w: float = Field(ge=0, le=1e9)
    cooling_capacity_w: float = Field(ge=0, le=1e9)
    thermal_bridges_w_k: float = Field(ge=-1e7, le=1e7)
    thermal_bridges_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None)
    sky_temperature_difference_k: float = Field(ge=0, le=50)
    initial_temperature_c: float = Field(ge=-50, le=80)
    warmup_hours: Literal[744]
    surfaces: list[HourlySurface] = Field(min_length=1, max_length=100)
    hours: list[Hour] = Field(min_length=9504, max_length=9504)

    @model_validator(mode='after')
    def sequence(self):
        if self.thermal_bridges_w_k < 0:
            if self.thermal_bridges_basis is None:
                raise ValueError('Záporný součet zbytkových tepelných vazeb vyžaduje doloženou rozměrovou konvenci a úplný soupis, nikoli zápornou libovolnou přirážku.')
            exterior_h=math.fsum(s.area_m2/(s.resistance_m2k_w+1/(s.hci_w_m2k+s.hri_w_m2k)
                +1/(s.hce_w_m2k+s.hre_w_m2k)) for s in self.surfaces
                if s.boundary=='outdoors' and s.hce_w_m2k+s.hre_w_m2k>0)
            if exterior_h + self.thermal_bridges_w_k <= 0:
                raise ValueError('Plošné a zbytkové příspěvky venkovní obálky dávají nekladný celkový prostup; rozpor se neopravuje ořezáním záporného ψ nebo χ.')
            controls=[s for s in self.surfaces if s.thermal_shutter is not None]
            if controls:
                hourly_h=np.full(8760,exterior_h+self.thermal_bridges_w_k)
                for s in controls:
                    films=1/(s.hci_w_m2k+s.hri_w_m2k)+1/(s.hce_w_m2k+s.hre_w_m2k)
                    delta=s.area_m2*(1/(s.resistance_m2k_w+films+s.thermal_shutter.additional_resistance_m2k_w)-1/(s.resistance_m2k_w+films))
                    hourly_h+=np.asarray(s.thermal_shutter.closed_hours)*delta
                if np.min(hourly_h)<=0:
                    raise ValueError('Záporné tepelné vazby dávají při skutečném hodinovém uzavření okenic nekladný celkový venkovní prostup.')
        if len({s.id for s in self.surfaces}) != len(self.surfaces):
            raise ValueError('Identifikátory povrchů musí být jedinečné.')
        months = [12] * 744 + [m for m, n in enumerate(MONTH_HOURS, 1) for _ in range(n)]
        planes = {s.solar_plane for s in self.surfaces}
        for n, (h, m) in enumerate(zip(self.hours, months)):
            if h.month != m or h.hour_ending != n % 24 + 1:
                raise ValueError(f'Nesouvislá časová osa v hodině {n + 1}; vyžaduje 744 h prosince + 8760 h roku bez DST.')
            if planes - h.irradiation_w_m2.keys():
                raise ValueError(f'Chybí ozáření roviny v hodině {n + 1}.')
            if self.solar_data_policy == 'nonnegative' and any(v < 0 for v in h.irradiation_w_m2.values()):
                raise ValueError(f'Záporné ozáření v hodině {n + 1}.')
        # The diffuse area-weighted radiation model used by this bounded solver
        # has been validated only for a common internal radiative coefficient.
        if self.surfaces and len({s.hri_w_m2k for s in self.surfaces}) != 1:
            raise ValueError('Tento ověřovaný rozsah vyžaduje společné hri všech povrchů.')
        return self


def _nodes(surface):
    if surface.kind == 'window':
        return np.zeros(2), np.array([1 / surface.resistance_m2k_w])
    distribution = dict(I=[0, 0, 0, 0, 1], E=[1, 0, 0, 0, 0],
        IE=[.5, 0, 0, 0, .5], D=[.125, .25, .25, .25, .125], M=[0, 0, 1, 0, 0])
    explicit = getattr(surface, 'nodal_conductance', None)
    conductance = (np.array(explicit.conductances_w_m2k) if explicit is not None
                   else np.array([6, 3, 3, 6]) / surface.resistance_m2k_w)
    return surface.capacity_j_m2k * np.array(distribution[surface.mass_class]), conductance


def calculate(case: HourlyZone, *, include_hourly=True, arithmetic_policy:Policy='conservative_binary64', trace_hours=()):
    """Net surface areas and effective optical properties must be explicit.

    All matrix rows use W/K. No singular-matrix regularization, diagonal
    modification, fallback weather, or hidden schedule/thermal assumptions.
    """
    if (not isinstance(trace_hours, (list, tuple)) or len(trace_hours) > 48
            or any(type(h) is not int or not 0 <= h < 8760 for h in trace_hours)
            or len(set(trace_hours)) != len(trace_hours)):
        raise ValueError('Audit přijímá nejvýše 48 různých hodin roku s indexy 0 až 8759.')
    selected_trace_hours = set(trace_hours)
    traces = []
    surfaces = case.surfaces
    area = sum(s.area_m2 for s in surfaces)
    sizes = [2 if s.kind == 'window' else 5 for s in surfaces]
    first = np.r_[1, 1 + np.cumsum(sizes)[:-1]]
    last = first + np.array(sizes) - 1
    count = 1 + sum(sizes)
    capacity = np.zeros(count)
    capacity[0] = case.floor_area_m2 * case.air_furniture_capacity_j_m2k
    base = np.zeros((count, count))
    for s, start, end in zip(surfaces, first, last):
        kappa, conductance = _nodes(s)
        capacity[start:end + 1] = s.area_m2 * kappa
        for p, h in enumerate(s.area_m2 * conductance):
            a, b = start + p, start + p + 1
            base[a, a] += h
            base[b, b] += h
            base[a, b] -= h
            base[b, a] -= h
        ci = s.area_m2 * s.hci_w_m2k
        base[0, 0] += ci
        base[0, end] -= ci
        base[end, 0] -= ci
        base[end, end] += ci + s.area_m2 * s.hri_w_m2k
        for other, other_end in zip(surfaces, last):
            base[end, other_end] -= s.area_m2 * s.hri_w_m2k * other.area_m2 / area
        base[start, start] += s.area_m2 * (s.hce_w_m2k + s.hre_w_m2k)
    capacity_dt = capacity / 3600
    base[np.diag_indices(count)] += capacity_dt
    base[0, 0] += case.thermal_bridges_w_k
    operative = np.zeros(count)
    operative[0] = .5
    for s, end in zip(surfaces, last):
        operative[end] = .5 * s.area_m2 / area

    control = control_operator(operative, case.temperature_control)

    def gain_vector(convective_fraction,*,internal=False):
        convective_fraction,radiant_fraction=fractions(convective_fraction,arithmetic_policy,internal=internal)
        v = np.zeros(count)
        v[0] = convective_fraction
        for s, end in zip(surfaces, last):
            v[end] = radiant_fraction * s.area_m2 / area
        return v

    gint = gain_vector(case.internal_convective_fraction,internal=True)
    gsol = gain_vector(case.solar_convective_fraction)
    gh = gain_vector(case.heating_convective_fraction)
    gc = gain_vector(case.cooling_convective_fraction)
    old = np.full(count, case.initial_temperature_c, dtype=float)
    # Cache only consecutive identical ventilation matrices, bounded memory.
    previous_hve = None
    previous_shutter=None
    shutter_bindings=[(s,start,end) for s,start,end in zip(surfaces,first,last) if s.thermal_shutter is not None]
    hours = []
    monthly = [dict(month=m, heating_need_kwh=0., cooling_need_kwh=0.) for m in range(1, 13)]
    max_residual = 0.
    balance = {key: 0. for key in ['heating_kwh', 'cooling_kwh', 'internal_gains_kwh',
        'transmitted_solar_kwh', 'external_boundary_net_kwh', 'storage_change_kwh','source_arithmetic_roundoff_kwh']}
    max_physical_error = 0.
    max_source_roundoff=0.
    for n, hour in enumerate(case.hours):
        hve = hour.airflow_m3_h * case.air_capacity_wh_m3k
        shutter_changes=penb_window_shutters.matrix_deltas(shutter_bindings,n)
        if hve != previous_hve or shutter_changes!=previous_shutter:
            matrix = base.copy()
            penb_window_shutters.apply(matrix,shutter_changes)
            matrix[0, 0] += hve
            factor = lu_factor(matrix)
            response_h = lu_solve(factor, gh)
            response_c = lu_solve(factor, gc)
            sensitivity_h = control @ response_h
            sensitivity_c = control @ response_c
            previous_shutter=shutter_changes
            if sensitivity_h <= 0 or sensitivity_c <= 0:
                raise ValueError('Nekladná odezva zóny na tepelný výkon.')
            previous_hve = hve
        transmitted = sum(s.area_m2 * s.window_solar_transmittance * hour.irradiation_w_m2[s.solar_plane] for s in surfaces)
        rhs = capacity_dt * old + gint * hour.internal_gains_w + gsol * transmitted
        rhs[0] += (hve + case.thermal_bridges_w_k) * hour.temperature_c
        for s, start in zip(surfaces, first):
            rhs[start] += s.area_m2 * ((s.hce_w_m2k + s.hre_w_m2k) * hour.temperature_c
                - s.sky_view * s.hre_w_m2k * case.sky_temperature_difference_k
                + s.solar_absorptance * hour.irradiation_w_m2[s.solar_plane])
        free = lu_solve(factor, rhs)
        top_free = control @ free
        power = 0.
        actual = free
        unit = gh
        if top_free < hour.heating_setpoint_c:
            power = min(case.heating_capacity_w, (hour.heating_setpoint_c - top_free) / sensitivity_h)
            actual = free + response_h * power
        elif top_free > hour.cooling_setpoint_c:
            power = max(-case.cooling_capacity_w, (hour.cooling_setpoint_c - top_free) / sensitivity_c)
            actual = free + response_c * power
            unit = gc
        residual = float(np.max(np.abs(matrix @ actual - rhs - unit * power)))
        max_residual = max(max_residual, residual)
        if not np.isfinite(actual).all() or residual > 1e-4:
            raise ArithmeticError(f'Neuzavřená numerická bilance v hodině {n + 1}: {residual} W.')
        storage = float(capacity @ (actual - old)) / 3600
        external = (hve + case.thermal_bridges_w_k) * (hour.temperature_c - actual[0])
        for s, start in zip(surfaces, first):
            external += s.area_m2 * ((s.hce_w_m2k + s.hre_w_m2k) * (hour.temperature_c - actual[start])
                - s.sky_view * s.hre_w_m2k * case.sky_temperature_difference_k
                + s.solar_absorptance * hour.irradiation_w_m2[s.solar_plane])
        source_roundoff=(float(np.sum(gint))-1)*hour.internal_gains_w+(float(np.sum(gsol))-1)*transmitted+(float(np.sum(unit))-1)*power
        max_source_roundoff=max(max_source_roundoff,abs(source_roundoff))
        physical_error = abs(storage - external - hour.internal_gains_w - transmitted - power-source_roundoff)
        max_physical_error = max(max_physical_error, physical_error)
        if physical_error > 1e-4:
            raise ArithmeticError(f'Neuzavřená celková tepelná bilance v hodině {n + 1}: {physical_error} W.')
        annual_hour_index = n - case.warmup_hours
        if annual_hour_index in selected_trace_hours:
            trace = trace_hour(case=case, hour=hour, annual_hour_index=annual_hour_index,
                surfaces=surfaces, first=first, last=last, capacity=capacity, old=old,
                actual=actual, power=power,
                fractions_internal=fractions(case.internal_convective_fraction, arithmetic_policy, internal=True),
                fractions_solar=fractions(case.solar_convective_fraction, arithmetic_policy),
                fractions_hvac=fractions(case.heating_convective_fraction if power >= 0 else case.cooling_convective_fraction, arithmetic_policy))
            if trace['maximum_node_balance_error_w'] > 1e-4:
                raise ArithmeticError(f'Neuzavřený nezávislý audit uzlů v hodině {annual_hour_index}: {trace["maximum_node_balance_error_w"]} W.')
            traces.append(trace)
        old = actual
        if n < case.warmup_hours:
            continue
        row = dict(power_w=float(power), operative_temperature_c=float(operative @ actual),
            air_temperature_c=float(actual[0]), radiant_temperature_c=float(2 * operative @ actual - actual[0]))
        if case.temperature_control is not None:
            row['controlled_temperature_c'] = float(control @ actual)
        hours.append(row)
        for key, value in dict(heating_kwh=max(0, power), cooling_kwh=max(0, -power),
            internal_gains_kwh=hour.internal_gains_w, transmitted_solar_kwh=transmitted,
            external_boundary_net_kwh=external, storage_change_kwh=storage,source_arithmetic_roundoff_kwh=source_roundoff).items():
            balance[key] += value / 1000
        monthly[hour.month - 1]['heating_need_kwh'] += max(0, power) / 1000
        monthly[hour.month - 1]['cooling_need_kwh'] += max(0, -power) / 1000
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256((case.model_dump_json()+arithmetic_policy).encode()).hexdigest(),
        arithmetic_policy=arithmetic_policy,maximum_source_arithmetic_roundoff_w=max_source_roundoff,
        energyplus_used=False, can_issue=False, full_czech_penb_validated=False,
        scope=case.scope, source_basis=case.source_basis.model_dump(),
        **(dict(temperature_control_audit=control_audit(case.temperature_control)) if case.temperature_control is not None else {}),
        solar_data_policy=case.solar_data_policy,
        negative_irradiance_values=sum(v < 0 for h in case.hours for v in h.irradiation_w_m2.values()),
        annual_heating_need_kwh=sum(m['heating_need_kwh'] for m in monthly),
        annual_cooling_need_kwh=sum(m['cooling_need_kwh'] for m in monthly),
        maximum_matrix_residual_w=max_residual, monthly=monthly,
        maximum_whole_zone_balance_error_w=float(max_physical_error), annual_balance=balance,
        **(dict(nodal_trace=traces) if selected_trace_hours else {}),
        **(dict(hourly=hours) if include_hourly else {}),
        limitations=['One zone, explicit outdoor boundaries only; no ground or interzone model.',
            'Sensible loads only; source-bound thermal shutters supported, no latent loads or system performance.',
            'Not a complete Czech reference building, PENB or legal issuance.'])
