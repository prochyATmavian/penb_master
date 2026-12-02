"""Several DC array planes feeding a shared inverter and one storage/dispatch point."""
import csv
import math
from pathlib import Path

import numpy as np
from pydantic import Field

from .models import Model


class ArrayPlane(Model):
    id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    capacity_kwp: float = Field(gt=0, le=100000)
    azimuth_deg: float = Field(ge=0, lt=360)
    tilt_deg: float = Field(ge=0, le=90)
    irradiance_retained_fraction: float | None = Field(default=None,gt=0,le=1,exclude_if=lambda v:v is None)
    basis: str = Field(min_length=3, max_length=500)


def solar_planes(pv):
    if not pv.array_planes:
        return {'PV': dict(azimuth_deg=pv.azimuth_deg, tilt_deg=pv.tilt_deg)}
    return {'PV_'+p.id: dict(azimuth_deg=p.azimuth_deg, tilt_deg=p.tilt_deg) for p in pv.array_planes}


def service_inputs(pv, irradiance):
    if not pv.array_planes:
        return {'pv_irradiation_w_m2': irradiance['PV']}
    arrays = []
    for p in pv.array_planes:
        flux = np.asarray(irradiance['PV_'+p.id], dtype=float)
        if flux.shape != (8760,) or not np.isfinite(flux).all() or np.any(flux < 0):
            raise ValueError('Pole FVE vyžaduje 8760 nezáporných hodin ozáření na vlastní rovině.')
        spec = pv.normative_production
        if spec is None:
            if p.irradiance_retained_fraction is not None:
                raise ValueError('Činitel stínění pole musí být použit ve zvolené metodě.')
            arrays.append(dict(**p.model_dump(), irradiance_w_m2=flux.tolist(),
                               before_inverter_kwh=(flux*p.capacity_kwp*pv.performance_ratio/1000).tolist()))
            continue
        from . import penb_pv15316
        if spec.shading == 'documented_absent' and p.irradiance_retained_fraction not in (None,1.):
            raise ValueError('Doložená absence stínění odporuje ztrátě ozáření pole.')
        usable = flux * (p.irradiance_retained_fraction or 1.)
        basis = spec.source_basis.model_copy(update={'locator':p.basis})
        proof = penb_pv15316.calculate(penb_pv15316.PVProduction(method='hourly',
            source_basis=basis,peak_power=penb_pv15316.PeakPower(source_basis=basis,peak_power_kw=p.capacity_kwp),
            performance=spec.performance,shading=spec.shading,azimuth_deg=p.azimuth_deg,
            tilt_deg=p.tilt_deg,irradiation_kwh_m2=(usable/1000).tolist()))
        arrays.append(dict(**p.model_dump(),irradiance_w_m2=usable.tolist(),
            normative_net_kwh=proof['series']['production_kwh'],annual_net_kwh=proof['period_total_kwh'],
            equation=proof['equation'],implementation_sha256=proof['implementation_sha256']))
    # The legacy dispatch takes mean irradiance. For a common linear PR this
    # yields exactly sum(P_DC) before its single shared inverter limit.
    weighted = np.average([a['irradiance_w_m2'] for a in arrays], axis=0,
                          weights=[a['capacity_kwp'] for a in arrays])
    return dict(pv_irradiation_w_m2=weighted.tolist(), pv_array_planes=arrays,
                pv_common_inverter_kw=pv.inverter_kw)


def write_export(directory, services):
    arrays = services.get('pv_array_planes', [])
    if not arrays:
        return
    with (Path(directory)/'pv-arrays-hourly.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if 'normative_net_kwh' in arrays[0]:
            writer.writerow(['hour']+[a['id']+'_net_kWh' for a in arrays]+['total_method6_net_kWh'])
            for h, values in enumerate(zip(*(a['normative_net_kwh'] for a in arrays),strict=True),1):
                writer.writerow([h,*values,math.fsum(values)])
            return
        writer.writerow(['hour'] + [f"{a['id']}_before_inverter_kWh" for a in arrays] +
                        ['shared_inverter_output_kWh'])
        for h, values in enumerate(zip(*(a['before_inverter_kwh'] for a in arrays), strict=True), 1):
            writer.writerow([h, *values, min(services['pv_common_inverter_kw'], math.fsum(values))])
