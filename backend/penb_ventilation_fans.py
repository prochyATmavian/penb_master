"""One shared electrical-power expression; existing service ledger owns energy."""
from .penb_czech import fan_reference_sfp


def per_fan_power_w(flow_m3_h, rated_m3_h, sfp_ws_m3, *, reference=False):
    # Preserve the original systems.calculate arithmetic and reference rule.
    return (fan_reference_sfp(float(flow_m3_h), float(rated_m3_h))['electrical_power_w']
            if reference and rated_m3_h else flow_m3_h*sfp_ws_m3/3600)
