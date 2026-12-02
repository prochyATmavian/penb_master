"""STAGED explicit-shared source admission for the C5 signed room port.

No None proof, source slicing, public C5 acceptance or thermal calculation.
Only the pinned M2 source leaf may prove that all OTHER room causes are zero.
"""
from __future__ import annotations
import hashlib
from pathlib import Path

METHOD='source-pinned-shared-H-TV-zero-other-room-admission-v1-staged'
ORIGINAL_PROJECT_SHA256='67540f8400faaea832ba75dd9ef92086665153ad28043bb65bb6f8638fcc1356'
ORIGINAL_PROJECT_AST_SHA256='5294e72755d12d6b3d3a6c1cdc06027acdf8888a63e303778573bb2ca89dccd9'
ORIGINAL_CALCULATE_AST_SHA256='6fb242ef57106afe31b10da2a0ce76a5c9975ddf8f4e0bf206b78e7e98c95499'
REVIEWED_SOURCES={'epb_arithmetic.py': '5ad726059e36fbaf9f8db89e2c687d874c9a8dabd8951300e089641a9ef6400a',
 'epb_building.py': '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def',
 'epb_ground.py': 'ad24d80a8e2004b143ad01b9378b1dea7ace7ff0dba3ad8467bd49304315e6de',
 'epb_research.py': '2191b1c1235396a56bf314fe5609d3336db92a103306eaf0732603c693697f98',
 'geometry.py': 'c78833911348fc73824928abeb49df77d65333e1bc943980bba77dccf5f35b23',
 'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
 'penb_active_ahu_models.py': 'd4c8f643b279456ae54ec491f6ae05d6bdf107297fffb37ad2cc8b70246b147a',
 'penb_active_core_preservation.py': '2b21d11bc844dec52f27b9cdada2f7b3b99ee97254e654a816a6dad58a412dd6',
 'penb_actual_ventilation_acceptance.py': '74b717b16d7173251ba744948834f637a69f04a2a44e41b637408b2008152128',
 'penb_air_properties.py': '18936628d7d93f20b9dd4cc649c06d7ef4bbc288929dec06aa8ad6294351a981',
 'penb_airflow.py': '7346b4a0ace2cd1072b9b8f1860ea873665e460e5c87c9f990bf4771ae676370',
 'penb_assessment_calc.py': '492cda973b0646766a4a3f74e613d99cf69ea6f79498a1aa0d9ee39334ce1f7f',
 'penb_assessment_models.py': '6c5acfa5fe992ed0c0364325f391f9dc62aaf592a96c8bd7ed1c91dc2eb15cbd',
 'penb_battery_book.py': '205dfb67353456fcff52e4f8ce22804a552752c43b3e2b359d621c2fdec8eaa2',
 'penb_capacity.py': '1c58700c66aa88a5ba2d06d2ae72a38d63dc0aeb5a3eec9edd8e2e1a6b281d1e',
 'penb_capacity_acceptance.py': '8436e16fac590719476dbb0d0c900d4b2d3cedebb802fe04dffc08a4faa41fdf',
 'penb_climate.py': '75a86e8c5860b93aa03b41a759fb3355cc3bd843652c360b96b5c795e00377f5',
 'penb_czech.py': '4b431e61f1e4f5bc464e2f8cba39e8a311b2569b7412d5243a574296270ec4d0',
 'penb_declared_profiles.py': '442c6a9011eb3b77c98b76ae75aef9393773f9c80460648a870cd187fa02c52f',
 'penb_emission_czech.py': '33bf5e89dc15492173c62340d509681eb135752dd69dc1592ad52f070dcb23c0',
 'penb_emission_main_acceptance.py': 'fbf8a2e726c65f79eb4966bf52cb84a0e02a0c1e66e0523edbadca6e8bcc73d0',
 'penb_exchange.py': '8d125236903ac60500612269663226647c80e5107274755c69c183a4b0b5d8b9',
 'penb_floor_store_composition.py': '0e6b2bcd581804d9514f8eab344f06046a073b00b1b15645b6425bc90ecbcf63',
 'penb_glazing_inclination.py': '195cf02629a58971765f23c117bc0b0ce63987434968b5ca32816397db7e3813',
 'penb_ground_allocation.py': '6016517210b7646a8f1fc91c40c81ae74435b92111054bb49346eb0c1051a744',
 'penb_ground_basement.py': '59d6b33b5e9ec826f0144da971aaeede203f4365dd950ec55307c4f446c18005',
 'penb_ground_core_preservation.py': 'ed81c4b053d738d8841b1b52561c329b317f44e130c3477446ad4032094ea145',
 'penb_ground_hourly.py': '1514f8a6618c7c9961b053d29ed34ad2a60b82d0187f85a1b9dcb31a2963fd9f',
 'penb_ground_property_package.py': 'e6684f17b8664c903cf7219231b698d8fc43a75d0f26c5f380e7469016bbeea5',
 'penb_hourly.py': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961',
 'penb_internal_gains.py': '66fe94861b83e39df3daee8baed6b7976d3f0cb1cc53259f4f2fd9ec8327dd98',
 'penb_iso52000.py': 'd0ab810b9d480b8931560b65c96c90b1b48e7f2bc69ad137be6f6a0fddfc83c0',
 'penb_lighting.py': 'ee7165cd4b9192e5968e7ac9b5f13a09c29675f02681b1a9327f1fdce5ab34bb',
 'penb_multizone_acceptance.py': '9ec0cf4d6504e0b77e876cc1cd78c12ff6efa1a972cfd16f7a57f6094dd5094b',
 'penb_multizone_capacity_acceptance.py': '7310ebb75499deeac8e4e932677f126f1c89a869ab06a8308b6cb90db58845bc',
 'penb_multizone_core_preservation.py': '9cded3ab604a51bf89d38f804429447c2f555744c0755f7aae486a2bb4b17fc3',
 'penb_multizone_reporting.py': '0cf7dd61a6270608f3f78718ecee919b368e6c9a6646061b400845ead3d17acf',
 'penb_normative.py': '5f5fd390130d2b1b2fbf37e8b7c871145d8f076f252c62a4eccd9c7c9adfafa3',
 'penb_passive_heat_recovery.py': '7c3c186b8dc0dc486d3726b0f3d78056f079728d124d65ed9e93b904281a3b90',
 'penb_pressure_airflow.py': 'c0c36c8f48aefad6af60a03917c9da8c9a0d725e63e47150274b1c111da90df8',
 'penb_profiles.py': '6597abe86388550d7708bca05a62587abf802eba7d951f39f8e27934d346a67e',
 'penb_project_adapter.py': '8ea59b5a90677e06cc88916faf8b9671a7ff4aa9919db5635d0d72fc46faf5f2',
 'penb_pv15316.py': 'a56c0f4ead5b32f82f3cdcb6d82d9e4f0d70de7c1ca4ca75f2d5bfa83b6c9f92',
 'penb_pv_accounting.py': 'caeb863644cd48d497034442d56d56c094077a27efe663f8bb63ca74b1317ddc',
 'penb_recovery_binding.py': '6e31d466e36e3628b8fe4ea446ee79d7dc03c4c26ac792b12d39d9f7be01c80a',
 'penb_reference_area_binding.py': 'dfdabf0ef6e83e4d776117cbcf4feb3e6bf170de841e4b3d5fd1c3ab79a9c0f9',
 'penb_reference_area_multizone.py': 'bf6f567d195dc6849551a53bb6fc4a084d18be928cdf415343674c8053035afd',
 'penb_reference_calculation.py': 'df31c8480b968ab46c57016f87db46bd87f450ccb5f049ee1e8d13af6beb9502',
 'penb_reference_mass_inventory.py': 'b3f329eeea6577b6e853ede22e2bf07d0394a23997d9053d3c256995671e7e92',
 'penb_reference_values.py': '8128ce1734094a7dd4b4f5cd5e79758d1748cefa5a9c94d4661df962c2078eb3',
 'penb_reference_ventilation.py': '7f9277f606a6f68b8eb2958f38c82d2a689e7472266d83074d7faa3c5e03b7b6',
 'penb_shading.py': '3cc65ff7b94c56179d7c8073bb2d33f26437c31fa26682b7e4749bcd27fdbe84',
 'penb_shared_constant_gas_proof.py': 'a5572d7e37ec7d3120d04345fd4f512436848eb5492d443cf56b3c714fe2bfd6',
 'penb_shared_floor_store.py': '0493e680bcfb683d690fbabef845c197b7d545a80ad06861938c04a4f7f12b5a',
 'penb_shared_floor_store_acceptance.py': '2601b44c90efcd74061292cb76d3fe025cea8412310c740d03683766e2037d4a',
 'penb_shared_supply.py': 'cbca6b7ed7d4eab4d523e60c6f0530e58afbf45f81f0e3db9912df9fb999a7f8',
 'penb_solar.py': 'ce5484c10959285bcdec6d6c9501dcbc4d823dab19ef5855f743807df24fe78c',
 'penb_solar_acceptance.py': '9ab0ffdf1eb1fd7c3fe99f1a945b38fcb32862049da8e25f4aac8880d0be56b3',
 'penb_solar_core_preservation.py': 'a9cbab921c7705ee1059dcaf52c19479ea6709371813461f266d36c8419d2da8',
 'penb_solar_iso.py': 'e54f02b2a568a3de3dfcdf07ab8d9abeaec9fb372208d57765178277a3431ffa',
 'penb_solar_shading.py': 'd01ec5a156cc56dd05a3bd421e0180fd0fd665fd3b0cd61a9d4747d86b8d64d3',
 'penb_solar_weather.py': '14d21f8cf50809abf61ad459c4d287feff45bf3e79c226f8ac9c6c69573c71dd',
 'penb_supply_air.py': '3abfa2f227df147f88e676c55b432d96a20c30d5b78e4618b27b834e6b25de89',
 'penb_surface_assignments.py': 'f17e4d82e4172d08dbae9c2b7e6fd792d497f1f41d766a6cf19e9b0068c420b3',
 'penb_surface_iteration.py': '2b019cc62e2080c8f5456d1bb1053e7a5ba9fc317a365ee9bb4e50b7a45b366b',
 'penb_surface_lag.py': '8cd805a2001cf13f1698e932ed5872e068d004cd340f5bb4860e1da9590b178a',
 'penb_systems.py': '1747aaa390012ff136f077cc350a5541e80811a4d28ae3baa255594902f9c9fe',
 'penb_thermal_store15316.py': '7e3b12da8a4aead91565e42bfb4f18fbfaaa0e1a97d43fab7bbc97d8cd5dc58a',
 'penb_thermal_store_acceptance.py': '179bbadabaf6dc6064f4b54ac3c92b6e654227f65960fcafec17665c747907a9',
 'penb_thermal_store_project.py': '5d74b3f843a5eec37c66e6910edec2e188fa337fdbe44b9d789c2e72fe6ae849',
 'penb_unconditioned.py': '200d4f29c8f6db4a977e018912875f0ae86d9cfb2f00336d64c0f9c6448b7077',
 'penb_useful_area_binding.py': '4afc44115f6a643b0fcc213f083e97666a9a5094c4f7df4552c39b6cdc9f65ba',
 'penb_ventilation_fans.py': '2cf10b78ab8b38d62140ce895d4e3ce711181124670bea308d34b50733a998b9',
 'penb_ventilation_standard.py': '1c3e28ea7d69b25beb94f34dcdb7fcdd36a01f8f34a222d3bcede9699e5b77cb',
 'penb_zone_coupling.py': 'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
 'penb_zone_delineation.py': 'ca87df2ed6413b47a806d0b21ccd3e6cec399b5c8638d8dcba18840c84a7c9f2',
 'source_data.py': 'd2265c8cae6934b63347a09a2e2c13ed5b4515f776819e0abc980b300ccd4885'}


