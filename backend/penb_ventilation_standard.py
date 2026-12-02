"""Selected clauses of supplied current ČSN511613; no licensed full text."""
SOURCE='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511613'
SOURCE_SHA256='838278df3f17473c5973a84e6e3d7ec2f06b1988099cfabd2305d83cb65c1ce0'
METHOD='CSN-EN16798-5-1:2020-selected-passive-dry-design-flow'


def source_review():
    return dict(designation='ČSN EN 16798-5-1:2020 / EN16798-5-1:2017',catalogue_number='511613',
        source_kind='user_provided_photographic_pdf',source_sha256=SOURCE_SHA256,
        selected_clauses_read=True,full_text_read=False,
        clauses=['6.4.3.2.3 equations30a/b and31a/b','6.4.3.2.6 equation39a',
            '6.4.3.2.9.5 equation70 fan placement','6.4.3.3.1 equation72 fan electricity',
            '6.4.3.3.3 equation77 dry recovered heat','7 reporting','8 selection checks'],
        recorded_on='2026-10-27',full_method_verified=False,can_issue=False)


def selection_audit(component):
    standard=component.efficiency_test_standard
    native=component.method==METHOD
    unit_test=standard in ('EN13141-7_unit','EN13141-8_unit')
    return dict(source_review=source_review(),selected_CSN_route=native,
        efficiency_test_standard=standard or 'not_documented_legacy',
        test_standard_declared_not_product_authentication=True,
        fan_temperature_rule='equation30a_zero_SUP_and_ETA' if unit_test else 'explicit_separate_fan_heat',
        fan_electricity_counted_separately_once=True,
        temperature_balance_scope='normalized_test_efficiency_boundary_not_complete_AHU_first_law' if unit_test else 'explicit_sensible_core_and_declared_fan_heat',
        choices_basis=component.choices_basis.model_dump(mode='json') if component.choices_basis else None,
        zero_other_treatments_basis=component.zero_other_treatments_basis.model_dump(mode='json') if component.zero_other_treatments_basis else None,
        choices=dict(heat_recovery_control='NO_CTRL',balanced_design_flow_or_off=True,
            ground_preheat='not_present_in_selected_scope',recirculation='absent',
            active_coils='absent',humidity='absent',ducts_and_casing_thermal_exchange='explicitly_adiabatic' if native else 'legacy_not_independently_reviewed'),
        air_properties='Use the actually selected zone/interface volumetric heat capacity; do not overwrite ISO52016 with a different M5 rounded default.',
        full_method_verified=False,
        quality_control=dict(source_clause='7',
            choices_source_documented=component.choices_basis is not None,
            additional_treatments_zero_source_documented=component.zero_other_treatments_basis is not None,
            ground_preheat_kwh=0. if native else None,recirculation_heat_kwh=0. if native else None,
            duct_heat_loss_kwh=0. if native else None,ahu_heat_loss_kwh=0. if native else None,
            humidifier_water_kg=0. if native else None,
            zero_values_mean='Explicit source-declared unused/adiabatic treatments in this selected scope; never missing measurements substituted by zero.',
            product_and_installation_conformity_automatically_verified=False))
