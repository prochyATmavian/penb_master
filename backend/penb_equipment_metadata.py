"""Documentary nameplate data for protocol G; never calculation operands.

Bindings identify the currently selected calculation branch. A shared device
is one record with several service contexts, not two capacities to be summed.
None means missing: peak loads, available outputs and yearly energy cannot
substitute for a nameplate or an installation survey.
"""
from copy import deepcopy
from typing import Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_energy_carriers import COMBUSTIBLE, DELIVERED_HEAT, InputCarrier

Branch = Literal['heating', 'hot_water.generator', 'cooling', 'heating_supply',
                 'dedicated_dhw_supply', 'shared_heating_dhw_supply', 'stratified_dhw_store', 'combined_stratified_store']
SOURCE_BRANCHES = {'heating_supply', 'dedicated_dhw_supply', 'shared_heating_dhw_supply', 'stratified_dhw_store', 'combined_stratified_store'}
VERSION = 'penb-reporting-equipment-metadata-1'


class GeneratorMetadata(Model):
    branch: Branch
    source_id: str | None = Field(default=None, min_length=1, max_length=100)
    kind: Literal['boiler', 'resistance', 'heat_pump', 'district', 'cooling']
    carrier: InputCarrier
    nominal_output_kw: float = Field(gt=0, le=1e6, strict=True)
    source_basis: Basis

    @model_validator(mode='after')
    def binding(self):
        if (self.branch in SOURCE_BRANCHES) != (self.source_id is not None):
            raise ValueError('Jmenovitý údaj seznamu zdrojů potřebuje přesné source_id; souhrnná větev source_id nemá.')
        return self


class VentilationMetadata(Model):
    nominal_flow_m3_h: float = Field(gt=0, le=1e9, strict=True)
    source_basis: Basis


class LightingMetadata(Model):
    active_choice: Literal['legacy_constant', 'explicit_hourly', 'source_control_regions']
    installed_input_kw: float | None = Field(default=None, gt=0, le=1e6, strict=True,
        description='Optional additional installation/nameplate report; not a required lighting column of the reviewed statutory G template and never a calculation operand.')
    light_source_type: str | None = Field(default=None, min_length=1, max_length=500)
    average_required_illuminance_lx: float | None = Field(default=None, gt=0, le=1e5, strict=True)
    source_basis: Basis

    @model_validator(mode='after')
    def nonempty(self):
        if all(getattr(self, k) is None for k in LIGHTING_FIELDS):
            raise ValueError('Podklad osvětlení musí obsahovat alespoň jeden jmenovitý údaj.')
        if self.light_source_type is not None and not self.light_source_type.strip():
            raise ValueError('Typ světelného zdroje nesmí být prázdný text.')
        return self


LIGHTING_FIELDS = ('installed_input_kw', 'light_source_type', 'average_required_illuminance_lx')
REQUIRED_LIGHTING_FIELDS = ('light_source_type', 'average_required_illuminance_lx')


class EquipmentMetadata(Model):
    generators: list[GeneratorMetadata] = Field(default_factory=list, max_length=60)
    ventilation: dict[str, VentilationMetadata] = Field(default_factory=dict, max_length=20)
    lighting: dict[str, LightingMetadata] = Field(default_factory=dict, max_length=20)

    @model_validator(mode='after')
    def unique_bindings(self):
        keys = [(r.branch, r.source_id) for r in self.generators]
        if len(set(keys)) != len(keys):
            raise ValueError('Jmenovitý údaj zdroje je zadán vícekrát pro stejnou větev a source_id.')
        return self


def _raw(value):
    return value.model_dump(mode='json') if hasattr(value, 'model_dump') else value


def _positive(value):
    return any(v > 0 for v in value) if isinstance(value, list) else value > 0