def _need(condition,code,detail=None):
    if not condition:
        error=ValueError(detail or code)
        error.code=code
        raise error


def _typed_shared(configuration):
    from .penb_assessment_models import Assessment
    from .penb_shared_supply import Supply
    _need(type(configuration) is Assessment,'validated_shared_Assessment_required')
    _need(type(configuration.shared_heating_dhw_supply) is Supply,'original_typed_explicit_shared_supply_required')
    typed=Assessment.model_validate(configuration.model_dump(mode='python'))
    _need(type(typed.shared_heating_dhw_supply) is Supply,'validated_explicit_shared_supply_required')
    from . import penb_thermal_store_project as project
    _need(project.digest(typed.shared_heating_dhw_supply.model_dump(mode='json'))==
        project.digest(configuration.shared_heating_dhw_supply.model_dump(mode='json')),
        'shared_physical_source_changed_by_validation')
    return typed


def _read_source(name):
    from . import epb_building,penb_shared_floor_store as leaf
    folder=(Path(leaf.__file__).resolve().parent if name in
        ('penb_shared_floor_store.py','penb_shared_floor_store_acceptance.py') else
        Path(epb_building.__file__).resolve().parent)
    return (folder/name).read_bytes()


def _inventory():
    observed={name:hashlib.sha256(_read_source(name)).hexdigest() for name in REVIEWED_SOURCES}
    mismatches=sorted(name for name,expected in REVIEWED_SOURCES.items() if observed[name]!=expected)
    return observed,mismatches


