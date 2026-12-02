"""Staged source-bound wrapper for an independent full-case thermal replay.

No result receipt or saved nodal trace is consumed. Public release remains closed
until the exact independent equation source is separately reviewed and pinned.
"""
import hashlib
import importlib.metadata
import inspect
from pathlib import Path
from backend import epb_building
from . import penb_multizone_thermal_equations as equations

ENGINE = 'epb-shared-partitions-research-4'
IMPLEMENTATION_SHA256 = '63f42006c68bd616d276fecd7fc6addee47d223ef3eda963a7ac25d6cb0dc38b'
APPROVED_EQUATIONS_SHA256 = '8623714db590d835680f17fbc1d5f8380f78ee5eeee331e054223aaf5ff8a22f'
# Current exact dependency map for the bounded two-zone recurrence. Optional
# runtime inputs rejected by _typed do not broaden the approved equations.
SOURCE_PINS = {
    'epb_building.py': '663a477f80a4bd985ae912508aec9991b6e037e516886c5c36a45ab7da18f9f3',
    'penb_zone_coupling.py': 'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'penb_capacity.py': '1c58700c66aa88a5ba2d06d2ae72a38d63dc0aeb5a3eec9edd8e2e1a6b281d1e',
    'penb_airflow.py': '7346b4a0ace2cd1072b9b8f1860ea873665e460e5c87c9f990bf4771ae676370',
    'penb_pressure_airflow.py': 'ae1f71e84b55a2e9eda247a4d27bb4d295f77a8f0c41429b073b95bbd8a38ede',
    'penb_surface_iteration.py': '2b019cc62e2080c8f5456d1bb1053e7a5ba9fc317a365ee9bb4e50b7a45b366b',
    'penb_surface_lag.py': '8749e4376af28539e9333cc991ead876aeaa2d03aca7f9fb635e34fe139b0db1',
    'penb_boundary_intervention.py': 'd388f5ae0d90f26e8e3202f24022fc0fff76b8c4aa52b128fca00e9a04446d46',
    'penb_ground_basement.py': '59d6b33b5e9ec826f0144da971aaeede203f4365dd950ec55307c4f446c18005',
    'penb_ground_hourly.py': '1514f8a6618c7c9961b053d29ed34ad2a60b82d0187f85a1b9dcb31a2963fd9f',
    'penb_ground_property_package.py': '3fab22456017ce49837d57a1d291311d0ca76efb20254829e513577eef2718da',
    'penb_unconditioned.py': '200d4f29c8f6db4a977e018912875f0ae86d9cfb2f00336d64c0f9c6448b7077',
    'penb_reference_ventilation.py': 'e39a7b146ea066e74654da8305d1258c1371e465f951175b9f9a84e82fc55c51',
    'penb_supply_air.py': '3abfa2f227df147f88e676c55b432d96a20c30d5b78e4618b27b834e6b25de89',
    'penb_passive_heat_recovery.py': '7c3c186b8dc0dc486d3726b0f3d78056f079728d124d65ed9e93b904281a3b90',
    'penb_active_ahu_models.py': '420f5419b5396605d7916706731d34d2359126c3e2905a62124dd3f2e58d4a09',
    'penb_ventilation_fans.py': '2cf10b78ab8b38d62140ce895d4e3ce711181124670bea308d34b50733a998b9',
    'penb_czech.py': '4b431e61f1e4f5bc464e2f8cba39e8a311b2569b7412d5243a574296270ec4d0',
    'epb_research.py': 'dc1d9f0e6ea53290ff34987995fa8e00455d6ab12473580d34a709c865c9dcc3',
    'epb_ground.py': 'ad24d80a8e2004b143ad01b9378b1dea7ace7ff0dba3ad8467bd49304315e6de',
    'penb_ground_allocation.py': '6016517210b7646a8f1fc91c40c81ae74435b92111054bb49346eb0c1051a744',
    'penb_hourly.py': 'f3a29debe65e2d2b142ac3b6733f6d959281131a40b3925d77e76853a268d700',
    'epb_arithmetic.py': '5ad726059e36fbaf9f8db89e2c687d874c9a8dabd8951300e089641a9ef6400a',
    'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
    'penb_hourly_trace.py': '1172361809c78b7a2e8c13c7a8413235b7e8b29d72e1677657961bf6790462d9',
    'penb_normative.py': '3a43c9ffaa842e0b986356bd76e6409eedd5d4885d2db2d81c6db3343dc0ef42',
    'penb_temperature_control.py': 'c4a76d7345eb51532e27a39f5ae653070bfc9bcbb6079311d81526e91a2a73e9',
    'penb_window_shutters.py': '0e427d2295871bab505273086660ee580bcf677993413255e247f7c45897b9d0',
    'penb_signed_room_heat.py': '9f7a1b8b66ab8b3f78ff0a3a5d09667bc4a7b3275c5bd0554d923490a6862cf2',
    'penb_duct_native.py': '0686a34543c051ab58e1c165d354b3d989f282d70e8a4c740c5d2d23677a621c',
    'penb_ground_numerical_domain.py': '94f92e4932f931c3d975498309a6896df55ce0dfbc8a32bdffcfbd71f0aab602',
    'penb_surface_relaxation.py': 'c8213c699e495e2b4beee0ffa07bffdbc82e497605df27268980833f5095ffe5',
    'penb_active_moisture_network.py': '9a8f35db8e8f0b33a2d415a510c82dbde20b8ace0395fa7f8cc17b11db4d1389',
    'penb_active_central_ahu.py': '1867f97be8ef3c250441ab932da71b2215ee805b2afcfbafdbb03447e268db5a',
}

