"""Explicit M2 heating-need views; neither a solver nor an M5 source ledger.

The current system-specific view is an identity over the source-bound native
room result.  It does not add hygienic-AHU coil heat to that result.  A separate
BASIC projection is available as an unactivated, source-defined application;
creating it never runs another year or changes delivered/primary energy.

ISO52016-1:2017 6.5.3/6.5.4.1 and ISO52000-1 3.4.13/18 distinguish these
boundaries.  Czech264/2020 Annex1 Table5/6 calls for corresponding-reference
heating need, without explicitly electing BASIC in those tables.  This module
does not manufacture a universal national election from that absence.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field

from .models import Model
from .penb_normative import Basis
from . import epb_building
from . import penb_humidity_path
from . import penb_active_ahu_models
from .penb_active_ahu_annual import AnnualAHU
from . import penb_detailed_ahu_models as detailed_ahu
from .penb_active_ahu_models import BoundActiveSupply, Digest, Role, YEAR, WARMUP, climate_signature, digest

CURRENT_METHOD = 'CSN-ISO52016-source-bound-system-specific-M2-H-view-v1'
BASIC_METHOD = 'CSN-ISO52016-source-defined-optional-BASIC-M2-H-view-v1'
REVIEW_SHA256 = 'b2586860e67e9f470338cf5d77462fe666884364acd9f75fa8850942d34d9046'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class SystemSpecificNeedSelection(Model):
    method: Literal['CSN-ISO52016-source-bound-system-specific-M2-H-view-v1']
    source_review_sha256: Literal['b2586860e67e9f470338cf5d77462fe666884364acd9f75fa8850942d34d9046']
    assessment_boundary: Literal['on_site_hygienic_AHU_M5_separate_from_conditioned_space_M2']
    project_application_basis: Basis
    typical_use_basis: Basis
    reference_area_basis: Basis


class BasicNeedConvention(Model):
    method: Literal['CSN-ISO52016-source-defined-optional-BASIC-M2-H-view-v1']
    source_review_sha256: Literal['b2586860e67e9f470338cf5d77462fe666884364acd9f75fa8850942d34d9046']
    assessment_boundary: Literal['on_site_hygienic_AHU_M5_separate_from_conditioned_space_M2']
    activation: Literal['optional_projection_not_selected_by_main_PENB']
    project_application_basis: Basis
    typical_use_basis: Basis
    reference_area_basis: Basis
    technical_recovery_basis: Basis
    technical_gain_policy: Literal['source_documented_zero_technical_room_recoveries']
    fan_gain_policy: Literal['source_documented_zero_fan_to_supply_and_direct_room_heat']
    capacity_policy: Literal['preserve_origin_zone_comfort_capacity_and_reject_unmet_heating']


@dataclass(frozen=True)
class PreparedBasicNeedView:
    physical: epb_building.Building
    convention: BasicNeedConvention
    binding: dict
    projection: dict
    gain_state: Literal['source_gains', 'without_interior_gains'] = 'source_gains'


def _plain(value):
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    if hasattr(value, 'tolist'):
        return _plain(value.tolist())
    return value


def _sha(case):
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def _number(value, label, *, nonnegative=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(label + ' requires a finite numeric source operand, not bool.')
    if nonnegative and value < 0:
        raise ValueError(label + ' cannot be negative.')
    return float(value)


def _same_sum(left, right, label, terms=YEAR):
    # Accumulation roundoff, not a tolerance for a physical/normative method.
    a = _number(left, label); b = _number(right, label)
    bound = 1e-10 + 8 * terms * math.ulp(max(1., abs(a), abs(b)))
    if abs(a-b) > bound:
        raise ValueError(label + ' does not reconcile to the current native source hours.')


def _building(case):
    if not isinstance(case, epb_building.Building):
        raise ValueError('A need view requires the current typed native Building.')
    current = epb_building.Building.model_validate(case.model_dump(mode='python'))
    expected = [(datetime(2001, 1, 1)+timedelta(hours=i)) for i in range(YEAR)]
    for zone in current.zones:
        if zone.warmup_hours != WARMUP or len(zone.hours) != YEAR+WARMUP:
            raise ValueError('A need view requires native8760 plus744 repeated-year warmup.')
        annual = zone.hours[WARMUP:]
        if [(h.month, h.hour_ending) for h in annual] != [(d.month, d.hour+1) for d in expected]:
            raise ValueError('A need view requires the exact nonleap local standard-time clock.')
        if any(a.model_dump() != b.model_dump() for a, b in zip(zone.hours[:WARMUP], annual[-WARMUP:])):
            raise ValueError('A need view requires its own repeated final744 source hours.')
    return current


def _source(case, profile, services, *, role, bind_origin):
    p = detailed_ahu.parse(_plain(profile))
    if p.role != role:
        raise ValueError('The need view cannot change actual/reference role.')
    if digest(_plain(services)) != p.services_sha256:
        raise ValueError('The need view source service book changed.')
    if bind_origin and _sha(case) != p.physical_input_sha256:
        raise ValueError('BASIC projection requires the exact original compiled role input.')
    zones = {z.id: z for z in case.zones}; sz = services.get('zones', {})
    if set(sz) != set(zones) or {z.zone_id for z in p.zones}-set(zones):
        raise ValueError('Need-view services/profile do not cover the current native zone identities.')
    if any(type(meta.get('residential')) is not bool for meta in sz.values()):
        raise ValueError('The need view requires explicit source use/typology for every current zone.')
    if detailed_ahu.selected(p):
        from .penb_detailed_ahu_annual import validate_origin
        from .penb_project_adapter import reference_service_flows

        role_services = services if role == 'actual' else reference_service_flows(services)
        validate_origin(p,case,role_services)
        return p
    for item in p.zones:
        meta = sz[item.zone_id]
        if type(meta.get('residential')) is not bool:
            raise ValueError('The actual/reference zone use must come from an explicit current source.')
        if meta.get('mechanical_ventilation') is not True:
            raise ValueError('The selected on-site AHU source needs documented mechanical ventilation.')
        if not math.isclose(_number(meta.get('volume_m3'), 'Zone volume'), item.air_volume_m3, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError('The need view changed source zone air volume.')
        for key in ('mechanical_flow_m3_h', 'outdoor_flow_m3_h'):
            vector = meta.get(key)
            if not isinstance(vector, list) or len(vector) != YEAR:
                raise ValueError('The source flow requires all8760 current hours.')
            for v in vector:
                _number(v, key, nonnegative=True)
        if any(a != b for a,b in zip(meta['mechanical_flow_m3_h'], meta['outdoor_flow_m3_h'])):
            raise ValueError('The selected balanced all-outdoor stream cannot contain recirculation.')
        if role != 'actual' and item.reference_annual_heating_recovery_efficiency != (0. if meta.get('residential') else .3):
            raise ValueError('The reference role must retain its source-reviewed0/30percent annual H choice.')
    return p


def _native_result(case, thermal, reference_areas_m2):
    engine,implementation=epb_building.result_implementation(case)
    if (thermal.get('input_sha256') != _sha(case) or thermal.get('engine') != engine
            or thermal.get('implementation_sha256') != implementation):
        raise ValueError('The need view requires its exact current native input/result and implementation.')
    if thermal.get('hours_calculated') != YEAR or thermal.get('warmup_hours') != WARMUP:
        raise ValueError('The need view requires a complete current annual result.')
    ids = {z.id for z in case.zones}; conditioned = {z.id for z in case.zones if not z.unconditioned}
    if set(reference_areas_m2) != conditioned:
        raise ValueError('Source EVP areas must cover exactly the conditioned native zones.')
    for v in reference_areas_m2.values():
        if _number(v, 'Source EVP', nonnegative=True) == 0:
            raise ValueError('A conditioned source EVP must be positive.')
    rows = thermal.get('hourly'); zone_rows = thermal.get('zones')
    if not isinstance(rows, list) or len(rows) != YEAR or not isinstance(zone_rows, list):
        raise ValueError('The need view requires all8760 native powers and per-zone need totals.')
    if len(zone_rows) != len(ids) or {z.get('id') for z in zone_rows} != ids:
        raise ValueError('The native result lost or duplicated a source zone.')
    powers = {z: [] for z in ids}
    for row in rows:
        if set(row.get('zones', {})) != ids:
            raise ValueError('The native result lost an hourly source zone.')
        for z, value in row['zones'].items():
            powers[z].append(max(0., _number(value.get('power_w'), 'M2 room power'))/1000)
            _number(value.get('air_temperature_c'), 'Native room air temperature')
    output = {}
    for z in zone_rows:
        zid = z['id']; need = _number(z.get('annual_heating_need_kwh'), 'Native M2 annual need', nonnegative=True)
        _same_sum(need, math.fsum(powers[zid]), 'M2 zone annual need')
        if (type(z.get('unmet_heating_hours')) is not int or z['unmet_heating_hours'] != 0 or
                _number(z.get('maximum_heating_shortfall_k'), 'Room shortfall', nonnegative=True) > 1e-6):
            raise ValueError('A reporting need cannot hide unmet native room heating comfort.')
        if zid in conditioned:
            area = float(reference_areas_m2[zid])
            output[zid] = dict(annual_heating_need_kwh=need, reference_area_m2=area,
                specific_heating_need_kwh_m2=need/area, native_hours=YEAR)
        elif need != 0:
            raise ValueError('An unconditioned source zone cannot contribute heating need.')
    annual = _number(thermal.get('annual_heating_need_kwh'), 'Building M2 annual need', nonnegative=True)
    _same_sum(annual, math.fsum(z['annual_heating_need_kwh'] for z in output.values()), 'Building M2 need')
    return dict(physical_input_sha256=_sha(case), thermal_result_sha256=digest(_plain(thermal)),
        annual_heating_need_kwh=annual, zones=output, hours=YEAR, warmup_hours=WARMUP)


def application_decision():
    return dict(source_review_sha256=REVIEW_SHA256,
        current_supported_application=CURRENT_METHOD, optional_unactivated_application=BASIC_METHOD,
        ISO_boundary='ISO52016-1:2017 6.5.3/6.5.4.1; ISO52000-1 3.4.13/18; M2 conditioned-space need with source-specific supply; M5 hygienic-coil heat separate',
        Czech_need_locator='264/2020 effective2024-09-01 Annex1 Table5 -> Table6 E_A,R; section4(3); Annex5 typical conditions',
        Czech_Table6_explicitly_requires_BASIC=False,
        universal_Czech_basic_or_system_specific_election_established=False,
        selected_current_application_blocked_only_by_nonuniqueness=False,
        reference_operator='Same-purpose reference native M2 annual zone need / source EVP; unchanged Table5/6 operator',
        envelope_f_R_changed=False, raw_room_plus_coil_sum_is_BASIC=False,
        fresh_root_physics_acceptance_required=True, full_PENB_accepted=False, can_issue=False)


def _system_invariant_structure(case, humidity_ports=None):
    raw = case.model_dump(mode='json')
    for z in raw['zones']:
        if humidity_ports and z['id'] in humidity_ports:
            from .penb_signed_room_heat import strip
            strip(z,humidity_ports[z['id']]['recipe_sha256'])
        for key in ('ventilation_heat_recovery','reference_ventilation_recovery',
                'ventilation_supply_profile','passive_balanced_heat_recovery','active_ahu_supply'):
            z.pop(key, None)
        for h in z['hours']:
            for key in ('airflow_m3_h','mechanical_airflow_m3_h','reference_ventilation_airflow_m3_h',
                    'internal_gains_w','internal_convective_fraction'):
                h.pop(key, None)
    return digest(raw)


def _verified_humidity_ports(case, thermal, systems_ledger, role):
    coupling = systems_ledger.get('fitout_humidity_coupling')
    if coupling is None:
        return None
    from .penb_fitout_humidity_coupling import TOLERANCE_KWH, applied_room_heat
    from .penb_signed_room_heat import sources

    applied = coupling['applied_heat_ports']
    expected = {zid for zid,row in systems_ledger['fitout_humidity_by_zone'].items() if 'room_effects' in row}
    if (coupling['role'] != role or not 0. <= coupling['maximum_hourly_room_heat_difference_kwh'] < TOLERANCE_KWH
            or not expected or applied.keys() != expected or expected - {z.id for z in case.zones}):
        raise ValueError('Potřeba tepla vyžaduje uzavřenou vlhkostní bilanci stejné role a doložených zón.')
    identities, room_heat = {}, {}
    for zone in case.zones:
        zid = zone.id
        if zid not in applied:
            continue
        row = applied[zid]
        identity = (row['recipe_sha256'],row['result_sha256'])
        matches = [port for port in sources(zone.signed_room_system_heat)
            if (port.source_recipe_sha256,port.source_result_sha256) == identity and port.role == role]
        if len(matches) != 1:
            raise ValueError(f'{zid}: potřeba tepla nemá právě jeden doložený fyzický tok úpravy vlhkosti.')
        port = matches[0]
        identities[zid] = identity
        room_heat[zid] = (port.convective_w,port.radiant_w)
    if applied_room_heat(thermal,identities,room_heat) != applied:
        raise ValueError('Vykázaný tok úpravy vlhkosti nesouhlasí s použitou bilancí potřeby tepla.')
    return applied


def system_specific_need_view(case, thermal, *, compiled_origin, role: Role, profile, services,
        selection: SystemSpecificNeedSelection, reference_areas_m2, systems_ledger):
    """Identity view with explicit role/boundary; not an alias labelled BASIC.

    Joins already calculated source operands.  Fresh coupled-physics acceptance
    remains the caller's separate responsibility; no solver is invoked here.
    """
    selection = SystemSpecificNeedSelection.model_validate(_plain(selection))
    case = _building(case); original = _building(compiled_origin)
    penb_active_ahu_models.validate_case(case)
    p = _source(original, profile, services, role=role, bind_origin=True)
    _source(case, profile, services, role=role, bind_origin=False)
    humidity_ports = _verified_humidity_ports(case,thermal,systems_ledger,role)
    if _system_invariant_structure(case,humidity_ports) != _system_invariant_structure(original):
        raise ValueError('The active M2 case changed source geometry, climate, comfort, capacity or another non-system operand.')
    profiles = {z.zone_id: z for z in p.zones}; profile_sha = digest(p.model_dump(mode='json'))
    detailed=detailed_ahu.selected(p)
    expected_ports=detailed_ahu.port_room_ids(p) if detailed else set(profiles)
    if detailed:
        from .penb_detailed_ahu_core import Prepared
        prepared=Prepared(p,case)
    for zone in case.zones:
        supply = zone.active_ahu_supply
        if zone.id not in expected_ports:
            if supply is not None:
                raise ValueError('An active source is missing from the selected AHU profile.')
            continue
        if supply is None:
            raise ValueError('A system-specific active M2 view requires the actually consumed supply port.')
        supply = BoundActiveSupply.model_validate(supply.model_dump(mode='python'))
        if supply.role != role or supply.source_profile_sha256 != profile_sha:
            raise ValueError('The current active M2 supply belongs to a stale profile or another role.')
        if detailed:
            d=supply.duct_pressure_airflow
            if (d is None or d.hourly_flow_recipe_sha256!=prepared.flow_recipe_sha or d.source_profile_sha256!=profile_sha
                    or supply.climate_sha256!=climate_signature(zone.hours[WARMUP:])
                    or d.actual_room_supply_reference_m3_h!=prepared.supply[zone.id]
                    or d.actual_room_extract_reference_m3_h!=prepared.extract[zone.id]
                    or supply.eligible_flow_m3_h!=prepared.supply[zone.id]
                    or supply.unrecovered_flow_m3_h!=profiles[zone.id].balanced_outdoor_background_m3_h):
                raise ValueError('The detailed M2 supply/extract/background streams lost their own current source recipe.')
        elif supply.eligible_flow_m3_h != services['zones'][zone.id]['mechanical_flow_m3_h'] or supply.unrecovered_flow_m3_h != profiles[zone.id].unrecovered_flow_m3_h:
            raise ValueError('The current M2 supply changed the eligible/unrecovered source streams.')
    native = _native_result(case, thermal, reference_areas_m2)
    for zid,z in native['zones'].items():
        if type(services['zones'][zid].get('residential')) is not bool:
            raise ValueError('Reference-reduction zone use needs an explicit current source.')
        z['residential'] = services['zones'][zid]['residential']
    return dict(method=CURRENT_METHOD, role=role, selection=selection.model_dump(mode='json'),
        source_review_sha256=REVIEW_SHA256, need_boundary='system_specific_conditioned_space_M2_supplemental_room_need',
        origin=dict(compiled_role_input_sha256=_sha(original), active_profile_sha256=profile_sha, services_sha256=digest(_plain(services)),
            climate_sha256=digest({z.id: climate_signature(z.hours[WARMUP:]) for z in case.zones})),
        native_result=native,
        system_specific_companion=dict(physical_input_sha256=_sha(case),
            thermal_result_sha256=native['thermal_result_sha256'], systems_ledger_sha256=digest(_plain(systems_ledger)),
            M5_and_source_energy_replaced=False, binding_status='fingerprint_only_requires_root_fresh_source_binding'),
        consumers=dict(graphic_need='native_result', E_need='native_result_with_matching_fresh_counterfactual',
            G_need='native_result', reference_primary_reduction='same_role_native_result', G_source_delivery='unchanged_system_specific_companion'),
        audit=dict(identity_over_native_M2=True, M5_coil_energy_added=False, fresh_solver_reexecuted=False,
            native_input_result_and_profile_join_accepted=True, systems_ledger_join_independently_verified=False,
            national_unique_election_claimed=False),
        full_PENB_accepted=False, can_issue=False)


def reference_reduction_inputs(view, *, purpose: Literal['classification','requirement']):
    """Return the existing Table5/6 operator's operands, never a new operator."""
    if purpose not in ('classification','requirement') or view.get('role') != purpose:
        raise ValueError('Reference reduction must use its exact corresponding reference role.')
    if view.get('method') not in (CURRENT_METHOD,BASIC_METHOD) or view.get('source_review_sha256') != REVIEW_SHA256:
        raise ValueError('Reference reduction needs the selected source-reviewed need view.')
    native = view['native_result']
    return [dict(id=zid, residential=z['residential'],reference_area_m2=z['reference_area_m2'],
        reference_heating_need_kwh=z['annual_heating_need_kwh']) for zid,z in native['zones'].items()]