def review_sources(configuration):
    """Explicit shared-source composition; never the old None-path proof."""
    result=dict(method=METHOD,verified=False,reasons=[],shared_configuration_preserved=False,
        None_preservation_proof_used=False,whole_PENB_accepted=False,can_issue=False)
    try:
        _typed_shared(configuration)
        observed,mismatches=_inventory()
        result.update(freshly_read_sources=observed,mismatched_sources=mismatches)
        _need(not mismatches,'reviewed_shared_dependency_changed',','.join(mismatches))
        from . import penb_shared_floor_store as leaf,penb_thermal_store_project as project
        before=project.digest(configuration.model_dump(mode='json'))
        selection=leaf.validate_configuration(configuration)
        proof=leaf.source_review()
        expected=dict(verified=True,observed_project_source_sha256=REVIEWED_SOURCES['penb_thermal_store_project.py'],
            original_project_source_sha256=ORIGINAL_PROJECT_SHA256,
            original_project_AST_sha256=ORIGINAL_PROJECT_AST_SHA256,
            original_calculate_AST_sha256=ORIGINAL_CALCULATE_AST_SHA256,
            root_entry_hook_count=1,numerical_body_retained=True,
            shared_supply_or_global_pins_modified=False,no_configuration_source_removed=True,
            whole_PENB_accepted=False,can_issue=False)
        _need(proof==expected,'shared_project_exact_source_body_proof')
        _need(project.digest(configuration.model_dump(mode='json'))==before,'shared_configuration_mutated')
        final,changed=_inventory()
        _need(not changed and final==observed,'shared_source_bytes_changed_during_review')
        result.update(verified=True,source_review=proof,configuration_sha256=before,
            physical_source_sha256=project.digest(configuration.shared_heating_dhw_supply.model_dump(mode='json')),
            physical_source_id=selection['source'].id,shared_configuration_preserved=True,
            observed_project_source_sha256=observed['penb_thermal_store_project.py'])
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,ArithmeticError) as error:
        result['reasons'].append(dict(code=getattr(error,'code','invalid_shared_source_composition'),detail=str(error)))
    return result


