"""EN15316-1:2017 §7 equation33 arithmetic, with explicit input boundaries.

This component does not choose national parameters, allocate shared fuel,
classify heat-pump inputs, or approve a PENB reporting indicator. Those are
separate source/method obligations. No annual thermal result is generated.
"""
from math import fsum, isfinite

LOCATOR = 'ČSN EN15316-1:2018, catalogue505869, §7 pp33–34 equation33'


def _values(values, name):
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError('A nonempty explicit energy series is required: ' + name)
    if any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in values):
        raise ValueError('Energy operands must be finite, nonnegative kWh: ' + name)
    return tuple(values)


def evaluate(*, thermal_output_kwh, electric_output_kwh, energy_input_kwh,
        auxiliary_input_kwh, electric_conversion_factor):
    """Ratio of period sums, with the declared factor applied on both sides.

    The four series belong to ONE explicitly declared subsystem boundary.
    Auxiliary consumption is a physical input, not post-PV grid purchases.
    Choosing which main-source flows are energy_input is outside this pure
    equation component. The factor is required; there is no silent default.
    """
    f = electric_conversion_factor
    if type(f) not in (int, float) or not isfinite(f) or f <= 0:
        raise ValueError('An explicit positive finite electricity conversion factor is required.')
    series = {name: _values(values, name) for name, values in (
        ('thermal_output', thermal_output_kwh), ('electric_output', electric_output_kwh),
        ('energy_input', energy_input_kwh), ('auxiliary_input', auxiliary_input_kwh))}
    if len({len(v) for v in series.values()}) != 1:
        raise ValueError('All energy operands must use the same calculation intervals.')
    totals = {name + '_kwh': fsum(values) for name, values in series.items()}
    numerator = fsum((totals['thermal_output_kwh'], f * totals['electric_output_kwh']))
    denominator = fsum((totals['energy_input_kwh'], f * totals['auxiliary_input_kwh']))
    if not isfinite(numerator) or not isfinite(denominator):
        raise ValueError('Weighted period sums must remain finite.')
    if denominator == 0 and numerator != 0:
        raise ValueError('Positive output with zero declared weighted input has no finite efficiency.')
    eta = numerator / denominator if denominator else None
    return dict(formula_locator=LOCATOR, intervals=len(series['thermal_output']),
        aggregation='ratio_of_period_energy_sums', electric_conversion_factor=f,
        totals=totals, weighted_output_kwh=numerator, weighted_input_kwh=denominator,
        efficiency=eta, status='defined' if eta is not None else 'no_energy_flow',
        chosen_Czech_national_factor_verified=False, subsystem_source_port_binding_verified=False,
        whole_DHW_reporting_indicator_verified=False, annual_thermal_calculation_performed=False,
        source_or_annual_energy_values_modified=False, can_issue=False)