def generator_inventory(configuration):
    """Selected sources, not ignored legacy generators or inferred devices.

    Availability defines a shared source's declared service scope, not its
    nameplate power. No numerical equality between those powers is imposed.
    """
    from .penb_future_fitout import raw_reference
    cfg = _raw(configuration)
    heating = cfg['heating']['kind'] != 'none' and any(z['heating_enabled'] and (
        (future := raw_reference(z, 'heating')) is None or future.get('shared_ahu_heating_basis') is not None)
        for z in cfg['zones'].values())
    dhw = cfg['hot_water']['enabled']
    result = []

    def add(branch, source, services, source_id=None):
        if services:
            result.append(dict(branch=branch, source_id=source_id, services=services,
                               kind=source['kind'], carrier=source['carrier']))

    combined = cfg.get('combined_stratified_store')
    shared = cfg.get('shared_heating_dhw_supply')
    if shared is not None:
        for source in shared['sources']:
            services = [s for s, enabled in [('heating', heating), ('dhw', dhw)]
                        if enabled and _positive(source[s + '_available_kw'])]
            add('shared_heating_dhw_supply', source, services, source['id'])
    else:
        hs = cfg.get('heating_supply')
        if heating and combined is None:
            if hs is None:
                add('heating', cfg['heating'], ['heating'])
            else:
                for source in hs['sources']:
                    add('heating_supply', source, ['heating'], source['id'])
        ds = cfg.get('dedicated_dhw_supply')
        store = cfg.get('stratified_dhw_store')
        if dhw and combined is None:
            if store is not None:
                for heater in store['layout']['heaters_in_priority_order']:
                    sid = heater['physical_source_id']
                    source=(dict(kind='heat_pump',carrier='electricity') if sid in store.get('heat_pump_profiles',{})
                            else dict(kind='undocumented',carrier=store['conversions'][sid]['carrier']))
                    add('stratified_dhw_store', source, ['dhw'], sid)
            elif ds is None:
                add('hot_water.generator', cfg['hot_water']['generator'], ['dhw'])
            else:
                for source in ds['sources']:
                    if _positive(source['dhw_available_kw']):
                        add('dedicated_dhw_supply', source, ['dhw'], source['id'])
    if combined is not None:
        for heater in combined['layout']['heaters_in_priority_order']:
            sid=heater['physical_source_id']
            services=[use for use,enabled in [('heating',heating),('dhw',dhw)]
                      if enabled and heater['serves_'+use]]
            source=(dict(kind='heat_pump',carrier='electricity') if sid in combined.get('heat_pump_profiles',{})
                    else dict(kind='undocumented',carrier=combined['conversions'][sid]['carrier']))
            add('combined_stratified_store',source,services,sid)
    if any(z['cooling_enabled'] and not raw_reference(z,'cooling') for z in cfg['zones'].values()):
        add('cooling', dict(kind='cooling', carrier='electricity'), ['cooling'])
    return result


def _source(cfg, branch, sid):
    if branch == 'cooling':
        return None
    if branch == 'hot_water.generator':
        return cfg['hot_water']['generator']
    if branch in {'stratified_dhw_store','combined_stratified_store'}:
        return cfg[branch]['conversions'].get(sid,{})
    if branch in SOURCE_BRANCHES:
        return next(s for s in cfg[branch]['sources'] if s['id'] == sid)
    return cfg[branch]


def _known_nameplate(cfg, item):
    """Whitelist exact pre-existing nameplate fields, never operating outputs."""
    branch, sid = item['branch'], item['source_id']
    source = _source(cfg, branch, sid)
    if source is None:
        return None
    seasonal_gas = source.get('seasonal_gas_heating')
    if seasonal_gas is not None:
        boiler = seasonal_gas['boiler']
        return dict(value=boiler['nominal_output_kw'], source_basis=boiler['source_basis'],
                    path=branch + '.seasonal_gas_heating.boiler.nominal_output_kw')
    for field in ['boiler_profile', 'boiler']:
        profile = source.get(field)
        if profile is not None:
            equipment = profile['equipment']
            return dict(value=equipment['nominal_output_kw'], source_basis=equipment['source_basis'],
                        path=branch + ('.sources[' + sid + ']' if sid is not None else '') + '.' + field + '.equipment.nominal_output_kw')
    return None


def validate_against_configuration(document_data, configuration):
    """Called by Assessment validation and again on serialized reporting data.

    This does not verify the authenticity of a documentary Basis. It prevents
    an otherwise well-formed record from being attached to an unused branch,
    a stale source/zone ID, or a different generator kind/carrier.
    """
    document = _raw(document_data)
    raw = document.get('equipment_metadata') if document else None
    if raw is None:
        return
    metadata = EquipmentMetadata.model_validate(raw)
    cfg = _raw(configuration)
    selected = generator_inventory(cfg)
    ids = [r['source_id'] for r in selected if r['source_id'] is not None]
    if len(ids) != len(set(ids)):
        raise ValueError('Stejné source_id nelze v reportovacích metadatech připsat dvěma samostatným větvím; společný zdroj musí mít společný fyzikální rozpočet.')
    inventory = {(r['branch'], r['source_id']): r for r in selected}
    for record in metadata.generators:
        match = inventory.get((record.branch, record.source_id))
        if match is None:
            raise ValueError('Jmenovitá metadata odkazují na neaktivní větev nebo neznámé source_id: ' + record.branch + '/' + str(record.source_id))
        kind = match['kind']
        if record.branch in {'stratified_dhw_store','combined_stratified_store'} and kind=='undocumented':
            allowed = {'boiler': COMBUSTIBLE, 'resistance': {'electricity'}, 'district': DELIVERED_HEAT}
            if record.carrier in allowed.get(record.kind, ()):
                kind = record.kind
        if (record.kind, record.carrier) != (kind, match['carrier']):
            raise ValueError('Druh nebo energonositel jmenovitého zdroje nesouhlasí s aktivní konfigurací.')
        known = _known_nameplate(cfg, match)
        if known is not None and record.nominal_output_kw != known['value']:
            raise ValueError('Jmenovitý výkon v reportovacím podkladu odporuje explicitnímu jmenovitému výkonu téhož modelového zdroje: ' + known['path'])
    for zid in metadata.ventilation:
        if zid not in cfg['zones'] or not cfg['zones'][zid]['mechanical_ventilation']:
            raise ValueError('Jmenovitý průtok odkazuje na neznámou zónu nebo vypnuté nucené větrání: ' + zid)
    for zid, record in metadata.lighting.items():
        if zid not in cfg['zones']:
            raise ValueError('Metadata osvětlení odkazují na neznámou zónu: ' + zid)
        use = cfg['zones'][zid]
        choice = 'explicit_hourly' if use.get('lighting_hourly') is not None else 'legacy_constant'
        regions = use.get('lighting_regions') or []
        reference_only = any(region['lighting']['parameters'].get('mode') == 'assessed_as_reference'
                             for region in regions)
        if reference_only:
            choice = 'source_control_regions'
        elif choice == 'explicit_hourly':
            reference_only = use['lighting_hourly']['parameters'].get('mode') == 'assessed_as_reference'
        if record.active_choice != choice:
            raise ValueError('Metadata osvětlení odkazují na neaktivní výpočetní větev: ' + zid)
        if reference_only:
            if record.installed_input_kw is not None or record.light_source_type is not None:
                raise ValueError('Referenční soustavě bez specifikace nelze přiřadit jmenovitý příkon ani typ skutečného svítidla: ' + zid)
            continue
        if choice == 'explicit_hourly':
            power = use['lighting_hourly']['parameters']['specific_power_w_m2_lx']
        else:
            power = use['lighting_w_m2_lx'] * use['lighting_source_factor']
        if power <= 0:
            raise ValueError('Metadata osvětlení nelze přiřadit vypnutému světelnému systému: ' + zid)