def review_actual(configuration,thermal,services,systems):
    """Source-book and zero-OTHER-return admission only, never own store proof."""
    result=dict(method=METHOD,verified=False,reasons=[],own_signed_store_proof_still_required=True,
        public_C5_package_released=False,source_H_TV_book_verified=False,
        other_room_return_ports_verified_zero=False,whole_PENB_accepted=False,can_issue=False)
    try:
        sources=review_sources(configuration);result['source_composition']=sources
        _need(sources['verified'] is True,'shared_source_composition_unverified',str(sources['reasons']))
        from . import penb_shared_floor_store as leaf,penb_thermal_store_project as project
        proof=leaf.upstream_source_review(configuration,thermal,services,systems)
        result['upstream_source_leaf']=proof
        _need(type(proof) is dict and proof.get('verified') is True,'shared_upstream_leaf_unverified',str(proof.get('reasons')))
        _need(all(proof.get(k) is True for k in ('fresh_source_recalculated','source_H_TV_book_verified',
            'other_recoverable_room_ports_verified_zero','per_source_recoverable_channels_absent',
            'independent_store_signed_room_proof_still_required')),'shared_leaf_required_proof_missing')
        ids=set(configuration.zones)
        _need(type(proof.get('other_return_zone_hours_checked')) is int and
            proof['other_return_zone_hours_checked']==8760*len(ids) and proof.get('zone_ids')==sorted(ids),
            'shared_leaf_zero_return_inventory')
        expected=dict(configuration_sha256=project.digest(configuration.model_dump(mode='json')),
            thermal_sha256=project.digest(thermal),services_sha256=project.digest(services),
            current_systems_sha256=project.digest(systems),
            physical_source_sha256=project.digest(configuration.shared_heating_dhw_supply.model_dump(mode='json')))
        _need(all(proof.get(k)==value for k,value in expected.items()),'shared_leaf_current_operand_binding')
        _need(proof.get('physical_source_id')==sources['physical_source_id'] and
            proof.get('source_review')==sources['source_review'],'shared_leaf_physical_source_binding')
        causes=proof.get('structural_zero_other_return_causes')
        _need(type(causes) is dict and set(causes)=={'heating_distribution_fraction','central_DHW_fraction'}
            and all(type(v) in (int,float) and v==0. for v in causes.values()),'shared_leaf_zero_causes')
        _need(all(proof.get(k) is False for k in ('floor_method_accepted','PV_method_accepted','store_method_accepted',
            'upstream_thermal_method_accepted','whole_PENB_accepted','can_issue')),'shared_leaf_unbounded_acceptance_claim')
        final=review_sources(configuration)
        _need(final==sources,'shared_source_composition_changed_during_leaf')
        result.update(verified=True,source_H_TV_book_verified=True,
            other_room_return_ports_verified_zero=True,other_zone_hours_checked=8760*len(ids),
            current_operand_digests=expected)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,ArithmeticError) as error:
        result['reasons'].append(dict(code=getattr(error,'code','invalid_shared_room_admission'),detail=str(error)))
    return result


def public_source_review(context,*,source_document):
    """Release hook intentionally false until root freezes the full package."""
    return dict(verified=False,reason='unreleased_shared_C5_canonical_package_source_contract',
        independent_two_zone_numeric_witness_verified=False,
        caller_or_saved_PASS_consumed=False,None_bridge_used_for_shared=False,can_issue=False)
