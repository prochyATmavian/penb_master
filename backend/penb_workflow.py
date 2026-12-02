"""Building-independent, evidence-bound intake -> explicit working calculation.

No location, room-name heuristics, operational defaults or sample parameters.
Engine completeness and the availability of an individual building's data are
separate results. This bridge does not promote the research solver to PENB.
"""
import copy
from . import penb, penb_climate, penb_profiles
from .penb_future_fitout import raw_reference
from .penb_assessment_models import Assessment, Construction, Generator, HotWater

VERSION = 'cz-penb-evidence-workflow-1'
# Each calculation field has an explicit owner in the existing evidence register.
GROUP_FIELDS = {
    'identity': ['address','document_data'], 'purpose': ['purpose','requirement_route','requirement_reference_regime','requirement_exemption_scope'],
    'geometry': ['orientation_bin_deg', 'stair_mixing_air_changes', 'air_properties'],
    'reference_area': ['energy_reference_area_m2'],
    'zones': ['zones', 'residential_units','zone_coupling','zone_coupling_basis','surface_boundary_iteration','directed_airflow','internal_mass_inventories_by_role','reference_internal_mass_policy'],
    'opaque': ['constructions', 'reference_un20', 'reference_values_basis','surface_constructions','reference_selections','reference_capacity_inputs','reference_selection_policy'],
    'openings': ['constructions', 'reference_un20', 'whole_window_transmittance','reference_window_un20','opening_constructions','reference_glazing_optics','projected_skylights','curtain_walls'],
    'bridges': ['thermal_bridge_delta_u','detailed_thermal_bridges','coupled_thermal_bridges'],
    'boundaries': ['soil_conductivity_w_mk', 'soil_volumetric_capacity_j_m3k', 'ground_effective_depth_m','ground_slabs','ground_assemblies','ground_basements','ground_hourly_interfaces','ground_property_packages_by_role','numerical_ground_domains_by_role','external_unconditioned_neighbours','envelope_design','reference_boundary_contexts'],
    'shading': ['element_shading','element_near_shading','fixed_shading_factor','reference_blind_control','solar_evidence'], 'profiles': ['automatic_setback'],
    'climate': ['solar_perez','solar_transposition'],
    'heating': ['heating','heating_emission','heating_emissions_by_zone','heating_emission_factor','heating_supply','shared_ahu_residential_heating','heating_circuits','shared_heating_dhw_supply','reference_heating_evidence','shared_constant_gas_evidence','seasonal_heat_pump_evidence'], 'cooling': ['cooling_eer', 'cooling_distribution', 'cooling_emission'],
    'ventilation': ['reference_ventilation_supply_profiles','reference_passive_balanced_heat_recovery','reference_ventilation_convention'], 'humidity': [], 'dhw': ['hot_water','dedicated_dhw_supply','dhw_distribution','stratified_dhw_store','combined_stratified_store'], 'lighting': [],
    'renewables': ['pv','renewable_hub'],
    'alternatives': ['include_sensitivity', 'include_gain_attribution', 'retrofit_wall_insulation_mm', 'retrofit_lambda_w_mk',
        'retrofit_heating_performance', 'investment_czk', 'energy_prices_czk_kwh','alternative_assessments'],
}
OWNERS = {field: group for group, fields in GROUP_FIELDS.items() for field in fields}
OWNERS.update(constructions='opaque', reference_un20='opaque')
# These Assessment fields intentionally have no general intake owner. They
# are not missing physical inputs, and do not authorize a validation exception.
EXCLUDED_CONFIGURATION_FIELDS = {
    'method': dict(kind='fixed_engine_policy',
        reason='Pevný identifikátor výpočtové metody určuje engine; nejde o údaj vytěžený z podkladů budovy.'),
    'controlled_bridge_input_basis': dict(kind='controlled_validation_only',
        reason='Výjimka pro samostatnou kontrolní zkoušku se nepřebírá obecným produkčním příjmem PENB.'),
    'adiabatic_surface_boundaries': dict(kind='working_assumption_only',
        reason='Pracovní adiabatický řez podporuje dílčí model. Produkční zadání vyžaduje doloženou tepelnou hranici.'),
    'source_notes': dict(kind='unstructured_metadata',
        reason='Volný komentář nenahrazuje strukturovaný původ; obecný příjem zachovává podklady, revizi a nejistotu ve zdrojových skupinách.'),
}