CALCULATE_SOURCE_SHA256 = '595f81a79af6fc25668cd0c0b39d2c58233ee4e189a80f91021c13284d278027'

def _sources():
    directory=Path(epb_building.__file__).resolve().parent
    actual={name:hashlib.sha256((directory/name).read_bytes()).hexdigest() for name in SOURCE_PINS}
    equations.require(actual==SOURCE_PINS,'unreviewed_numeric_source', [name for name in SOURCE_PINS if actual[name]!=SOURCE_PINS[name]])
    equations.require(epb_building.VERSION==ENGINE and epb_building.IMPLEMENTATION_SHA256==IMPLEMENTATION_SHA256,'loaded_engine_identity')
    equations.require(hashlib.sha256(inspect.getsource(epb_building.calculate).encode()).hexdigest()==CALCULATE_SOURCE_SHA256,'loaded_kernel_callable_identity')
    runtime={name:importlib.metadata.version(name) for name in ('numpy','scipy','pydantic')}
    equations.require(runtime==epb_building.epb_research.RUNTIME,'loaded_runtime_identity')
    return dict(source_files=len(actual),runtime=runtime,implementation_sha256=IMPLEMENTATION_SHA256)


def _typed(case):
    equations.require(type(case) is epb_building.Building,'exact_typed_whole_building_required')
    equations.require(type(case.zones) is list and len(case.zones)==2,'exactly_two_typed_zones_required')
    for key in ('directed_airflow', 'surface_boundary_iteration', 'operative_bridge_links'):
        equations.require(getattr(case, key) is None, 'strict_none_building_port', key)
    for zone in case.zones:
        equations.require(type(zone) is epb_building.Zone,'exact_typed_zone_required')
        recovery=zone.reference_ventilation_recovery
        facts=recovery.coefficient_evidence if recovery is not None else None
        equations.require(facts is None or facts.purpose!='assessed_fitout','unreviewed_fitout_recovery')
        for key in ('ground','ground_hourly_interface','ground_source_packages','pressure_infiltration','active_ahu_supply',
                    'ventilation_supply_profile','passive_balanced_heat_recovery','ventilation_heat_recovery',
                    'temperature_control','signed_room_system_heat','active_ground_airflow_seed'):
            equations.require(getattr(zone,key) is None,'strict_none_zone_port',key)
        equations.require(all(type(h) is epb_building.BuildingHour for h in zone.hours),'exact_typed_hours_required')
        equations.require(all(type(s) is epb_building.Surface for s in zone.surfaces),'exact_typed_surfaces_required')
        equations.require(all(s.thermal_shutter is None for s in zone.surfaces),
                          'strict_none_surface_port', 'thermal_shutter')
    equations.require(all(type(p) is epb_building.Partition for p in case.partitions),'exact_typed_partition_required')
    raw=case.model_dump(mode='json')
    equations.validate_domain(raw)
    try:fresh=epb_building.Building.model_validate_json(case.model_dump_json())
    except Exception as exc:raise equations.Rejected('fresh_typed_revalidation_failed',str(exc)) from exc
    native=fresh.model_dump_json()
    equations.require(native==case.model_dump_json(),'typed_roundtrip_identity')
    return raw,hashlib.sha256(native.encode()).hexdigest()