def prepare_basic_need_view(original, *, profile, services, convention: BasicNeedConvention,
        technical_recoveries_w_by_zone):
    """Project an OPTIONAL source-defined BASIC case; no annual solve/activation.

    Zero fan/direct/technical gains is the initial supported subset. Variable
    source operation uses a core/bypass flow split: its unrecovered remainder
    is retained, not deleted. References require the independently declared
    annual H coefficient to be the same actually selected hourly coefficient.
    """
    convention = BasicNeedConvention.model_validate(_plain(convention))
    original = _building(original)
    p = _source(original, profile, services, role=profile.role if hasattr(profile,'role') else profile['role'], bind_origin=True)
    if detailed_ahu.selected(p):
        raise ValueError('Optional BASIC projection has no selected detailed pressure/network application; use the distinct system-specific M2 view.')
    if original.directed_airflow is not None or any(z.pressure_infiltration is not None for z in original.zones):
        raise ValueError('Optional BASIC projection has no selected pressure/directed-air network.')
    if any(link.flow_m3_h for link in original.air_links):
        raise ValueError('Optional BASIC AHU projection has no selected interzone-air/moisture composition.')
    if any(z.cooling_capacity_w > 0 and any(h.cooling_enabled for h in z.hours) for z in original.zones):
        raise ValueError('The optional initial BASIC projection supports a separately selected annual-H-only case.')
    if any(z.active_ahu_supply is not None for z in original.zones):
        raise ValueError('Optional BASIC needs the original compiled input, not a final active result alias.')
    ids = {z.id for z in original.zones}
    if set(technical_recoveries_w_by_zone) != ids:
        raise ValueError('Optional BASIC needs all source-bound technical recovery vectors.')
    for vector in technical_recoveries_w_by_zone.values():
        if not isinstance(vector, list) or len(vector) != YEAR:
            raise ValueError('Optional BASIC technical gains require8760 source operands.')
        if any(_number(v, 'Technical recovery') != 0 for v in vector):
            raise ValueError('Nonzero technical room recovery requires a separately selected BASIC coupling.')
    for meta in services.get('zones', {}).values():
        gains = meta.get('hourly_gain_sources_w', {})
        if 'applied_system_recoveries' in gains and any(_number(v, 'Service technical recovery') != 0 for v in gains['applied_system_recoveries']):
            raise ValueError('The current source gain book contains technical recoveries outside this optional BASIC subset.')
    raw = original.model_dump(mode='json'); profiles = {z.zone_id:z for z in p.zones}; selections = {}
    for z in raw['zones']:
        item = profiles.get(z['id'])
        if item is None:
            continue
        if any(item.supply_fan_temperature_rise_k) or any(item.additional_room_convective_gain_w):
            raise ValueError('Nonzero fan/direct AHU heat needs a separately sourced BASIC gain policy.')
        if item.fan_heat_method != 'source_documented_zero_outside_air':
            raise ValueError('Optional BASIC requires a documented zero fan-to-air boundary.')
        eta = item.sensible_recovery_efficiency
        if p.role != 'actual' and (eta != item.reference_annual_heating_recovery_efficiency or any(v != 1. for v in item.recovery_operation_fraction)):
            raise ValueError('Optional BASIC reference hourly HR must implement its sourced annual H coefficient without another operation reduction.')
        superseded = {key:z.get(key) for key in ('ventilation_heat_recovery','reference_ventilation_recovery',
            'ventilation_supply_profile','passive_balanced_heat_recovery')}
        for key in (*superseded, 'active_ahu_supply'):
            z[key] = None
        source = dict(source_profile_sha256=digest(p.model_dump(mode='json')), zone_id=z['id'],
            recovery_basis=item.recovery_basis.model_dump(mode='json'),
            reference_parameter_basis=_plain(item.reference_recovery_parameter_basis),
            hourly_reference_method_basis=_plain(item.reference_hourly_recovery_method_basis),
            efficiency=eta, operation=item.recovery_operation_fraction,
            selected_application_review_sha256=REVIEW_SHA256)
        z['ventilation_heat_recovery'] = dict(sensible_efficiency=eta, extract_temperature_basis='current_air',
            source_basis=dict(title='Source-bound optional BASIC current-air recovery projection',
                edition='Selected ISO52016-1:2017 application, not universal national default',sha256=digest(source),
                locator='Derived selected-role recovery contract, not a normative PDF hash; ISO52016-1 6.5.4.1/6.5.6.2; source profile '+source['source_profile_sha256']))
        flow = services['zones'][z['id']]['mechanical_flow_m3_h']
        for n,h in enumerate(z['hours']):
            k = (n-WARMUP) % YEAR; operation = item.recovery_operation_fraction[k]
            h['mechanical_airflow_m3_h'] = flow[k]*operation
            h['airflow_m3_h'] = item.unrecovered_flow_m3_h[k] + flow[k]*(1-operation)
            h['reference_ventilation_airflow_m3_h'] = 0.
        selections[z['id']] = dict(current_role_recovery_sha256=digest(source),
            superseded_parent_recovery_sha256=digest(superseded), superseded_parent_recovery_reused=False,
            effective_outdoor_flow_rule='unrecovered + eligible*(1-operation*eta)',
            core_flow_rule='eligible*operation', bypass_flow_rule='eligible*(1-operation)',
            active_supply_targets_consumed=False, M2_air_capacity_wh_m3k=z['air_capacity_wh_m3k'],
            M5_air_density_kg_m3=1.204*(1-.00651*item.site_altitude_m/293.)**4.255,
            M5_air_capacity_wh_m3k=1.204*(1-.00651*item.site_altitude_m/293.)**4.255*penb_humidity_path.AHU_AIR_CAPACITY_KWH_KG_K*1000,
            M2_M5_capacities_declared_identical=False)
    physical = epb_building.Building.model_validate(raw)
    binding = dict(role=p.role, compiled_role_input_sha256=_sha(original),
        active_profile_sha256=digest(p.model_dump(mode='json')), services_sha256=digest(_plain(services)),
        projected_input_sha256=_sha(physical), technical_recovery_source_sha256=digest(technical_recoveries_w_by_zone),
        residential_by_zone={zid:meta['residential'] for zid,meta in services['zones'].items()},
        climate_sha256=digest({z.id: climate_signature(z.hours[WARMUP:]) for z in original.zones}))
    return PreparedBasicNeedView(physical, convention, binding, dict(zones=selections,
        active_target_forcing_removed=True, source_gains_preserved_before_counterfactual_projection=True,
        technical_recoveries_zero=True, no_source_or_carrier_ledger_modified=True, activated_in_main_PENB=False))