def contract():
    return dict(version=VERSION, storage='record_penb_inputs.inputs[].value.calculation',
        fields_by_group=GROUP_FIELDS, configuration=Assessment.model_json_schema(),
        configuration_field_policy=dict(allowed_fields=sorted(OWNERS),
            excluded_fields=copy.deepcopy(EXCLUDED_CONFIGURATION_FIELDS),
            optional_fields_are_required=False,
            large_payload=dict(untyped_metadata_json_characters=penb.UNTYPED_INPUT_JSON_CHARACTERS,
                maximum_input_value_utf8_json_bytes=penb.TYPED_INPUT_MAX_JSON_BYTES,
                typed_fields='Only fields owned by the input group; annotation and Field metadata are validated without rewriting source values.',
                cross_field_and_source_binding='Assessment and compilation preflight remain required; field validation is not acceptance.'),
            meaning='Povolená pole lze doloženě předat; seznam není seznamem povinných vstupů. Nepřítomné volitelné metody zachovávají dosavadní výchozí větev. include_gain_attribution je pouze výslovný přepínač dodatečného reportu, nikoli fyzikální údaj.'),
        policy='Agent extrahuje hodnoty z podkladů do existujících skupin; každý výpočtový údaj dědí původ, revizi a nejistotu skupiny, žádný fyzikální parametr se nepřebírá z provozního nastavení.',
        zone_policy='value.calculation.zones obsahuje úplné ZoneUse pro každé ID zóny včetně větrání a osvětlení; musí souhlasit s doloženými assignments a navazujícími systémovými skupinami.',
        duplicate_policy='Dílčí knihovny constructions a reference_un20 se slučují jen při shodě duplicitních hodnot; rozpor blokuje náhled.',
        adapter_scope=dict(construction_ids=['wall','roof','floor','window','door','internal','attic-ceiling'],
            heterogeneous_surface_assignments=True,heating_generators_max=20,
            heating_supply_scope='Dedicated or shared heating/DHW sources with explicit available outputs, efficiencies and one common hourly operating budget; full equipment methods remain separately unverified',renewables=['pv'],
            meaning='Příjem zachovává i širší zadání; nepodporovaný převod je omezení enginu, nikoli chybějící podklad budovy.'),
        output_target='complete_unsigned_penb_for_specialist_review', can_issue=False)


def _opening_types_match(assigned, item):
    """Compare source opening IDs with every compiled fragment of that field.

    Intake inventory uses actual room opening IDs. The surface compiler can
    split one field into several canonical openings. Each fragment must retain
    the declared type; a matching fragment cannot hide a conflicting peer.
    """
    mapping=assigned['construction_assignments']['openings']
    aliases={}
    for opening in assigned['openings']:
        canonical=opening['source_opening']
        for ident in [canonical,opening.get('peer_opening'),*opening.get('original_opening_ids',[])]:
            if ident is not None:aliases.setdefault(ident,set()).add(canonical)
    return all(ident in aliases and all(mapping.get(target)==item['id']
        for target in aliases[ident]) for ident in item['opening_ids'])