def _thermal_identity(thermal,native,runtime):
    equations.require(type(thermal) is dict,'thermal_mapping_required')
    equations.require(thermal.get('input_sha256')==native,'thermal_input_identity_mismatch')
    equations.require(thermal.get('engine')==ENGINE and thermal.get('implementation_sha256')==IMPLEMENTATION_SHA256,'thermal_engine_identity_mismatch')
    equations.require(thermal.get('runtime')==runtime,'thermal_runtime_identity_mismatch')
    equations.require(type(thermal.get('hours_calculated')) is int and thermal['hours_calculated']==8760 and type(thermal.get('warmup_hours')) is int and thermal['warmup_hours']==744,'thermal_clock_identity_mismatch')


def _evaluate_math(case,thermal=None):
    """Private staging interface: fresh source/type validation and math, no release.

    This is not a public approval bypass and cannot issue selected/public flags.
    """
    result=dict(inputs_verified=False,block_structure_verified=False,independent_prediction_complete=False,
        thermal_results_verified=False,selected_physical_solution_verified=False,verified=False,
        upstream_system_physics_accepted=False,full_czech_penb_validated=False,can_issue=False,
        public_source_approval_pending=True,reason='not_evaluated')
    try:
        source=_sources();raw,native=_typed(case);result.update(inputs_verified=True,input_sha256=native,source=source)
        if thermal is not None:_thermal_identity(thermal,native,source['runtime'])
        pred=equations.predict(raw)
        result.update(block_structure_verified=True,independent_prediction_complete=True,
            whole_case_nodes=pred['eq']['N'],owner_block_sizes=[len(v) for v in pred['eq']['blocks']],
            prediction_steps=pred['prediction_steps'],reporting_steps=pred['reporting_steps'],
            operator_patterns=pred['operator_patterns'],reason='independent_prediction_complete')
        if thermal is not None:
            comparison=equations.compare_thermal(pred,thermal);result['comparison']=comparison
            result['thermal_results_verified']=comparison['thermal_results_verified']
            result['reason']='fresh_math_verified_public_source_pending' if comparison['thermal_results_verified'] else 'independent_thermal_comparison_failed'
        return result
    except equations.Rejected as exc:
        result.update(reason=exc.code,rejection_detail=exc.detail)
        return result
    except (KeyError,TypeError,ValueError,IndexError,ArithmeticError) as exc:
        result.update(reason='malformed_or_unsupported_thermal_data',rejection_detail=str(exc))
        return result


def evaluate_building(case,thermal=None):
    """Freshly verify this bounded whole physical case and optional full results.

    Input-only evaluation never establishes a selected physical solution. The
    literal equation-source approval must be set by a separate reviewed change.
    """
    result=_evaluate_math(case,thermal)
    try:
        source=inspect.getsource(equations)
        approved=type(APPROVED_EQUATIONS_SHA256) is str and len(APPROVED_EQUATIONS_SHA256)==64 and hashlib.sha256(source.encode()).hexdigest()==APPROVED_EQUATIONS_SHA256
        result['public_source_approval_pending']=not approved
        if approved and all(result[key] is True for key in ('inputs_verified','block_structure_verified','independent_prediction_complete','thermal_results_verified')):
            result.update(selected_physical_solution_verified=True,verified=True,reason='fresh_physical_solution_verified')
        return result
    except (OSError,TypeError):
        result.update(reason='equation_source_unavailable',public_source_approval_pending=True)
        return result
