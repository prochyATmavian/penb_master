"""H1 typed-design inventory; it does not implement or approve an H2 runner."""
from copy import deepcopy

from .penb_alternative_models import PROVIDER_FAMILIES

VERSION = 'source-bound-H1-provider-inventory-v1'


def catalogue():
    scopes = {
        'renewables_solar_thermal_v1': 'Typed solar thermal system with distinct post-measure physical and service origin.',
        'renewables_pv_v1': 'Typed PV Package with optional declared PV-only battery; combined preheating is a separate scope.',
        'heat_pump_seasonal_v1': 'Typed heating/TV Package; no shared floor/store composition admitted.',
        'district_heat_v1': 'Typed source-change Package; statutory comparison route remains separately checked.',
        'chp_upgrade_v1': 'Typed upgrade of an installed CHP source.',
        'chp_installation_v1': 'Typed installation against a baseline without CHP.',
    }
    return [dict(id=key, family=family, scope=scopes[key],
        generic_runner_implemented=False, method_acceptance_granted=False,
        legacy_scoped_runner_exists=key=='chp_upgrade_v1')
        for key, family in PROVIDER_FAMILIES.items()]


def inspect_design(candidate, raw):
    """Validate only known full types, without importing a client-named class."""
    provider = candidate.design.provider_id
    if provider in {'chp_upgrade_v1', 'chp_installation_v1'}:
        from .penb_chp_alternative import CHPAlternativeProposal, CHPInstallationDesign
        model = CHPInstallationDesign if provider == 'chp_installation_v1' else CHPAlternativeProposal
        design = model.model_validate(deepcopy(raw))
        if design.assessment_id != candidate.id:
            raise ValueError('The CHP source proposal names a different assessment ID.')
        if design.source_basis.sha256 != candidate.design.source_ref.asset_sha256:
            raise ValueError('The CHP design basis is not owned by the referenced original source.')
    elif provider == 'renewables_solar_thermal_v1':
        from .penb_alternative_solar_thermal import SolarThermalAlternative
        design = SolarThermalAlternative.model_validate(deepcopy(raw))
        if design.assessment_id != candidate.id:
            raise ValueError('Návrh solární termiky patří k jinému posouzení.')
        if design.source_basis.sha256 != candidate.design.source_ref.asset_sha256:
            raise ValueError('Návrh solární termiky musí vycházet z odkazovaného originálu.')
    else:
        from .penb_pipeline_measures import Package
        design = Package.model_validate(deepcopy(raw))
        if design.included_alternative_ids:
            raise ValueError('A separate candidate design cannot already include assessed alternatives.')
        roots = {change.path.split('.')[0] for change in design.changes}
        allowed = {'pv'} if provider == 'renewables_pv_v1' else {
            'heating', 'heating_supply', 'heating_circuits', 'hot_water',
            'dedicated_dhw_supply', 'shared_heating_dhw_supply', 'dhw_distribution',
            'shared_constant_gas_evidence', 'seasonal_heat_pump_evidence'}
        if not roots <= allowed:
            raise ValueError('The full candidate Package contains changes outside this provider family.')
        if design.source_basis.sha256 != candidate.design.source_ref.asset_sha256:
            raise ValueError('The candidate Package basis is not owned by the referenced original source.')
    return dict(typed_payload_validated=True, typed_design_accepted=False, family_design_verified=False, state='provider_not_implemented',
        design=design.model_dump(mode='json'),
        reason='H1 source/type checks passed; the new generic H2 runner and method review are not implemented.')
