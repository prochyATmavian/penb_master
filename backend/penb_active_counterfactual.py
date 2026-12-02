"""Source-bound witness for the independently solved no-gain AHU case.

Re-predicting a return-dependent AHU changes the derived supply port.  The
ordinary no-gain input hash must not be substituted for that attained input.
This check repeats the air calculation, not the thermal solver or its tests.
"""
from copy import deepcopy

from . import epb_building
from . import penb_active_composition as composition
from . import penb_active_systems as designs
from . import penb_active_ahu_models as ports
from . import penb_detailed_ahu_models as detailed

METHOD = 'source-bound-repredicted-no-interior-gain-AHU-v1'


def capture(original, current, thermal, applied, active, services):
    return dict(method=METHOD, role='actual',
        active_design_sha256=designs.digest(active.model_dump(mode='json')),
        services_sha256=designs.digest(services),
        normalized_input_sha256=composition.physical_sha(original),
        final_input_sha256=composition.physical_sha(current),
        applied_ahu_result=composition.plain(applied),
        thermal={k: deepcopy(thermal[k]) for k in
            ('engine', 'implementation_sha256', 'input_sha256',
             'hours_calculated', 'warmup_hours', 'hourly')})


def verify(without, attribution, configuration, compiled):
    """Return the actual no-gain input after a fresh source-port check."""
    witness = attribution.get('active_counterfactual_witness')
    raw = compiled.get('pipeline_active_systems') if isinstance(compiled, dict) else None
    if configuration is None or raw is None or not isinstance(witness, dict):
        raise ValueError('Aktivní přepočet části E vyžaduje současné zdrojové zadání a svědka skutečného vstupu.')
    active = designs.ActiveSystems.model_validate(raw)
    services = compiled.get('pipeline_active_original_services')
    if designs.digest(configuration.model_dump(mode='json')) != compiled.get('configuration_sha256'):
        raise ValueError('Část E nepatří současné kompilované konfiguraci.')
    from .penb_active_acceptance import _services_without_reporting
    if (designs.digest(_services_without_reporting(compiled.get('services')))
            != designs.digest(_services_without_reporting(services))):
        raise ValueError('Provozní řady části E se liší od původních zdrojových služeb.')
    composition.validate_origin(active,configuration,dict(compiled,services=services),
        'actual',compiled['actual'])
    if ('actual' not in active.ahu or witness.get('method') != METHOD
            or witness.get('role') != 'actual'
            or witness.get('active_design_sha256') != designs.digest(active.model_dump(mode='json'))
            or witness.get('services_sha256') != designs.digest(services)):
        raise ValueError('Svědek části E nepatří současné skutečné VZT a zdrojovým provozním řadám.')
    if attribution.get('systems_feedback_frozen_at_actual_physical_input') is not False:
        raise ValueError('Odvozená VZT nesmí pro nezávislý přepočet zůstat zmrazená na původním návratu.')
    raw_case = without.model_dump(mode='json')
    for zone in raw_case['zones']:
        zone['active_ahu_supply'] = None
    original = epb_building.Building.model_validate(raw_case)
    if detailed.selected(active.ahu['actual']):
        original=composition.normalize_active_base(original,active,services,'actual')
    if witness.get('normalized_input_sha256') != composition.physical_sha(original):
        raise ValueError('Nezávislý vstup části E mění jiné hodnoty než odstraněné zisky a odvozený přívod.')
    applied_raw = witness.get('applied_ahu_result')
    supply = (applied_raw or {}).get('bound_supply_by_zone')
    room_ids={z.zone_id for z in active.ahu['actual'].zones}
    port_ids=detailed.port_room_ids(active.ahu['actual']) if detailed.selected(active.ahu['actual']) else room_ids
    if not isinstance(supply, dict) or set(supply) != port_ids:
        raise ValueError('Svědek části E nepokrývá přesně zdrojově obsluhované zóny.')
    applied = deepcopy(applied_raw)
    applied['bound_supply_by_zone']={k: ports.BoundActiveSupply.model_validate(v)
        for k, v in supply.items()}
    if (applied.get('source_profile_sha256') != designs.digest(active.ahu['actual'].model_dump(mode='json'))
            or set(applied.get('zones',{})) != room_ids):
        raise ValueError('Použitý přívod části E nemá původ v současném zdrojovém profilu VZT.')
    for zid, port in applied['bound_supply_by_zone'].items():
        if port.upstream_result_sha256 != designs.digest(applied['zones'][zid]):
            raise ValueError('Přívod části E není svázán s vlastní hodinovou bilancí VZT.')
    zeros = {z.id: [0.] * 8760 for z in original.zones}
    current = composition.physical_with_ports(original, applied, zeros, configuration)
    native = composition.physical_sha(current)
    thermal = witness.get('thermal')
    if (not isinstance(thermal, dict) or native != witness.get('final_input_sha256')
            or native != attribution.get('counterfactual_input_sha256')
            or thermal.get('input_sha256') != native):
        raise ValueError('Tepelný přepočet části E patří jinému skutečnému přívodu vzduchu.')
    fresh = composition.predict_ahu(active, configuration, services, current, thermal, 'actual')
    varying={'supply_temperature_c','eligible_flow_m3_h','additional_room_convective_gain_w',
        'upstream_result_sha256','device_supply'}
    for zid, observed in applied['bound_supply_by_zone'].items():
        expected=fresh['bound_supply_by_zone'][zid]
        zone_varying=varying|({'recirculated_flow_m3_h'} if expected.recirculated_flow_m3_h is not None else set())
        a,b=observed.model_dump(mode='json'),expected.model_dump(mode='json')
        for value in (a,b):
            if value.get('convective_heat_feedback')is not None:value['convective_heat_feedback'].pop('reference_room_temperature_c')
        if ({k:v for k,v in a.items() if k not in zone_varying}
                != {k:v for k,v in b.items() if k not in zone_varying}):
            raise ValueError('Přívod části E mění zdroj, roli, podmínky nebo neobnovenou infiltraci.')
    error = composition.supply_difference(applied, fresh)
    if (error['temperature_k'] >= 1e-7 or error['flow_m3_h'] >= 1e-9
            or error['direct_gain_w'] >= 1e-6 or error['humidity_kg_kg'] >= 1e-10):
        raise ValueError('Přívod části E není v samostatném pevném bodě s vlastním teplotním průběhem.')
    # The daily energy series must come from this same independently solved
    # result; a matching source-port hash alone cannot replace the annual run.
    reports = {r['zone_id']: r for r in attribution['zones']}
    from .penb_section_e_acceptance import _near
    import math
    for zid in reports:
        for n, day in enumerate(reports[zid]['daily']):
            actual = math.fsum(max(0., h['zones'][zid]['power_w'])
                for h in thermal['hourly'][n*24:(n+1)*24])/1000
            if not _near(day['heating_without_interior_gains_kwh'], actual):
                raise ValueError('Denní průběh bez zisků neodpovídá doloženému nezávislému tepelnému výsledku.')
    return current
