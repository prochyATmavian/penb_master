"""Local EPB spreadsheet research route; never a Czech PENB receipt.

Original nodal implementation with explicit slab and internal-mass boundaries.
The source-style secant control is bounded to six evaluations per hour. Source
workbooks stay unmodified; no VBA, external links, Excel or EnergyPlus executes.
"""
import hashlib
import json
import importlib.metadata
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.linalg import lu_factor, lu_solve

from . import epb_ground,penb_ground_allocation
from . import penb_window_shutters
from .penb_hourly import HourlySurface, HourlyZone, _nodes, MONTH_HOURS
from .penb_temperature_control import operator as control_operator, audit as control_audit
from .models import Model
from .epb_arithmetic import Policy, fractions

VERSION = 'epb-center-research-1'
RUNTIME = {name:importlib.metadata.version(name) for name in ['numpy','scipy','pydantic']}
IMPLEMENTATION_SHA256 = hashlib.sha256(b''.join((Path(__file__).parent/name).read_bytes()
    for name in ['epb_research.py','epb_ground.py','penb_ground_allocation.py','penb_hourly.py','penb_temperature_control.py','epb_arithmetic.py','models.py','penb_window_shutters.py'])+json.dumps(RUNTIME,sort_keys=True).encode()).hexdigest()


class Surface(HourlySurface):
    boundary: Literal['outdoors', 'ground', 'internal_mass']
    hce_w_m2k: float = Field(ge=0, le=500)
    hre_w_m2k: float = Field(ge=0, le=100)

    @model_validator(mode='after')
    def boundary_values(self):
        if self.boundary != 'outdoors' and (self.kind != 'opaque' or self.sky_view or self.solar_absorptance or self.window_solar_transmittance):
            raise ValueError('Zemina a vnitřní hmota jsou neprůsvitné a nemají venkovní solární ani oblohové zisky.')
        if self.boundary != 'ground' and self.hce_w_m2k + self.hre_w_m2k <= 0:
            raise ValueError('Chybí přestup na druhé straně prvku.')
        return self


class Zone(HourlyZone):
    method: Literal['EPB-Center-3.00-research']
    scope: Literal['single_zone_sensible_with_slab_and_internal_mass']
    surfaces: list[Surface] = Field(min_length=1, max_length=100)
    ground: penb_ground_allocation.AllocatedSlab | epb_ground.ISOSlab | epb_ground.Slab | None = None

    @model_validator(mode='after')
    def ground_boundary(self):
        slabs = [s for s in self.surfaces if s.boundary == 'ground']
        if bool(slabs) != bool(self.ground) or len(slabs) > 1:
            raise ValueError('Pro jednu desku na zemině je nutný právě jeden výslovný model zeminy.')
        if slabs and abs(slabs[0].area_m2 - self.ground.area_m2) > 1e-7:
            raise ValueError('Plocha zeminy se liší od plochy podlahy.')
        if slabs:
            # Input layers remain physical even when the hourly source selects
            # an effective nodal resistance. The EPB spreadsheet reproduction
            # retains its original effective-surface input convention.
            expected_r=(self.ground.floor_resistance_m2k_w
                if isinstance(self.ground,(epb_ground.ISOSlab,penb_ground_allocation.AllocatedSlab))
                else epb_ground.calculate(self.ground)['nodal_floor_resistance_m2k_w'])
            if abs(slabs[0].resistance_m2k_w-expected_r)>1e-7:
                raise ValueError('Odpor podlahového prvku neodpovídá deklarované fyzické konstrukci nebo výslovné reprodukční větvi EPB.')
        if slabs and isinstance(self.ground,(epb_ground.ISOSlab,penb_ground_allocation.AllocatedSlab)):
            if self.ground.floor_resistance_m2k_w<=0:
                raise ValueError('Hodinová uzlová vazba vyžaduje kladný odpor podlahových vrstev; nulový odpor podporuje zatím jen samostatný ustálený komponent.')
            rsi=1/(slabs[0].hci_w_m2k+slabs[0].hri_w_m2k)
            specified=getattr(self.ground,'hourly_interior_surface_resistance_m2k_w',None)
            if specified is None:specified=self.ground.interior_surface_resistance_m2k_w
            if abs(rsi-specified)>1e-9:
                raise ValueError('Rsi virtuální vrstvy musí odpovídat skutečnému vnitřnímu přestupu hodinového modelu.')
        return self