def reporting_records(configuration):
    """Return validated documentary records; all missing values stay None."""
    cfg = _raw(configuration)
    document = cfg.get('document_data')
    validate_against_configuration(document, cfg)
    metadata = document.get('equipment_metadata') if document else None
    return deepcopy(metadata or dict(generators=[], ventilation={}, lighting={}))


def source_rows(configuration, records):
    """Individual, unsummed sources and explicitly service-specific factors."""
    cfg = _raw(configuration)
    documentary = {(r['branch'], r.get('source_id')): r for r in records.get('generators', [])}
    result = []
    for item in generator_inventory(cfg):
        branch, sid = item['branch'], item['source_id']
        source = _source(cfg, branch, sid)
        record = documentary.get((branch, sid))
        known = _known_nameplate(cfg, item)
        nominal = record['nominal_output_kw'] if record else known['value'] if known else None
        nominal_basis = record['source_basis'] if record else known['source_basis'] if known else None
        factors, origins = {}, {}
        for service in item['services']:
            if source is None:
                factor, origin = cfg['cooling_eer'], 'declared_seasonal_cooling_factor'
            elif branch in {'stratified_dhw_store','combined_stratified_store'}:
                factor = source.get('efficiency_to_store_ports')
                origin = 'declared_source_to_store_ports' if factor is not None else 'hourly_heat_pump_product_map'
            elif source.get('seasonal_heat_pump') is not None:
                from .penb_heat_pump_seasonal import SeasonalHeatPump
                profile = SeasonalHeatPump.model_validate(source['seasonal_heat_pump'])
                performance = getattr(profile, service)
                factor = performance.factor() if performance is not None else None
                origin = 'source_bound_seasonal_heat_pump'
            elif any(source.get(key) is not None for key in ('boiler_profile','heat_pump_profile','boiler',
                    'alternating_heat_pump','simultaneous_heat_pump')):
                factor, origin = None, 'nonconstant_equipment_profile_no_single_declared_factor'
            else:
                factor = source.get(service + '_performance', source.get('performance'))
                origin = 'declared_source_input'
            factors[service], origins[service] = factor, origin
        if branch in {'stratified_dhw_store','combined_stratified_store'} and record is not None:
            item = dict(item, kind=record['kind'])
        result.append(dict(**item, binding_id=branch + (':' + sid if sid is not None else ''),
                           shared_between_services=len(item['services']) > 1,
                           nominal_output_kw=nominal,
                           nominal_output_origin='explicit_documentary_record' if record else 'existing_explicit_model_nameplate' if known else 'missing',
                           nominal_output_source_path='document_data.equipment_metadata.generators[' + branch + (':' + sid if sid is not None else '') + '].nominal_output_kw' if record else known['path'] if known else None,
                           source_basis=deepcopy(nominal_basis),
                           generation_factors=factors, generation_factor_origins=origins,
                           missing_fields=([] if nominal is not None else ['nominal_output_kw']) +
                               (['kind'] if item['kind'] == 'undocumented' else []),
                           nameplate_compared_to_available_power=False,
                           known_model_nameplate_path=known['path'] if known else None,
                           known_model_nameplate_consistency_checked=known is not None and record is not None,
                           not_compared_to_model_full_load_where_unknown=known is None))
    return result
