"""EN 15316-1 parallel H/DHW node, separate from storage heat-origin tracing.

The Method A state owns all losses and the single source power budget. This
adapter only assigns committed inputs to technical functions (6.8.3, Eq28).
The Eq17 direct DHW correction bypasses the storage node and remains DHW.
An explicit control decision is needed for charging without an outlet load;
the standard's equal auxiliary split at zero generation is not a rule for
assigning positive stored heat to a future use.
"""
import math
from typing import Annotated, Literal

from pydantic import Field

from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD = 'EN15316-1:2018-6.8.3-parallel-H-DHW-store-node-v1'


class ParallelNodeAllocation(Model):
    method: Literal['EN15316-1:2018-6.8.3-parallel-H-DHW-store-node-v1']
    source_basis: Basis
    no_draw_charge_heating_fraction: Annotated[Number, Field(ge=0, le=1)]


def allocate(physical, port, specification):
    """Allocate one common source's stored charge, not useful heat coverage."""
    heating = physical['heating_output_kwh']
    direct = math.fsum(h['simultaneous_dhw_heat_kwh'] for h in physical['heaters'])
    water = physical['dhw_output_kwh'] - direct + physical['circulation_output_kwh']
    if min(heating, water) < -1e-9:
        raise ArithmeticError('Výstupy společného zásobníku neuzavírají přímý dohřev TV.')
    water = max(0., water)
    total = heating + water
    fraction = heating / total if total else specification.no_draw_charge_heating_fraction
    stored = port['stored_input_heat_kwh']
    charge_heating = stored * fraction
    charge_water = stored - charge_heating
    return charge_heating, charge_water, dict(
        method=METHOD, heating_node_requirement_kwh=heating,
        dhw_node_requirement_kwh=water, heating_fraction=fraction,
        allocation_basis='current_store_outlets' if total else 'declared_no_draw_charging_control',
        direct_dhw_correction_kwh=port['simultaneous_dhw_heat_kwh'],
        source_useful_coverage_inferred=False)