def prepare_without_interior_gains(prepared: PreparedBasicNeedView):
    """Matching BASIC counterfactual; passive feedback is recalculated by core."""
    if _sha(prepared.physical) != prepared.binding['projected_input_sha256']:
        raise ValueError('The prepared BASIC source was mutated.')
    raw = prepared.physical.model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:
            h['internal_gains_w'] = 0.
        for s in z['surfaces']:
            if s['boundary'] == 'outdoors':
                s['window_solar_transmittance'] = 0.
    physical = epb_building.Building.model_validate(raw); binding = deepcopy(prepared.binding)
    binding['with_gain_projected_input_sha256'] = binding['projected_input_sha256']
    binding['projected_input_sha256'] = _sha(physical)
    return PreparedBasicNeedView(physical, prepared.convention, binding, deepcopy(prepared.projection), 'without_interior_gains')


def bind_basic_need_result(prepared: PreparedBasicNeedView, thermal, *, reference_areas_m2,
        system_specific_companion):
    """Join a separately calculated OPTIONAL result; never relabel its companion."""
    if _sha(prepared.physical) != prepared.binding['projected_input_sha256']:
        raise ValueError('The prepared BASIC source changed before result binding.')
    if prepared.gain_state == 'without_interior_gains' and any(
            any(h.internal_gains_w != 0 for h in z.hours) or any(
                s.boundary == 'outdoors' and s.window_solar_transmittance != 0 for s in z.surfaces)
            for z in prepared.physical.zones):
        raise ValueError('A zero-interior-gain BASIC label cannot retain actual interior gains.')
    companion = deepcopy(system_specific_companion)
    for key in ('physical_input_sha256','thermal_result_sha256','systems_ledger_sha256'):
        from pydantic import TypeAdapter
        TypeAdapter(Digest).validate_python(companion.get(key))
    if companion['physical_input_sha256'] == _sha(prepared.physical):
        raise ValueError('An optional BASIC result cannot alias the actual active companion.')
    native = _native_result(_building(prepared.physical), thermal, reference_areas_m2)
    for zid,z in native['zones'].items():
        value=prepared.binding['residential_by_zone'][zid]
        if type(value) is not bool:
            raise ValueError('Optional BASIC zone use requires its explicit source.')
        z['residential']=value
    return dict(method=BASIC_METHOD, role=prepared.binding['role'], source_review_sha256=REVIEW_SHA256,
        selection=prepared.convention.model_dump(mode='json'), need_boundary='source_defined_BASIC_conditioned_space_M2_need',
        origin=deepcopy(prepared.binding), passive_projection=deepcopy(prepared.projection),
        gain_state=prepared.gain_state,
        native_result=native,
        system_specific_companion=companion, activated_in_main_PENB=False,
        normative_universal_Czech_election_claimed=False, full_PENB_accepted=False, can_issue=False)