def calculate(case: Zone, *, include_hourly=False,arithmetic_policy:Policy='conservative_binary64'):
    surfaces = case.surfaces
    area = sum(s.area_m2 for s in surfaces)
    sizes = [2 if s.kind == 'window' else 5 for s in surfaces]
    first = np.r_[1, 1 + np.cumsum(sizes)[:-1]]
    last = first + np.array(sizes) - 1
    count = 1 + sum(sizes)
    ground = epb_ground.calculate(case.ground) if case.ground else None
    capacity = np.zeros(count)
    capacity[0] = case.floor_area_m2 * case.air_furniture_capacity_j_m2k
    base = np.zeros((count, count))
    outside_coefficients = []
    for s, start, end in zip(surfaces, first, last):
        if s.boundary == 'ground':
            r = ground['nodal_floor_resistance_m2k_w']
            rg = ground['half_metre_ground_resistance_m2k_w']
            weights = dict(I=[0,0,1], E=[1,0,0], IE=[.5,0,.5], D=[.25,.5,.25], M=[0,1,0])[s.mass_class]
            kappa = np.r_[0., ground['half_metre_ground_capacity_j_m2k'], np.array(weights) * s.capacity_j_m2k]
            conductance = np.array([2 / rg, 1 / (r / 4 + rg / 2), 2 / r, 4 / r])
            outside = 1 / ground['virtual_layer_resistance_m2k_w']
        else:
            kappa, conductance = _nodes(s)
            outside = s.hce_w_m2k + s.hre_w_m2k
        outside_coefficients.append(outside)
        capacity[start:end+1] = s.area_m2 * kappa
        for index, conduct in enumerate(s.area_m2 * conductance):
            left, right = start + index, start + index + 1
            base[left, left] += conduct; base[right, right] += conduct
            base[left, right] -= conduct; base[right, left] -= conduct
        ci = s.area_m2 * s.hci_w_m2k
        base[0, 0] += ci; base[0, end] -= ci
        base[end, 0] -= ci
        base[end, end] += ci + s.area_m2 * s.hri_w_m2k
        for other, other_end in zip(surfaces, last):
            base[end, other_end] -= s.area_m2 * s.hri_w_m2k * other.area_m2 / area
        base[start, start] += s.area_m2 * outside
    capacity_dt = capacity / 3600
    base[np.diag_indices(count)] += capacity_dt
    base[0, 0] += case.thermal_bridges_w_k
    operative = np.zeros(count); operative[0] = .5
    for s, end in zip(surfaces, last): operative[end] = .5 * s.area_m2 / area

    control = control_operator(operative, case.temperature_control)

    def gain(fraction,*,internal=False):
        fraction,radiant_fraction=fractions(fraction,arithmetic_policy,internal=internal)
        vector = np.zeros(count); vector[0] = fraction
        for s, end in zip(surfaces, last): vector[end] = radiant_fraction * s.area_m2 / area
        return vector

    # Excel declares these input fractions and the sky difference as Single.
    # The choice is documented by the source, not fitted to expected outputs.
    gint = gain(float(np.float32(case.internal_convective_fraction)),internal=True)
    gsol = gain(float(np.float32(case.solar_convective_fraction)))
    gh = gain(float(np.float32(case.heating_convective_fraction)))
    gc = gain(float(np.float32(case.cooling_convective_fraction)))
    sky_delta = float(np.float32(case.sky_temperature_difference_k))
    old = np.full(count, case.initial_temperature_c, dtype=float)
    previous_hve = None
    previous_shutter=None
    shutter_bindings=[(s,start,end) for s,start,end in zip(surfaces,first,last) if s.thermal_shutter is not None]
    previous_operative = 0.  # EPB macro's initial Variant value; December is warm-up.
    rows = []
    monthly = [dict(month=m, heating_need_kwh=0., cooling_need_kwh=0.) for m in range(1,13)]
    max_matrix_error = 0.; max_balance_error = 0.
    balance = {key:0. for key in ['heating_kwh','cooling_kwh','internal_gains_kwh',
        'transmitted_solar_kwh','external_boundary_net_kwh','internal_mass_boundary_net_kwh','storage_change_kwh','source_arithmetic_roundoff_kwh']}
    max_source_roundoff=0.
    for n, hour in enumerate(case.hours):
        hve = hour.airflow_m3_h * case.air_capacity_wh_m3k
        shutter_changes=penb_window_shutters.matrix_deltas(shutter_bindings,n)
        if previous_hve != hve or shutter_changes!=previous_shutter:
            matrix = base.copy(); matrix[0,0] += hve
            penb_window_shutters.apply(matrix,shutter_changes)
            factor = lu_factor(matrix); previous_hve = hve
            previous_shutter=shutter_changes
        transmitted = sum(s.area_m2 * s.window_solar_transmittance * hour.irradiation_w_m2[s.solar_plane]
                          for s in surfaces if s.boundary == 'outdoors')
        constant = capacity_dt * old + gint * hour.internal_gains_w + gsol * transmitted
        constant[0] += (hve + case.thermal_bridges_w_k) * hour.temperature_c
        power = 0.; previous_trial = None
        for iteration in range(6):
            rhs = constant.copy()
            boundary_values = []
            for s, start, coefficient in zip(surfaces, first, outside_coefficients):
                if s.boundary == 'ground':
                    temperature = ground['monthly'][hour.month-1]['virtual_temperature_c']; extra = 0.
                elif s.boundary == 'internal_mass':
                    temperature = previous_operative; extra = 0.
                else:
                    temperature = hour.temperature_c
                    extra = -s.sky_view * s.hre_w_m2k * sky_delta + s.solar_absorptance * hour.irradiation_w_m2[s.solar_plane]
                boundary_values.append((temperature, extra))
                rhs[start] += s.area_m2 * (coefficient * temperature + extra)
            unit = gh if power > 0 else gc
            actual = lu_solve(factor, rhs + unit * power)
            temperature = float(control @ actual)
            previous_operative = float(operative @ actual)
            if iteration == 0:
                if temperature < hour.heating_setpoint_c and case.heating_capacity_w > 0:
                    next_power = case.heating_capacity_w
                elif temperature > hour.cooling_setpoint_c and case.cooling_capacity_w > 0:
                    next_power = -case.cooling_capacity_w
                else: break
            elif iteration < 5 and abs(temperature - previous_trial[1]) > .2 and power != 0:
                setpoint = hour.heating_setpoint_c if power > 0 else hour.cooling_setpoint_c
                next_power = power + (previous_trial[0] - power) * (setpoint - temperature) / (previous_trial[1] - temperature)
                next_power = min(case.heating_capacity_w, max(-case.cooling_capacity_w, next_power))
            else: break
            previous_trial = (power, temperature)
            # Phi_HC_ld_calc is Double in the source; only the capacity limits
            # and the explicitly listed fractions use Single.
            power = float(next_power)
        residual = float(np.max(np.abs(matrix @ actual - rhs - unit * power)))
        storage = float(capacity @ (actual - old)) / 3600
        external = (hve + case.thermal_bridges_w_k) * (hour.temperature_c - actual[0])
        internal_mass_flux = 0.
        for s, start, coefficient, (temperature, extra) in zip(surfaces, first, outside_coefficients, boundary_values):
            flux = s.area_m2 * (coefficient * (temperature - actual[start]) + extra)
            if s.boundary == 'internal_mass': internal_mass_flux += flux
            else: external += flux
        source_roundoff=(float(np.sum(gint))-1)*hour.internal_gains_w+(float(np.sum(gsol))-1)*transmitted+(float(np.sum(unit))-1)*power
        max_source_roundoff=max(max_source_roundoff,abs(source_roundoff))
        error = abs(storage - external - internal_mass_flux - hour.internal_gains_w - transmitted - power-source_roundoff)
        max_matrix_error = max(max_matrix_error, residual); max_balance_error = max(max_balance_error, error)
        if not np.isfinite(actual).all() or residual > 1e-4 or error > 1e-4:
            raise ArithmeticError(f'Neuzavřená EPB bilance v hodině {n+1}: matice {residual} W, energie {error} W.')
        old = actual
        if n < 744: continue
        rows.append(dict(power_w=float(power), operative_temperature_c=float(operative @ actual),
            air_temperature_c=float(actual[0]), radiant_temperature_c=float(2 * operative @ actual - actual[0]),
            **(dict(controlled_temperature_c=float(control @ actual)) if case.temperature_control is not None else {})))
        monthly[hour.month-1]['heating_need_kwh'] += max(0,power) / 1000
        monthly[hour.month-1]['cooling_need_kwh'] += max(0,-power) / 1000
        for key, value in dict(heating_kwh=max(0,power), cooling_kwh=max(0,-power),
            internal_gains_kwh=hour.internal_gains_w, transmitted_solar_kwh=transmitted,
            external_boundary_net_kwh=external, internal_mass_boundary_net_kwh=internal_mass_flux,
            storage_change_kwh=storage,source_arithmetic_roundoff_kwh=source_roundoff).items(): balance[key] += value / 1000
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,runtime=RUNTIME,
        input_sha256=hashlib.sha256((case.model_dump_json()+arithmetic_policy).encode()).hexdigest(),
        arithmetic_policy=arithmetic_policy,maximum_source_arithmetic_roundoff_w=max_source_roundoff,
        source_basis=case.source_basis.model_dump(), scope=case.scope,
        **(dict(temperature_control_audit=control_audit(case.temperature_control)) if case.temperature_control is not None else {}),
        annual_heating_need_kwh=sum(x['heating_need_kwh'] for x in monthly),
        annual_cooling_need_kwh=sum(x['cooling_need_kwh'] for x in monthly), monthly=monthly,
        maximum_matrix_residual_w=max_matrix_error, maximum_whole_zone_balance_error_w=max_balance_error,
        annual_balance=balance, ground=ground, hours_calculated=8760, warmup_hours=744,
        hourly=rows if include_hourly else None, energyplus_used=False, excel_or_vba_executed=False,
        solar_data_policy=case.solar_data_policy,
        negative_irradiance_values=sum(v < 0 for h in case.hours for v in h.irradiation_w_m2.values()),
        can_issue=False, full_czech_penb_validated=False,
        warnings=['Výzkumný přepočet postupů tabulek EPB Center; nejde o český PENB.',
            'Vnitřní hmota používá postup PART sešitu s operativní teplotou stejné zóny; není to propojení samostatných místností.',
            'Dodaná energie soustav, TUV, FVE a česká referenční budova nejsou součástí této tepelné bilance.']
            + (ground['warnings'] if ground else []))
