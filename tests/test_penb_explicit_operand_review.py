from types import SimpleNamespace as NS

from backend.penb_explicit_operand_review import gaps


def test_legacy_omitted_or_empty_input_does_not_reopen_closed_methods():
    assert gaps(NS()) == []
    assert gaps(NS(internal_mass_inventories_by_role={}, ground_property_packages_by_role={})) == []


def test_declared_contracts_cannot_be_approved_by_a_client_flag():
    cfg = NS(internal_mass_inventories_by_role={'actual': {'z': {'approved': True}}},
        ground_property_packages_by_role={'classification': {'z': [{'verified': True}]}},
        independent_normative_acceptance=True)
    rows = gaps(cfg)
    assert [r['id'] for r in rows] == ['explicit_internal_mass_method', 'explicit_ground_package_method']
    assert all(r['scope'] == 'calculation' and r['accounting_contract_is_method_acceptance'] is False for r in rows)


def test_actual_native_source_package_cannot_hide_behind_omitted_configuration():
    case = NS(zones=[NS(ground_source_packages=[object()])])
    assert gaps(NS(), compiled={'actual': case})[0]['id'] == 'explicit_ground_package_method'


def test_final_reference_native_source_package_also_requires_its_own_acceptance():
    case = NS(zones=[NS(ground_source_packages=[object()])])
    assert gaps(NS(), calculated={'cases': {'reference_requirement': {'physical_input': case}}})[0]['id'] == 'explicit_ground_package_method'


def test_empty_native_package_route_has_no_added_gate():
    case = NS(zones=[NS(ground_source_packages=None)])
    assert gaps(NS(), compiled={'actual':case}, calculated={'cases':{'actual': {'physical_input':case}}}) == []