def basic_gain_need_pair(with_gains, without_gains):
    """Only the exact Hneed/loss/useful-gain identity, not an E attribution method."""
    if any(v.get('method') != BASIC_METHOD for v in (with_gains,without_gains)):
        raise ValueError('The BASIC gain pair cannot mix another M2 application or active room result.')
    if (with_gains.get('role') != without_gains.get('role') or
            with_gains.get('selection') != without_gains.get('selection') or
            with_gains.get('passive_projection') != without_gains.get('passive_projection')):
        raise ValueError('The BASIC gain pair requires the same role, source application and passive policy.')
    if with_gains.get('gain_state') != 'source_gains' or without_gains.get('gain_state') != 'without_interior_gains':
        raise ValueError('The BASIC gain pair requires an explicit matching zero-interior-gain counterpart.')
    if without_gains['origin'].get('with_gain_projected_input_sha256') != with_gains['origin']['projected_input_sha256']:
        raise ValueError('The zero-gain source was not projected from this exact BASIC source.')
    before = _number(without_gains['native_result']['annual_heating_need_kwh'], 'BASIC without-gain need', nonnegative=True)
    after = _number(with_gains['native_result']['annual_heating_need_kwh'], 'BASIC with-gain need', nonnegative=True)
    if (with_gains['native_result']['physical_input_sha256'] == without_gains['native_result']['physical_input_sha256']
            and with_gains['native_result']['thermal_result_sha256'] != without_gains['native_result']['thermal_result_sha256']):
        raise ValueError('Identical deterministic BASIC inputs cannot have two different native results.')
    if before < after:
        raise ValueError('The selected H-only gain attribution requires nonnegative useful heating gains.')
    return dict(heating_need_kwh=after, loss_boundary_kwh=before, useful_gain_difference_kwh=before-after,
        balance_residual_kwh=before-(after+(before-after)), attribution_method_replaced=False,
        section_E_method_accepted=False, full_PENB_accepted=False, can_issue=False)