def report(doc, intake=None, *, include_question_lifecycle=True):
    intake = intake or penb.state(doc, include_question_lifecycle=False)
    raw = {}; sources = {}; issues = []; missing = []; used = {}; evidence = {}; source_review=None
    def issue(group, path, reason, kind='conflict'):
        issues.append(dict(group=group, path=path, reason=reason, kind=kind))
    for row in intake['inputs']:
        if not row['declared_complete'] or row['status']=='not_applicable': continue
        value = row['record']['value']; group = row['key']; used[group] = value
        evidence[group]={k:copy.deepcopy(row['record'][k]) for k in ['status','basis','source_refs','source_note','uncertainty','availability']}
        supplied = value.get('calculation', {})
        if not isinstance(supplied, dict):
            issue(group, 'value.calculation', 'Výpočtové parametry nejsou objekt, proto je nelze bezpečně převést.')
            continue
        for field, data in supplied.items():
            if field not in GROUP_FIELDS[group]:
                issue(group, field, 'Výpočtový parametr patří jiné skupině nebo není podporovaný, proto se nepřevezme.')
                continue
            if field in ['constructions', 'reference_un20','surface_constructions','opening_constructions']:
                if not isinstance(data, dict):
                    issue(group, field, 'Knihovna konstrukcí není objekt, proto ji nelze přiřadit.')
                    continue
                for key, item in data.items():
                    path = field+'.'+key
                    if key in raw.setdefault(field,{}) and raw[field][key] != item:
                        issue(group, path, 'Podklady uvádějí rozdílné hodnoty stejné konstrukce, proto je nutné rozpor vyřešit.')
                        continue
                    raw[field][key] = copy.deepcopy(item); sources[path] = group
            else:
                raw[field] = copy.deepcopy(data); sources[field] = group
    from .building_presets import merge_calculation
    preset_transfer=merge_calculation(doc,raw,sources)
    issues.extend(preset_transfer['issues'])
    for field in ['zones','constructions','reference_un20','heating','hot_water','pv','surface_constructions','opening_constructions']:
        if field in raw and not isinstance(raw[field],dict):
            issue(OWNERS[field],field,'Výpočtový parametr nemá požadovanou strukturu objektu, proto se nepřevezme.')
            raw.pop(field)
    # These are already explicit values, not guesses or operating settings.
    for group, field, source_field in [('identity','address','address'), ('reference_area','energy_reference_area_m2','value_m2')]:
        value = used.get(group,{}).get(source_field)
        if value is not None:
            if field in raw and raw[field]!=value: issue(group,field,'Výpočtová hodnota se liší od doloženého vstupu, proto je nutné rozpor vyřešit.')
            raw[field]=value; sources[field]=group
    if 'purpose' in used and 'purpose' not in raw:
        raw['purpose'] = used['purpose']['purpose']+' / '+used['purpose']['assessed_state']; sources['purpose']='purpose'
    # Explicit absence makes unused parameters irrelevant, never unknown == zero.
    absent = {k: used.get(k,{}).get('installed') is False for k in ['heating','cooling','dhw','renewables']}
    timestep_reasons = intake.get('hourly_timestep_reasons',{})
    for group, kinds in (
        ('cooling', {'cold_storage_present','ahu_cooling_coil_present'}),
        ('humidity', {'ahu_humidity_equipment_present'}),
    ):
        if used.get(group,{}).get('installed') is False and timestep_reasons.get(group) in kinds:
            issue(group,'installed','Podklad uvádí nepřítomnost služby, ale zadání obsahuje zařízení pro její provoz.')
    neutral = {'heating': dict(kind='none'), 'hot_water': dict(enabled=False), 'pv': dict(capacity_kwp=0)}
    for group, field in [('heating','heating'),('dhw','hot_water'),('renewables','pv')]:
        if absent[group]:
            provided=raw.get(field,{})
            conflict = (field=='heating' and provided.get('kind','none')!='none' or
                field=='hot_water' and provided.get('enabled',False) is not False or
                field=='pv' and any(provided.get(k,0)!=0 for k in ['capacity_kwp','battery_kwh','immersion_kw']))
            if conflict: issue(group,field,'Výpočtové zadání zapíná systém označený za nepřítomný, proto je nutné rozpor vyřešit.')
            else: raw[field]=neutral[field]; sources[field]=group
    def need(path, group=None):
        parts=path.split('.'); value=raw
        for part in parts:
            if not isinstance(value,dict) or part not in value or value[part] is None:
                owner=group or OWNERS.get(parts[0],'zones')
                missing.append(dict(path=path,group=owner,reason='Výpočtový údaj '+path+' chybí v doložených podkladech, proto jej musí agent vytěžit nebo vyžádat.'))
                return
            value=value[part]
    # Require explicit physical parameters, even when the legacy model has defaults.
    for field in ['address','purpose','energy_reference_area_m2','zones','constructions','reference_un20','reference_values_basis',
            'thermal_bridge_delta_u','orientation_bin_deg','automatic_setback']:
        need(field)
    rooms=doc.thermal_zones if doc.thermal_zones is not None else doc.rooms
    windows=[o for r in rooms for o in r.openings if o.kind=='window']
    if windows:
        if any(raw.get('constructions',{}).get(raw.get('opening_constructions',{}).get(o.id,'window'),{}).get('effective_solar_transmittance') is None and raw.get('constructions',{}).get(raw.get('opening_constructions',{}).get(o.id,'window'),{}).get('glazing_optics') is None for o in windows):
            need('whole_window_transmittance')
        need('fixed_shading_factor')
    if any(o.kind=='door' and raw.get('constructions',{}).get(raw.get('opening_constructions',{}).get(o.id,'door'),{}).get('glazing_optics') is not None for r in rooms for o in r.openings):
        need('fixed_shading_factor')
    if any(z.get('residential') for z in raw.get('zones',{}).values() if isinstance(z,dict)): need('residential_units')
    for room in rooms:
        need('zones.'+room.id,'zones')
        data=raw.get('zones',{}).get(room.id,{})
        if not isinstance(data,dict): continue
        fields=['profile_id','residential','heating_enabled','cooling_enabled','mechanical_ventilation']
        if data.get('lighting_user_decision_basis') is None and data.get('lighting_new_building_no_spec_basis') is None and not raw_reference(data,'lighting'):
            fields+=['lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor','lighting_heat_fraction']
        fields.append('infiltration_air_changes')
        if data.get('mechanical_ventilation') is True and not raw_reference(data,'ventilation'):
            fields += ['heat_recovery_efficiency','fan_sfp_ws_m3','fan_count']
        for field in fields: need('zones.'+room.id+'.'+field,'zones')
    for key,data in raw.get('constructions',{}).items():
        if not isinstance(data,dict): continue
        if data.get('assembly') is None: need('constructions.'+key+'.u_w_m2k',sources.get('constructions.'+key,'opaque'))
        fields=['absorptance']+(['capacity_j_m2k','mass_class'] if data.get('capacity_input') is None else [])
        for field in fields: need('constructions.'+key+'.'+field,sources.get('constructions.'+key,'opaque'))
    def generator(path):
        # Structured alternatives are optional: a boiler or a separately
        # declared annual performance does not require a heat-pump profile.
        # A supplied profile is validated by the assessment model itself.
        entry=raw
        for part in path.split('.'):entry=entry.get(part,{}) if isinstance(entry,dict) else {}
        for field in Generator.model_fields:
            if field in ['auxiliary_input','fuel_hhv_lhv_ratio','seasonal_heat_pump','seasonal_gas_heating']:continue
            if field=='fuel_energy_basis' and entry.get('kind')!='boiler':continue
            need(path+'.'+field, 'dhw' if path.startswith('hot_water') else 'heating')
        if entry.get('kind')=='boiler' and entry.get('fuel_energy_basis')=='gross_calorific_value':
            need(path+'.fuel_hhv_lhv_ratio','dhw' if path.startswith('hot_water') else 'heating')
    if not absent['heating']: generator('heating')
    if not absent['dhw']:
        for field in HotWater.model_fields:
            if field not in ['generator','pipe_loss_basis','independent_scope','shared_detailed_scope']: need('hot_water.'+field,'dhw')
        if (any(raw.get(key) is not None for key in ('dhw_distribution','stratified_dhw_store'))
                and not (raw.get('hot_water') or {}).get('shared_detailed_scope')
                and any(raw_reference(zone,'dhw') for zone in raw.get('zones',{}).values() if isinstance(zone,dict))):
            need('hot_water.independent_scope','dhw')
        generator('hot_water.generator')
    if not absent['renewables'] and raw.get('renewable_hub')is None:
        for field in ['capacity_kwp','battery_kwh','immersion_kw']: need('pv.'+field,'renewables')
        pv=raw.get('pv',{})
        if isinstance(pv.get('capacity_kwp'),(int,float)) and pv['capacity_kwp']>0:
            for field in ['inverter_kw','performance_ratio','export_credit']: need('pv.'+field,'renewables')
            if not pv.get('array_planes'):
                for field in ['azimuth_deg','tilt_deg']: need('pv.'+field,'renewables')
        if isinstance(pv.get('battery_kwh'),(int,float)) and pv['battery_kwh']>0:
            for field in ['battery_power_kw','charge_efficiency','discharge_efficiency']: need('pv.'+field,'renewables')
        if isinstance(pv.get('immersion_kw'),(int,float)) and pv['immersion_kw']>0:
            for field in ['preheat_capacity_kwh','preheat_standing_loss_kw']: need('pv.'+field,'renewables')
    configured_cooling=[zone for zone in raw.get('zones',{}).values() if isinstance(zone,dict) and zone.get('cooling_enabled')]
    if not absent['cooling'] and (not configured_cooling or any(not raw_reference(zone,'cooling') for zone in configured_cooling)):
        for field in ['cooling_eer','cooling_distribution','cooling_emission']: need(field,'cooling')
    contacts=used.get('boundaries',{}).get('contacts',[])
    # Contact vocabulary is checked below; undecided contacts retain conservative needs.
    has_ground=any((c if isinstance(c,str) else c.get('boundary')) in ['ground','Ground'] for c in contacts if isinstance(c,(str,dict)))
    if 'geometry' in used and 'boundaries' in used:
        from .penb_exchange import geometry_exchange
        from .source_data import assess as source_data_review
        source_review=source_data_review(doc)
        if not source_review['ready']:
            audit=dict(errors=[v['message'] for v in source_review['issues']])
            issue('geometry','source_data','Přenos nahraných podkladů není uzavřený: '+'; '.join(audit['errors'][:5]))
        else:
            audit=geometry_exchange(doc)['audit']
        if audit.get('errors') and source_review['ready']:
            issue('geometry','geometry.adapter','Doloženou geometrii tento adaptér nepřevedl na uzavřenou tepelnou síť, proto je nutné dořešit převodní metodu.','engine')
        elif not audit.get('errors'):
            required={raw.get('surface_constructions',{}).get(f['source_surface'],raw.get('surface_constructions',{}).get(f.get('peer_surface'),f.get('source_construction_id',f['construction']))) for f in audit.get('surfaces',[]) if f['construction']!='open-passage' and f['opaque_area_m2']>1e-9}
            required.update(raw.get('opening_constructions',{}).get(o['source_opening'],raw.get('opening_constructions',{}).get(o.get('peer_opening'),o.get('source_construction_id','window' if o['kind']=='Window' else 'door'))) for o in audit.get('openings',[]))
            if (doc.zoning or {}).get('internal_mass'):required.add('internal')
            for key in sorted(required):
                group='openings' if key in ['window','door'] else 'opaque'
                need('constructions.'+key,group);need('reference_un20.'+key,group)
            if any(f['construction']=='open-passage' for f in audit.get('surfaces',[])):need('stair_mixing_air_changes')
            actual_ground=any(f['boundary']=='Ground' for f in audit.get('surfaces',[]))
            if actual_ground and not has_ground:
                issue('boundaries','boundaries.contacts','Model obsahuje styk se zeminou, který v doložených kontaktech chybí, proto je nutné rozpor vyřešit.')
            has_ground=has_ground or actual_ground
    if (has_ground or 'boundaries' not in used) and not (raw.get('ground_slabs') or raw.get('ground_assemblies') or raw.get('ground_basements')):
        for field in ['soil_conductivity_w_mk','soil_volumetric_capacity_j_m3k','ground_effective_depth_m']: need(field,'boundaries')
    zone_records={a['zone_id']:a for a in used.get('zones',{}).get('assignments',[])}
    for zid,data in raw.get('zones',{}).items():
        if not isinstance(data,dict): continue
        assigned=zone_records.get(zid,{})
        if assigned and (data.get('profile_id')!=assigned.get('profile_id') or data.get('residential')!=assigned.get('residential') or (data.get('heating_enabled') and not assigned.get('conditioned'))):
            issue('zones','zones.'+zid,'Výpočtový profil nebo vytápěnost se liší od doloženého zónování, proto je nutné rozpor vyřešit.')
        profile_id=data.get('profile_id')
        if isinstance(profile_id,str) and profile_id.startswith('DECLARED:'):
            declared=data.get('declared_profile')
            if not isinstance(declared,dict) or declared.get('purpose')!='building_specific_use' or not declared.get('individual_use'):
                issue('profiles','zones.'+zid+'.declared_profile',
                    'Pro individuální typické užívání doložte návrhový rozvrh, obsazenost, soustavy a podmínky vnitřního prostředí podle přílohy 5 D.2.')
        elif profile_id and profile_id not in penb_profiles.load():
            issue('profiles','zones.'+zid+'.profile_id','Zadaný profil není implementovaný v aktuálním enginu, proto je nutné doplnit jeho podporu.','engine')
        if absent['cooling'] and data.get('cooling_enabled') and not raw_reference(data,'cooling'):
            issue('cooling','zones.'+zid,'Zóna zapíná chlazení označené za nepřítomné, proto je nutné rozpor vyřešit.')
        if absent['heating'] and data.get('heating_enabled') and not raw_reference(data,'heating'):
            issue('heating','zones.'+zid,'Zóna zapíná vytápění označené za nepřítomné, proto je nutné rozpor vyřešit.')
        natural=used.get('ventilation',{}).get('mode') in ['natural','windows']
        if natural and data.get('mechanical_ventilation') and not raw_reference(data,'ventilation'):
            issue('ventilation','zones.'+zid,'Zóna zapíná mechanické větrání v rozporu s doloženým režimem, proto je nutné rozpor vyřešit.')
    climate=used.get('climate',{})
    if climate and climate.get('sha256')!=penb_climate.EXPECTED_SHA256:
        issue('climate','climate.sha256','Doložený klimatický soubor tento engine nepodporuje, proto jej nesmí potichu nahradit vestavěnou sadou.','engine')
    if 'geometry' in used and used['geometry'].get('north_deg')!=doc.settings.north:
        issue('geometry','geometry.north_deg','Sever doloženého zadání se liší od geometrie projektu, proto je nutné model zarovnat.')
    configuration=None
    if not missing:
        try: configuration=Assessment.model_validate(raw).model_dump(mode='json')
        except ValueError as exc: issue('geometry','configuration','Zadání neprošlo schématem výpočtu, proto je nutné opravit: '+str(exc).replace('\n',' '))
    if used.get('heating',{}).get('installed') is True and raw.get('heating',{}).get('kind')=='none':
        issue('heating','heating.kind','Doložený zdroj vytápění je ve výpočtu vypnutý, proto je nutné rozpor vyřešit.')
    if used.get('dhw',{}).get('installed') is True and raw.get('hot_water',{}).get('enabled') is False:
        issue('dhw','hot_water.enabled','Doložená příprava teplé vody je ve výpočtu vypnutá, proto je nutné rozpor vyřešit.')
    declared_generators=used.get('heating',{}).get('generators',[]) or []
    supply=raw.get('shared_heating_dhw_supply') or raw.get('heating_supply')
    if isinstance(supply,dict):
        ids=[g.get('id') if isinstance(g,dict) else None for g in declared_generators]
        supplied=supply.get('sources',[])
        supplied_ids=[s.get('id') if isinstance(s,dict) else None for s in supplied] if isinstance(supplied,list) else []
        if (configuration or {}).get('shared_heating_dhw_supply') is not None and any(
                (fitout := raw_reference(zone, 'heating')) and fitout.get('shared_ahu_heating_source_ids')
                for zone in configuration['zones'].values()):
            # The shared plant can include a TV-only device. Its original
            # evidence is checked at compile, with the rest of that plant.
            supplied_ids = [source['id'] for source in supplied if any(
                power > 0. for power in (source['heating_available_kw'] if
                    isinstance(source['heating_available_kw'], list) else [source['heating_available_kw']]))]
        if not all(isinstance(v,str) and v for v in ids+supplied_ids) or len(ids)!=len(supplied_ids) or set(ids)!=set(supplied_ids):
            issue('heating','heating_supply.sources','Zdroje výpočtu musí podle ID přesně odpovídat doloženému seznamu vytápění; jejich přiřazení se nesmí odhadnout z pořadí.')
    elif supply is not None:
        issue('heating','heating_supply','Zadání zdrojů musí být objekt podle výpočtového schématu.')
    elif len(declared_generators)>1:
        issue('heating','heating_supply','Více zdrojů vyžaduje výslovné řazení, dostupné výkony a účinnosti v heating_supply nebo společný rozpočet doby v shared_heating_dhw_supply.','engine')
    renewables = used.get('renewables', {})
    if penb.has_declared_pv_capacity(renewables) and (
            renewables.get('produces_electricity') is False or renewables.get('installed') is False):
        issue('renewables', 'renewables.produces_electricity',
              'Zadaný výkon FVE je v rozporu s deklarovanou nepřítomností výroby elektřiny nebo instalace OZE.')
    if any(renewables.get(key) is not None for key in ('solar_thermal_monthly', 'solar_thermal_method1')):
        issue('renewables', 'renewables.solar_thermal',
              'Projekt obsahuje měsíční podklady solární termiky. Pro hodinový výpočet doložte hodinový model '
              'téže soustavy a uložte jej v renewables.solar_thermal.', 'engine')
    elif renewables.get('installed') is True and renewables.get('produces_electricity') is False:
        issue('renewables','renewables.installed','Neelektrické OZE jsou doložené, ale pracovní adaptér zatím podporuje pouze FVE a elektrický předehřev.','engine')
    if used.get('humidity',{}).get('installed') is True:
        issue('humidity','humidity.installed','Zařízení pro úpravu vlhkosti je doložené, ale latentní výpočtový modul dosud není implementovaný.','engine')
    # Every source-backed U must agree with the calculational counterpart; a
    # heterogeneous building must not be silently flattened into seven types.
    for item in used.get('opaque',{}).get('constructions',[])+used.get('openings',{}).get('types',[]):
        key=item['id']; library=(configuration or raw).get('constructions',{})
        if key not in library:
            issue('opaque' if 'zone_ids' in item else 'openings','constructions.'+key,
                'Doložený typ konstrukce není ve výpočtové knihovně, proto je nutné doplnit jeho parametry a přiřazení.')
        elif isinstance(library[key],dict) and isinstance(library[key].get('u_w_m2k'),(int,float)) and abs(library[key]['u_w_m2k']-item['u_w_m2k'])>1e-9:
            issue('opaque' if 'zone_ids' in item else 'openings','constructions.'+key,
                'Součinitel prostupu ve výpočtu se liší od doložené konstrukce nebo výplně, proto je nutné rozpor vyřešit.')
        if isinstance(library.get(key),dict):
            physical=library[key].get('kind') or key
            expected='attic-ceiling' if item['kind']=='ceiling' else item['kind']
            if physical!=expected:issue('opaque' if 'zone_ids' in item else 'openings','constructions.'+key+'.kind','Druh konstrukce ve výpočtu se liší od doloženého soupisu, proto je nutné rozpor vyřešit.')
    known_profiles=set(used.get('profiles',{}).get('profile_ids',[]))
    for zid,data in raw.get('zones',{}).items():
        if isinstance(data,dict) and known_profiles and data.get('profile_id') not in known_profiles:
            issue('profiles','zones.'+zid+'.profile_id','Výpočtový profil není mezi doloženými normovými profily, proto je nutné rozpor vyřešit.')
    if configuration is not None and 'geometry' in used and 'boundaries' in used and not audit.get('errors'):
        from . import penb_surface_assignments
        try:
            assigned=penb_surface_assignments.resolve(audit,Assessment.model_validate(configuration))
            applied=set(assigned['construction_assignments']['used_construction_ids'])
            for item in used.get('openings',{}).get('types',[]):
                if not _opening_types_match(assigned,item):
                    issue('openings','opening_constructions.'+item['id'],'Přiřazení výplně se liší od doloženého soupisu otvorů, proto je nutné rozpor vyřešit.')
            opaque_items={item['id']:item for item in used.get('opaque',{}).get('constructions',[])}
            for surface in assigned['surfaces']:
                item=opaque_items.get(surface.get('assigned_construction'))
                if item and not set(surface['space_ids'])<=set(item['zone_ids']):
                    issue('opaque','surface_constructions.'+surface['source_surface'],'Přiřazení konstrukce pokrývá jinou zónu než doložený soupis, proto je nutné rozpor vyřešit.')
            for item in used.get('opaque',{}).get('constructions',[])+used.get('openings',{}).get('types',[]):
                key=item['id']
                if key not in penb_surface_assignments.KINDS and key not in applied:
                    issue('opaque' if 'zone_ids' in item else 'openings','assignments.'+key,'Doložený vlastní typ není přiřazen skutečné ploše nebo výplni, proto je nutné doplnit přiřazení.')
        except ValueError as exc:issue('geometry','construction_assignments',str(exc).rstrip('.')+', proto je nutné opravit přiřazení zdrojových prvků.')
    # Schema validation and operand transport alone cannot establish that
    # this configuration can construct the reference inputs used by preview.
    # Reuse its compilation/audit functions, without running annual physics
    # or manufacturing a design temperature or legal reference regime.
    if configuration is not None and not missing and not issues:
        from . import penb_project_adapter as adapter, penb_assessment_calc as calc
        from . import penb_reference_calculation as references
        cfg=Assessment.model_validate(configuration)
        phase='compile'
        try:
            compiled=adapter.compile_project(doc,cfg)
            phase='reference_plan'
            plan=calc.reference_plan(compiled,cfg)
            phase='reference_inputs'
            calc.reference_value_audit(compiled,cfg)
            references.build_references(compiled,cfg,
                requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
                requirement_applicable=plan['requirement_applicable'],
                selection_policy=cfg.reference_selection_policy,
                boundary_contexts=cfg.reference_boundary_contexts)
        except ValueError as exc:
            reason=str(exc)
            if 'Generický vnitřní výběr vyžaduje doložené návrhové teploty:' in reason:
                need('envelope_design','boundaries')
            elif 'Chybí doložený charakter sousedního nevytápěného prostoru:' in reason:
                need('reference_boundary_contexts.'+reason.rsplit(':',1)[-1].strip(),'boundaries')
            elif phase=='reference_plan' and cfg.document_data is None and cfg.requirement_route is not None and cfg.requirement_route.change is not None:
                need('document_data','identity')
            else:
                group,path=('purpose','requirement_route') if phase=='reference_plan' else ('opaque','reference_inputs') if phase=='reference_inputs' else ('geometry','calculation.preflight')
                issue(group,path,'Výpočtová kontrola zadání neprošla: '+reason)
    project_issues=[x for x in issues if x['kind']!='engine']
    engine_issues=[x for x in issues if x['kind']=='engine']
    data_complete=intake['declared_inputs_complete'] and not missing and not project_issues
    capability=[dict(id=g['id'],scope='engine',reason=g['action']) for g in intake['compliance']['release_gates']]
    capability.extend(dict(id='adapter.'+str(i),scope='engine',reason=x['reason']) for i,x in enumerate(engine_issues))
    questions=list(intake['questions'])
    for group in GROUP_FIELDS:
        paths=[x['path'] for x in missing if x['group']==group]
        conflicts=[x['reason'] for x in project_issues if x['group']==group]
        if (paths or conflicts) and not any(q['id']==group for q in questions):
            row=next(r for r in intake['inputs'] if r['key']==group)
            if row['availability']!='unavailable': questions.append(dict(id=group,question=('Vyřešit rozpor: '+' '.join(conflicts)) if conflicts else row['question'],consequence=('Doplnit konkrétní výpočtové údaje: '+', '.join(paths)) if paths else row['consequence'],tools=['get_source_data','record_source_data'] if any(x['group']==group and x['path']=='source_data' for x in project_issues) else ['read_evidence','record_penb_inputs']))
    ready=data_complete and not engine_issues and configuration is not None
    from . import penb_questions
    result=dict(version=VERSION,project_id=doc.id,revision=doc.revision,input_sha256=intake['input_sha256'],
        building_inputs=dict(complete=data_complete,groups_complete=sum(r['declared_complete'] for r in intake['inputs']),groups_total=len(intake['inputs']),
            blockers=intake['blockers'],missing_parameters=missing,conflicts=project_issues),
        features=dict(ground=has_ground if 'boundaries' in used else None,
            humidity=True if any(raw_reference(zone,'humidity') for zone in raw.get('zones',{}).values())
            else used.get('humidity',{}).get('installed'),
            cooling=used.get('cooling',{}).get('installed'),renewables=used.get('renewables',{}).get('installed')),
        engine=dict(complete_czech_penb=False,limitations=capability,unsupported_inputs=engine_issues,energyplus_used=False),
        calculation=dict(ready_for_working_preview=ready,draft=raw,configuration=configuration if ready else None,field_sources=sources,
            required_timestep=intake['required_timestep'], monthly_unsupported_systems=intake['monthly_unsupported_systems'],
            hourly_timestep_reasons=intake['hourly_timestep_reasons'],
            operand_transfer=penb_questions.operand_bindings(raw,sources,configuration)),
        evidence=evidence,source_data_review=source_review,preset_transfer=preset_transfer,questions=questions[:3],can_generate_unsigned_penb=False,can_issue=False,
        next_action='Připravit přesný pracovní náhled; normové dokončení závisí samostatně na výpočtovém jádru.' if ready else 'Agent nejprve vytěží chybějící parametry z podkladů a pak se doptá; chyby enginu nejsou chybějící dokumenty budovy.')
    if include_question_lifecycle:
        lifecycle=penb_questions.state(doc,result)
        result['question_lifecycle']=lifecycle
        pending=lifecycle['pending_questions']
        grouped={}
        for question in pending:
            grouped.setdefault(question['group'],[]).append(question)
        # Keep the public group IDs, but never hide a precise missing path
        # behind the old generic three-question shortlist.
        templates={q['id']:q for q in questions}
        ordered=list(dict.fromkeys([*templates,*grouped]))
        result['questions']=[]
        for group in ordered:
            exact=grouped.get(group)
            if not exact:
                continue
            source=next(r for r in intake['inputs'] if r['key']==group)
            question=dict(templates.get(group) or dict(id=group,question=source['question'],
                consequence=source['consequence'],tools=['read_evidence','record_penb_inputs']))
            question.update(question_ids=[q['question_id'] for q in exact],
                missing_parameters=[q['path'] for q in exact],exact_questions=exact,
                consequence=question['consequence']+' Konkrétní nevyřešené cesty: '+', '.join(q['path'] for q in exact))
            result['questions'].append(question)
        result['questions']=result['questions'][:3]
    return result


def configuration(doc):
    result=report(doc)
    if not result['calculation']['ready_for_working_preview']:
        details=[row['reason'] for row in result['building_inputs']['conflicts']]
        details.extend(row['reason'] for row in result['engine']['unsupported_inputs'])
        details.extend(row['path'] for row in result['building_inputs']['missing_parameters'])
        raise ValueError('Obecné zadání PENB není připravené; přečtěte get_penb_workflow a doplňte pouze uvedené podklady nebo parametry, nikoli údaje jiné budovy.'+(' '+ '; '.join(details[:10]) if details else ''))
    return Assessment.model_validate(result['calculation']['configuration'])
