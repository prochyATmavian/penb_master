"""Component-weighted internal gains; explicit lighting input, no new defaults.

The legacy project convention sends 40% of every internal gain to air.
An explicitly documented lighting split changes only that component. This
arithmetic is not a new Czech normative lighting or recoverable-loss rule.
"""
import math
from numbers import Real

LEGACY_CONVECTIVE_FRACTION = .4
METHOD = 'explicit-component-weighted-internal-gains-1'


def _nonnegative(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or value < 0:
        raise ValueError('Složky vnitřních zisků musí být konečná nezáporná čísla.')
    return float(value)


def lighting_fraction(total_w, lighting_heat_w, fraction):
    """Return the hourly override, or None for the unchanged legacy path.

total_w already contains lighting HEAT, not all lighting electricity. Using
.4*total + (fL-.4)*lighting avoids a second heat-efficiency correction.
"""
    total = _nonnegative(total_w); light = _nonnegative(lighting_heat_w)
    fraction = _nonnegative(fraction)
    if fraction > 1 or light > total:
        raise ValueError('Podíl zisků je mimo0–1 nebo teplo osvětlení překračuje celkové zisky.')
    if fraction == LEGACY_CONVECTIVE_FRACTION:
        return None
    return (LEGACY_CONVECTIVE_FRACTION*total +
            (fraction-LEGACY_CONVECTIVE_FRACTION)*light)/total if total else 0.


def with_recoverable(base_total_w, base_fraction, recoverable_w):
    """Preserve the existing 40% split of subsequently added system heat.

None keeps the old zone-wide path byte-for-byte at the hourly level. An
explicit base override needs dilution by the independent recovered gain;
otherwise adding R would incorrectly give R the lighting-weighted fraction.
"""
    if base_fraction is None:
        return None
    total = _nonnegative(base_total_w); recovery = _nonnegative(recoverable_w)
    fraction = _nonnegative(base_fraction)
    if fraction > 1:
        raise ValueError('Konvektivní podíl vnitřních zisků je mimo0–1.')
    if not recovery:
        return fraction
    return (total*fraction+LEGACY_CONVECTIVE_FRACTION*recovery)/(total+recovery)


def audit(base_gains_w, lighting_kwh, *, lighting_heat_fraction,
          lighting_convective_fraction, source_basis, reference=False):
    """Compact source ledger; existing service arrays remain the operands."""
    if len(base_gains_w) != len(lighting_kwh) or not len(base_gains_w):
        raise ValueError('Audit vnitřních zisků vyžaduje shodné neprázdné hodinové řady.')
    convective = []; light_total = []; fractions = []
    for total, electricity in zip(base_gains_w, lighting_kwh):
        light = _nonnegative(electricity)*1000*lighting_heat_fraction
        fraction = lighting_fraction(total, light, lighting_convective_fraction)
        convective.append(total*(LEGACY_CONVECTIVE_FRACTION if fraction is None else fraction))
        light_total.append(light)
        fractions.append(LEGACY_CONVECTIVE_FRACTION if fraction is None else fraction)
    total = math.fsum(base_gains_w); convection = math.fsum(convective)
    return dict(method=METHOD, lighting_convective_fraction=lighting_convective_fraction,
        lighting_gain_fraction_basis=source_basis.model_dump(mode='json') if source_basis is not None else None,
        nonlighting_convective_fraction=LEGACY_CONVECTIVE_FRACTION,
        recoverable_convective_fraction=LEGACY_CONVECTIVE_FRACTION,
        lighting_heat_fraction=lighting_heat_fraction,
        hourly_override_used=lighting_convective_fraction != LEGACY_CONVECTIVE_FRACTION,
        hours=len(base_gains_w), zero_base_gain_hours=sum(v == 0 for v in base_gains_w),
        effective_fraction_min=min(fractions), effective_fraction_max=max(fractions),
        annual_base_heat_kwh=total/1000,
        annual_lighting_heat_kwh=math.fsum(light_total)/1000,
        annual_nonlighting_heat_kwh=(total-math.fsum(light_total))/1000,
        annual_base_convective_heat_kwh=convection/1000,
        annual_base_radiant_heat_kwh=(total-convection)/1000,
        operands='Existing services.zones base_internal_gains_w and lighting_kwh; reference uses reference_lighting_kwh and its independently replaced base gain.',
        equation='C=.4*(G-Lheat)+fL*Lheat; F=C/G; zero G uses0 for an explicit override. Added recoverable heat retains .4.',
        reference_lighting_recomputed=reference,
        default_basis='Existing uniform40% compatibility convention; no new national normative default established.',
        full_normative_validation=False)
