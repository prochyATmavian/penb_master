"""Purpose-specific Czech reference construction from independent actual inputs.

The public 264/2020/222/2024 choices f_R and reference primary reductions
are separate from the licensed 73 0540-2:2025 construction-row selection.
This helper constructs a complete thermal reference input, not a claim that
its thermal solver, systems or Czech national conventions are accepted.
It never imports vendor outputs or mutates the assessed input/configuration.
"""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal
from .models import Model
from .penb_normative import Basis
from . import epb_building, penb_czech, penb_capacity, penb_reference_values, penb_shading, penb_reference_ventilation,penb_internal_gains,penb_supply_air,penb_passive_heat_recovery
from . import penb_reference_mass_inventory,penb_ground_property_package,penb_refrigerated_envelope

VERSION = 'cz-reference-purpose-calculation-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
PURPOSES = ('classification', 'requirement')
REGIMES = ('existing_or_changed', 'nzeb_2022')
SELECTION_POLICIES = ('declared_legacy', 'source_checked_geometry')
UNHEATED_CONTEXTS = ('unheated_attic_uninsulated_roof', 'unheated_internal', 'unheated_external')
AUDIT_KEYS = ('reference_value_audit', 'reference_shading_audit',
              'reference_glazing_optics_audit', 'reference_capacity_audit',
              'reference_ventilation_recovery_audit','reference_internal_gain_fraction_audit')


class UnheatedBoundaryContext(Model):
    adjacent: Literal['unheated_attic_uninsulated_roof', 'unheated_internal', 'unheated_external']
    source_basis: Basis


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def reference_parameters(*, purpose, requirement_regime):
    """Select the purpose before thermal calculation, never scale its output."""
    if purpose == 'classification' and requirement_regime is None:
        requirement_regime = 'nzeb_2022'
    if purpose not in PURPOSES or requirement_regime not in REGIMES:
        raise ValueError('Neznámý účel nebo režim české referenční budovy.')
    nzeb = purpose == 'classification' or requirement_regime == 'nzeb_2022'
    fr = .7 if nzeb else 1.
    return dict(purpose=purpose, requirement_regime=requirement_regime,
        envelope_reduction_factor=fr, thermal_bridge_delta_u_w_m2k=fr*.02,
        primary_reduction_regime='nzeb_2022' if nzeb else 'existing_or_changed',
        source_url='https://www.e-sbirka.cz/sb/2020/264',
        source_locator='§9(6); příloha1 tabulka1 f_R a tabulky4–6',
        national_capacity_convention_accepted=False,
        full_czech_penb_validated=False, can_issue=False)


def _conditioned(zone):
    return not zone.unconditioned and (getattr(zone,'indirectly_heated',False) or zone.heating_capacity_w > 0 or zone.cooling_capacity_w > 0)


def unconditioned_zones(case, quantities):
    building_rooms={row['zone_id'] for row in quantities if not row['conditioned']}
    return building_rooms,building_rooms|{z.id for z in case.zones if z.unconditioned}


def unconditioned_partition_ids(elements, zone_ids):
    return {e['id'] for e in elements if e['boundary']=='Internal'
            and {e['zone_a'],e['zone_b']} <= zone_ids}


def _apply_reference_lighting(zone, service, use):
    lighting_fraction=use.reference_lighting_convective_fraction
    if lighting_fraction is None:lighting_fraction=.4
    reference_lighting=service['reference_lighting_kwh']
    for i,hour in enumerate(zone['hours']):
        n=(i-744)%8760
        actual_lighting_heat=service['lighting_kwh'][n]*1000*service['lighting_heat_fraction']
        reference_lighting_heat=reference_lighting[n]*1000*.8
        hour['internal_gains_w']=service['base_internal_gains_w'][n]-actual_lighting_heat+reference_lighting_heat
        hour['internal_convective_fraction']=penb_internal_gains.lighting_fraction(
            hour['internal_gains_w'],reference_lighting_heat,lighting_fraction)
    return penb_internal_gains.audit(
        [h['internal_gains_w'] for h in zone['hours'][744:]],reference_lighting,
        lighting_heat_fraction=.8,lighting_convective_fraction=lighting_fraction,
        source_basis=use.reference_lighting_gain_fraction_basis,reference=True)


def geometry_selections(compiled, configuration, *, boundary_contexts=None):
    """Select reviewed U rows from actual physical categories and boundaries.

    A neighbouring unheated space needs its documented character. Neither a
    room name nor the construction's old reference_un20 is such evidence.
    Existing explicit selections must cover all elements and are validated by
    audit_selections. Source tilts may not be replaced by orientation bins.
    """
    elements = {e['id']: e for e in compiled['reference_elements']}
    if len(elements) != len(compiled['reference_elements']):
        raise ValueError('Duplicitní identifikátor referenčního prvku.')
    _,unconditioned=unconditioned_zones(compiled['actual'],compiled.get('quantities',()))
    retained=unconditioned_partition_ids(elements.values(),unconditioned)
    contexts = {key: value if isinstance(value, UnheatedBoundaryContext)
        else UnheatedBoundaryContext.model_validate(value)
        for key, value in (boundary_contexts or {}).items()}
    if set(contexts)-set(elements):
        raise ValueError('Kontext referenční hranice odkazuje na neznámý prvek.')
    if set(contexts)&retained:
        raise ValueError('Kontext systémové hranice nelze použít na konstrukci mezi nevytápěnými prostory.')
    if configuration.reference_selections:
        selections = dict(configuration.reference_selections)
        for ident, context in contexts.items():
            if ident not in selections or selections[ident].adjacent != context.adjacent:
                raise ValueError('Explicitní referenční výběr odporuje kontextu nevytápěné hranice.')
        audit_selections(compiled, configuration, selections, retained_partitions=retained)
        return {key:value for key,value in selections.items() if key not in retained}
    zones = {z.id: z for z in compiled['actual'].zones}
    design = configuration.envelope_design
    selections = {}
    for ident, e in elements.items():
        if ident in retained:continue
        element = e['element_kind']
        tilts = e.get('exact_source_tilts_deg', [])
        if element == 'attic-ceiling':
            element = 'ceiling'
        if element == 'internal':
            if not tilts:
                raise ValueError('Vnitřní prvek vyžaduje skutečnou orientaci nebo explicitní referenční výběr: '+ident)
            vertical = [60 < tilt < 120 for tilt in tilts]
            if any(vertical) and not all(vertical):
                raise ValueError('Sloučený vnitřní prvek míchá stěnu a strop; je nutné geometrické rozdělení: '+ident)
            element = 'wall' if all(vertical) else 'ceiling'
        args = dict(element=element)
        boundary = e['boundary']
        if boundary in ('Outdoors', 'Ground', 'Adiabatic'):
            if ident in contexts:
                raise ValueError('Kontext nevytápěného prostoru nepatří k této fyzické hranici: '+ident)
            args['adjacent'] = dict(Outdoors='outdoors', Ground='ground', Adiabatic='other_building')[boundary]
            if element in ('roof', 'window') and boundary == 'Outdoors':
                if not tilts:
                    raise ValueError('Referenční střecha nebo okno vyžaduje skutečný sklon: '+ident)
                if element=='roof' or 'curtain_wall_part' not in e:
                    args['tilt_deg'] = tilts[0]
        elif boundary in ('ExternalUnconditioned','IndirectGround'):
            args['adjacent']=e['adjacent']
            if ident in contexts and contexts[ident].adjacent!=args['adjacent']:
                raise ValueError('Zdrojové vymezení vnějšího nevytápěného souseda odporuje referenčnímu kontextu.')
        elif boundary == 'Internal':
            owners = [zones[e['zone_a']], zones[e['zone_b']]]
            conditioned = [_conditioned(z) for z in owners]
            if all(conditioned):
                if ident in contexts:
                    raise ValueError('Nevytápěný kontext odporuje dvěma upravovaným zónám: '+ident)
                if design is None:
                    raise ValueError('Generický vnitřní výběr vyžaduje doložené návrhové teploty: '+ident)
                args.update(adjacent='heated_space', design_temperature_difference_k=abs(
                    design.zone_temperatures_c[owners[0].id]-design.zone_temperatures_c[owners[1].id]))
            elif any(conditioned):
                if ident not in contexts:
                    raise ValueError('Chybí doložený charakter sousedního nevytápěného prostoru: '+ident)
                args['adjacent'] = contexts[ident].adjacent
            else:
                raise ValueError('Prvek mezi dvěma neupravovanými prostory vyžaduje explicitní doložený postup: '+ident)
        else:
            raise ValueError('Neznámá fyzická referenční hranice: '+ident)
        provenance = dict(element=e, context=contexts[ident].model_dump(mode='json') if ident in contexts else None,
            design_temperatures_c=design.zone_temperatures_c if design is not None else None)
        args['source_basis'] = dict(title='Geometrické přiřazení zdrojově ověřené referenční konstrukce',
            edition='ČSN 73 0540-2:2025; derived geometry selection', sha256=_digest(provenance),
            locator='preview.reference_elements/'+ident+'; physical category/boundary and exact source tilts; documented design temperatures/context')
        selection = penb_reference_values.Selection.model_validate(args)
        penb_reference_values.select(selection)
        selections[ident] = selection
    audit_selections(compiled, configuration, selections, retained_partitions=retained)
    return selections


def audit_selections(compiled,configuration,selections=None,*,retained_partitions=None):
    selections=configuration.reference_selections if selections is None else selections
    if not selections:return {}
    elements={e['id']:e for e in compiled['reference_elements']}
    if retained_partitions is None:
        retained_partitions=set()
        if configuration.reference_selection_policy=='source_checked_geometry':
            _,unconditioned=unconditioned_zones(compiled['actual'],compiled.get('quantities',()))
            retained_partitions=unconditioned_partition_ids(elements.values(),unconditioned)
    if set(selections)-retained_partitions!=set(elements)-retained_partitions:
        raise ValueError('Výběr referenčních hodnot musí pokrýt všechny použitelné prvky náhledu a žádný neznámý prvek.')
    zones={z.id:z for z in compiled['actual'].zones}
    mixed_doors={row['id']:row['curtain_wall']['mixed_door_areas_m2'] for row in compiled['envelope']
        if row.get('curtain_wall',{}).get('part_kind')=='mixed'}
    result={}
    for id_,selection in selections.items():
        if id_ in retained_partitions:continue
        meta=elements[id_]; boundary=meta['boundary']; kind=meta['element_kind']
        if kind in ['window','door','wall','roof'] and selection.element!=kind:
            raise ValueError('Referenční výběr neodpovídá fyzickému druhu konstrukce '+id_+'.')
        if kind in ['floor','attic-ceiling'] and selection.element not in ['floor','ceiling']:
            raise ValueError('Referenční výběr neodpovídá fyzickému druhu podlahy nebo stropu '+id_+'.')
        if boundary=='Outdoors' and selection.adjacent not in ['outdoors','ventilated_crawlspace'] or boundary=='Ground' and selection.adjacent!='ground' or boundary=='Adiabatic' and selection.adjacent!='other_building':
            raise ValueError('Referenční výběr odporuje sousednímu prostředí geometrie '+id_+'.')
        if boundary in ('ExternalUnconditioned','IndirectGround') and selection.adjacent!=meta['adjacent']:
            raise ValueError('Referenční výběr odporuje doloženému vnějšímu nevytápěnému sousedovi.')
        if boundary=='Internal':
            za,zb=zones[meta['zone_a']],zones[meta['zone_b']]
            conditioned=(_conditioned(za),_conditioned(zb))
            if all(conditioned) and selection.adjacent!='heated_space':
                raise ValueError('Konstrukce mezi vytápěnými zónami vyžaduje výběr vnitřního prvku '+id_+'.')
            if all(conditioned) and configuration.envelope_design is not None:
                temps=configuration.envelope_design.zone_temperatures_c
                if abs(selection.design_temperature_difference_k-abs(temps[za.id]-temps[zb.id]))>1e-8:
                    raise ValueError('Návrhový rozdíl teplot referenční příčky nesouhlasí s doloženými teplotami zón '+id_+'.')
            if any(conditioned) and not all(conditioned) and selection.adjacent not in ['unheated_attic_uninsulated_roof','unheated_internal','unheated_external']:
                raise ValueError('Konstrukce k nevytápěné zóně vyžaduje doložený charakter tohoto prostoru '+id_+'.')
            tilts=meta.get('exact_source_tilts_deg',[])
            if tilts and selection.element in ['wall','ceiling','floor']:
                is_wall=[60<t<120 for t in tilts]
                if selection.element=='wall' and not all(is_wall) or selection.element!='wall' and any(is_wall):
                    raise ValueError('Referenční výběr stěny a stropu neodpovídá orientaci příčky '+id_+'.')
        row=penb_reference_values.select(selection)
        if selection.element=='window' and boundary=='Outdoors' and 'curtain_wall_part' not in meta:
            tilts=meta.get('exact_source_tilts_deg',[])
            if not tilts:
                raise ValueError('Referenční výběr okna vyžaduje skutečný zdrojový sklon '+id_+'.')
            for tilt in tilts:
                # Inspect every original plane, not an averaged grouping angle.
                checked=penb_reference_values.Selection.model_validate({**selection.model_dump(), 'tilt_deg':tilt})
                penb_reference_values.select(checked)
        if selection.element=='roof':
            for tilt in meta.get('exact_source_tilts_deg',[]):
                checked=penb_reference_values.select(selection.model_copy(update={'tilt_deg':tilt}))
                if checked['required_un20_w_m2k']!=row['required_un20_w_m2k']:
                    raise ValueError('Sklon skutečné zdrojové střechy nesouhlasí s referenční větví; úhlové slučování nesmí zaměnit hranici 60 stupňů.')
        if 'curtain_wall_part' in meta:
            part = meta['curtain_wall_part']
            if part == 'mixed':
                area = mixed_doors[id_]
                components = {
                    kind: dict(area_m2=area[kind], required_un20_w_m2k=un20)
                    for kind, un20 in (('opaque', .30), ('translucent', 1.50))
                }
                un = math.fsum(part['area_m2']*part['required_un20_w_m2k']
                    for part in components.values())/meta['area_m2']
                row['mixed_door_components'] = components
            else:
                un = .30 if part=='opaque' else 1.50
            row.update(required_un20_w_m2k=un, recommended_u_w_m2k=None, curtain_wall_id=meta['curtain_wall_id'],
                source_locator='Vyhláška 264/2020 Sb., příloha 1 odst. 6 písm. b); zvláštní výplně LOP')
        result[id_]=row
    return result


def source_facade_area_ratio(compiled):
    """Decree Annex 1(6)(b): measure the facade at original plane angles."""
    geometry = compiled['geometry_audit']
    source_areas = {row['source_surface']: row['opaque_area_m2'] for row in geometry['surfaces']}
    source_areas.update({row['source_opening']: row['area_m2'] for row in geometry['openings']})
    if len(source_areas) != len(geometry['surfaces']) + len(geometry['openings']):
        raise ValueError('Zdrojové plochy fasády musí mít jedinečné identifikátory.')
    facade_areas = []
    glazing_areas = []
    consumed = set()
    angle_eps = penb_reference_values.GEOMETRY_ANGLE_EPS_DEG
    conditioned = {zone.id for zone in compiled['actual'].zones if _conditioned(zone)}
    projected = {row['id']: row['projected_skylight'] for row in compiled['envelope'] if 'projected_skylight' in row}
    mixed_doors = {row['id']:row['curtain_wall']['mixed_door_areas_m2'] for row in compiled['envelope']
        if row.get('curtain_wall',{}).get('part_kind')=='mixed'}
    for row in compiled['reference_elements']:
        if row['boundary'] != 'Outdoors' or row['zone_id'] not in conditioned:
            continue
        ids, tilts = row['source_ids'], row['exact_source_tilts_deg']
        if (not ids or len(ids) != len(tilts) or len(ids) != len(set(ids))
                or not set(ids) <= source_areas.keys() or consumed.intersection(ids)
                or any(not 0 <= tilt <= 180 for tilt in tilts)):
            raise ValueError('Referenční fasáda vyžaduje plochu a skutečný sklon každého zdrojového dílu právě jednou.')
        consumed.update(ids)
        areas = [source_areas[source_id] for source_id in ids]
        if (any(not math.isfinite(area) or area <= 0 for area in areas)
                or not math.isclose(math.fsum(areas), row['area_m2'], rel_tol=1e-9, abs_tol=1e-7)):
            raise ValueError('Zdrojové plochy referenční fasády nesouhlasí s plochou výpočtového prvku.')
        if row['id'] in projected:
            skylight = projected[row['id']]
            glazing_areas.append(skylight['vertical_translucent_area_m2'])
            facade_areas.append(skylight['vertical_translucent_area_m2']+skylight['vertical_opaque_area_m2'])
            continue
        vertical_area = math.fsum(area for area, tilt in zip(areas, tilts) if 60-angle_eps <= tilt <= 120+angle_eps)
        facade_areas.append(vertical_area)
        if row.get('curtain_wall_part') == 'translucent' or (row['element_kind']=='window' and 'curtain_wall_part' not in row):
            glazing_areas.append(vertical_area)
        elif row.get('curtain_wall_part') == 'mixed' and vertical_area:
            glazing_areas.append(mixed_doors[row['id']]['translucent'])
    facade, glazing = math.fsum(facade_areas), math.fsum(glazing_areas)
    return dict(vertical_facade_area_m2=facade, vertical_glazing_area_m2=glazing,
        glazing_to_facade_ratio=glazing/facade if facade else 0.,
        source_locator='Vyhláška 264/2020 Sb., příloha 1 odst. 6 písm. b)',
        exact_source_geometry_used=True)


def build_reference(compiled,configuration,*,purpose='classification',requirement_regime='nzeb_2022',
                    selection_policy='declared_legacy',boundary_contexts=None):
    """Build one independent complete thermal input and purpose-specific audit.

    Root orchestration must run this case through the thermal/system solver;
    primary reduction uses this purpose's own delivered energy and heat need.
    Existing declared-legacy numerical inputs remain unchanged by default.
    """
    penb_supply_air.validate_configuration(configuration)
    penb_passive_heat_recovery.validate_configuration(configuration)
    penb_reference_ventilation.validate_configuration(configuration)
    parameters=reference_parameters(purpose=purpose,requirement_regime=requirement_regime)
    requirement_regime=parameters['requirement_regime']
    if selection_policy not in SELECTION_POLICIES:
        raise ValueError('Neznámý režim výběru referenčních konstrukcí.')
    if selection_policy=='declared_legacy' and boundary_contexts:
        raise ValueError('Geometrické kontexty hranic nelze použít v deklarovaném legacy režimu.')
    c=configuration
    from . import penb_solar_shading
    c5_fixed=penb_solar_shading.selected(c)
    c5_aggregate=penb_solar_shading.aggregate_selected(c)
    if selection_policy=='source_checked_geometry':
        selections=geometry_selections(compiled,c,boundary_contexts=boundary_contexts)
        c=c.model_copy(update={'reference_selections':selections})
    compiled=dict(compiled)  # local audit slots only; actual/services are read-only
    fr=parameters['envelope_reduction_factor']
    raw=compiled['actual'].model_dump(mode='json');rows=compiled['envelope']
    actual_detail_links = raw.pop('operative_bridge_links', None)
    envelope_by_id={row['id']:row for row in rows}
    # The outer shell of a modelled unconditioned neighbour determines its
    # temperature. The prescribed envelope U applies to the interface on the
    # conditioned side, not to this auxiliary shell beyond the boundary.
    unconditioned_shell_zones=set()
    unconditioned_building_rooms=set()
    retained_partitions=set()
    if selection_policy=='source_checked_geometry':
        unconditioned_building_rooms,unconditioned_shell_zones=unconditioned_zones(
            compiled['actual'],compiled.get('quantities',()))
        retained_partitions=unconditioned_partition_ids(compiled['reference_elements'],unconditioned_shell_zones)
    if raw['partition_coupling']=='uncoupled_iso52016' and any(
            (p['zone_a'] in unconditioned_shell_zones)!=(p['zone_b'] in unconditioned_shell_zones) for p in raw['partitions']):
        raise ValueError('Adiabatický řez by přerušil tok do nevytápěného prostoru. Doložte jeho samostatné rozhraní ztue nebo zvolte výpočet se zachovaným prostupem.')
    shell_audit={}
    projected_skylight_reference={}
    mixed_door_reference={}
    refrigerated_zones=penb_refrigerated_envelope.zones(c)
    if bool(refrigerated_zones) != ('refrigerated_envelope_audit' in compiled):
        raise ValueError('Chybí ověřené podklady ČSN 14 8102 pro referenční obálku chladírny nebo mrazírny.')
    cold_envelope=compiled.get('refrigerated_envelope_audit',{})
    actual_source_package_zones={z['id'] for z in raw['zones'] if z.get('ground_source_packages') is not None}
    for zone in raw['zones']:
        zone.pop('ground_source_packages',None)
    facade_area_ratio=None
    if selection_policy=='source_checked_geometry':
        facade_area_ratio=source_facade_area_ratio(compiled)
        ratio=facade_area_ratio['glazing_to_facade_ratio']
    else:
        vertical=[e for e in rows if e['boundary']=='Outdoors' and 60<=e['tilt_deg']<=120]
        facade=sum(e['area_m2'] for e in vertical)
        windows=sum(e['area_m2'] for e in vertical if e.get('construction_kind',e['construction'])=='window')
        ratio=windows/facade if facade else 0.
    limits={};unheated_partitions={}
    selected=audit_selections(compiled,c,retained_partitions=retained_partitions)
    window_un=1.50 if selected else c.reference_window_un20 if c.reference_window_un20 is not None else c.reference_un20.get('window')
    envelope_u_cap_un=window_un+.4-ratio if window_un is not None else math.inf
    compiled['reference_value_audit']=selected
    compiled['reference_shading_audit']=[]
    compiled['reference_glazing_optics_audit']=[]
    compiled['reference_ventilation_recovery_audit']={}
    compiled['reference_internal_gain_fraction_audit']={}
    has_cooling=any(z['cooling_capacity_w']>0 and any(h['cooling_enabled'] for h in z['hours']) for z in raw['zones'])
    has_heating=any(
        z['heating_capacity_w']>0 and any(h['heating_enabled'] for h in z['hours']) for z in raw['zones'])
    cooling_without_heating=has_cooling and not has_heating
    has_local_humidity=any(use.future_fitout is not None and use.future_fitout.reference_for('humidity') is not None
        for use in c.zones.values())
    for z in raw['zones']:
        zone_id=z['id']
        use=c.zones[zone_id]
        service=compiled['services']['zones'][zone_id]
        unconditioned_shell=zone_id in unconditioned_shell_zones
        unconditioned_building_room=zone_id in unconditioned_building_rooms
        supply_profile=(c.reference_ventilation_supply_profiles or {}).get(purpose,{}).get(z['id'])
        passive_settings=(c.reference_passive_balanced_heat_recovery or {}).get(purpose,{}).get(z['id'])
        fan_design=penb_reference_ventilation.fan_design_for(c,purpose=purpose,zone_id=z['id'])
        ventilation_facts=penb_reference_ventilation.zone_facts(c,purpose=purpose,zone_id=zone_id)
        combined_basis=ventilation_facts.combined_hourly_air_treatment_basis if ventilation_facts else None
        detailed_basis=ventilation_facts.detailed_hourly_air_treatment_basis if ventilation_facts else None
        if combined_basis is not None and (not has_heating or not (has_cooling or has_local_humidity)):
            raise ValueError('Kombinovaná hodinová referenční VZT vyžaduje vytápění a chlazení nebo místní úpravu vlhkosti v budově.')
        if unconditioned_shell:
            if not unconditioned_building_room and any(v is not None for v in (supply_profile,passive_settings,fan_design,combined_basis,detailed_basis)):
                raise ValueError('Referenční spotřebu VZT nelze přiřadit nevytápěnému prostoru mimo hodnocenou budovu.')
            for surface in z['surfaces']:
                entry=envelope_by_id[surface['id']]
                limits[surface['id']]=entry['u_w_m2k']
                selected[surface['id']].update(applied_to_reference_surface=False,
                    source_locator='Mimo systémovou hranici. V obou referencích převzato skutečné U a skladba.')
                shell_audit[surface['id']]=dict(zone_id=z['id'],source_ids=entry['source_ids'],
                    retained_u_w_m2k=entry['u_w_m2k'],retained_surface_sha256=_digest(surface),
                    purpose=purpose,source_locator='Zákon 406/2000 Sb. § 2 odst. 1 písm. t); vyhláška 264/2020 Sb. příloha 1 odst. 2 a 6')
            if unconditioned_building_room:
                lighting_audit=_apply_reference_lighting(z,service,use)
                lighting_audit.update(unconditioned_building_room=True,
                    applicability_source='Vyhláška 264/2020 Sb., § 4 odst. 9 písm. e) a příloha 1 tabulka 1')
                compiled['reference_internal_gain_fraction_audit'][zone_id]=lighting_audit
            if not (unconditioned_building_room and use.mechanical_ventilation):
                compiled['reference_ventilation_recovery_audit'][zone_id]=dict(
                    mode='retained_unconditioned_neighbour', reference_recovery_applied=False,
                    physical_airflow_changed=False)
                continue
        # An actual upstream output is never inherited by a reference. Its
        # prescribed boundary needs its own source, role and H-law parameter.
        z.pop('ventilation_supply_profile',None)
        z.pop('passive_balanced_heat_recovery',None)
        # Table 1 places the annual H coefficient under mechanical ventilation.
        # Outdoor air admitted naturally keeps its outdoor temperature.
        rule=penb_reference_ventilation.selected_rule(c,purpose=purpose,zone_id=z['id'],residential=service['residential'])
        reference_flow = service.get('reference_outdoor_flow_m3_h', service['outdoor_flow_m3_h'])
        reference_mechanical_flow = service.get('reference_outdoor_flow_m3_h', service['mechanical_flow_m3_h'])
        natural_ventilation=not use.mechanical_ventilation
        without_heating_recovery=cooling_without_heating or natural_ventilation or (z['id'] in refrigerated_zones and z['heating_capacity_w']<=0
            and (not use.mechanical_ventilation or not any(reference_flow))) or (
            unconditioned_building_room and not any(reference_flow))
        if fan_design is not None and (fan_design.fan_count!=service['fan_count'] or
                max(reference_mechanical_flow,default=0)>fan_design.nominal_flow_m3_h):
            raise ValueError('Referenční ventilátor nemá dostatečný doložený jmenovitý průtok nebo odpovídající počet zařízení; upravte podklady, nikoli hodinový tok.')
        z['reference_ventilation_recovery']=rule.model_dump(mode='json') if (
            not without_heating_recovery and supply_profile is None and passive_settings is None
            and combined_basis is None and detailed_basis is None) else None
        z['ventilation_heat_recovery']=None
        if supply_profile is not None:
            penb_supply_air.validate_binding(supply_profile,zone_id=z['id'],role=purpose+'_reference',
                eligible_flow=reference_flow,unrecovered_flow=service['infiltration_flow_m3_h'],
                hours=z['hours'][744:],residential=service['residential'])
            z['ventilation_supply_profile']=supply_profile.model_dump(mode='json')
        elif passive_settings is not None:
            z['passive_balanced_heat_recovery']=penb_passive_heat_recovery.bind(
                passive_settings.component,zone_id=z['id'],role=purpose+'_reference',
                eligible_flow=reference_flow,unrecovered_flow=service['infiltration_flow_m3_h'],
                hours=z['hours'][744:],service=dict(service, mechanical_flow_m3_h=reference_mechanical_flow),
                reference_settings=passive_settings).model_dump(mode='json')
        elif detailed_basis is not None:
            compiled['reference_ventilation_recovery_audit'][zone_id]=dict(
                mode='detailed_hourly_air_treatment', source_basis=detailed_basis.model_dump(mode='json'),
                annual_heating_recovery_efficiency=None if without_heating_recovery else rule.sensible_efficiency,
                annual_heating_coefficient_applied_to_hourly_air=False,
                physical_airflow_changed=False,infiltration_recovered=False,actual_recovery_inherited=False)
        elif combined_basis is not None:
            compiled['reference_ventilation_recovery_audit'][zone_id]=dict(
                mode='active_hourly_air_treatment', source_basis=combined_basis.model_dump(mode='json'),
                fan_design=fan_design.model_dump(mode='json') if fan_design is not None else None,
                annual_heating_recovery_efficiency=rule.sensible_efficiency,
                annual_heating_coefficient_applied_to_hourly_air=False, physical_airflow_changed=False,
                infiltration_recovered=False, actual_recovery_inherited=False)
        elif without_heating_recovery:
            compiled['reference_ventilation_recovery_audit'][z['id']]=dict(
                mode=('natural_ventilation_without_mechanical_recovery' if natural_ventilation
                    else 'unconditioned_without_mechanical_flow' if unconditioned_building_room
                    else 'cooling_only_without_mechanical_recovery'), reference_recovery_applied=False,
                **(dict(outdoor_supply_temperature=True, infiltration_recovered=False,
                    legal_locator='Vyhláška 264/2020 Sb. § 2 písm. e) a f), příloha 1 odst. 2 a tabulka 1 oddíl Nucené větrání',
                    thermal_locator='ČSN EN ISO 52016-1 čl. 6.5.10.1 a 6.5.10.2')
                    if natural_ventilation else {}))
        else:compiled['reference_ventilation_recovery_audit'][z['id']]=dict(
            model=rule.model_dump(mode='json'),
            physical_airflow_changed=False,infiltration_recovered=False,
            mechanical_equipment_implied=False,actual_recovery_inherited=False,
            **penb_reference_ventilation.method_attribution(rule),
            hourly_heating_power_gate=False,full_normative_validation=False)
        for i,h in enumerate(z['hours']):
            n=(i-744)%8760
            h['airflow_m3_h']=reference_flow[n]+service['infiltration_flow_m3_h']
            h['reference_ventilation_airflow_m3_h']=reference_mechanical_flow[n] if z['reference_ventilation_recovery'] is not None else 0.
            h['mechanical_airflow_m3_h']=0.
        if unconditioned_shell:
            compiled['reference_ventilation_recovery_audit'].setdefault(zone_id,{}).update(
                unconditioned_building_room=True,
                applicability_source='Vyhláška 264/2020 Sb., § 4 odst. 9 písm. e) a příloha 1 tabulka 1',
                reference_ventilation_method=('prescribed_supply_temperature' if supply_profile is not None
                    else 'passive_component' if passive_settings is not None
                    else 'detailed_hourly_air_treatment' if detailed_basis is not None
                    else 'active_hourly_air_treatment' if combined_basis is not None
                    else 'annual_heating_coefficient' if z['reference_ventilation_recovery'] is not None else None))
            continue
        compiled['reference_internal_gain_fraction_audit'][zone_id]=_apply_reference_lighting(z,service,use)
        design=c.envelope_design.zone_temperatures_c[z['id']] if c.envelope_design is not None else max((h['heating_setpoint_c'] for h in z['hours'] if h['heating_enabled']),default=20)
        e1=penb_czech.zone_temperature_factor(design)
        for surface in z['surfaces']:
            entry=envelope_by_id[surface['id']];mat=entry['construction']
            if surface.get('thermal_shutter') is not None:
                from .penb_window_shutters import restore_reference_surface
                restore_reference_surface(surface,compiled.get('actual_window_shutter_audit',[]))
            if surface['id'] in cold_envelope:
                cold = cold_envelope[surface['id']]
                u = cold['reference_u_w_m2k']
                if cold['normative_lookup'] != 'documented_input' and surface['id'] in selected:
                    selected[surface['id']].update(
                        required_un20_w_m2k=None, recommended_u_w_m2k=None,
                        required_normative_u_w_m2k=cold['required_normative_u_w_m2k'],
                        source_locator=cold['source_locator'], source_basis=cold['source_basis'])
            else:
                selection=selected.get(surface['id'])
                un=selection['required_un20_w_m2k'] if selection is not None else c.reference_un20[mat]
                mixed=selection.get('mixed_door_components') if selection is not None else None
                u=fr*e1*un
                cap=fr*e1*envelope_u_cap_un
                if mixed is not None:
                    components={}
                    for kind, part in mixed.items():
                        part_u=min(fr*e1*part['required_un20_w_m2k'],cap)
                        components[kind]=dict(part, reference_u_w_m2k=part_u,
                            reference_conductance_w_k=part_u*part['area_m2'])
                    h=math.fsum(part['reference_conductance_w_k'] for part in components.values())
                    u=h/surface['area_m2']
                    mixed_door_reference[surface['id']]=dict(components=components,
                        reference_conductance_w_k=h, equivalent_reference_u_w_m2k=u)
                else:
                    u=min(u,cap)
            ri=.13 if surface['kind']=='window' else 1/(surface['hci_w_m2k']+surface['hri_w_m2k']);rs=.04 if surface['kind']=='window' else 1/24.14
            projected=entry.get('projected_skylight')
            solver_u=u
            if projected is not None:
                solver_u=u*projected['area_ratio']
                projected_skylight_reference[surface['id']]=dict(u_on_heat_transfer_area_w_m2k=u,
                    u_on_projection_w_m2k=solver_u,conductance_w_k=u*projected['heat_transfer_area_m2'],
                    projected_area_m2=projected['projected_area_m2'],heat_transfer_area_m2=projected['heat_transfer_area_m2'],
                    system_boundary_area_m2=projected['projected_area_m2'])
            resistance=1/solver_u-ri-rs
            if resistance<=0:raise ValueError('Nekladný odpor pracovní referenční konstrukce.')
            surface['resistance_m2k_w']=resistance;limits[surface['id']]=u
            if surface['boundary']=='ground' and z.get('ground',{}).get('method') in ['ISO-13370:2017-slab-no-edge-insulation','ISO-13370:2017-slab-annex-D-edge-insulation','ISO-13370:2017-slab-annex-E-room']:
                g=z['ground']['allocation']['slab'] if z['ground']['method']=='ISO-13370:2017-slab-annex-E-room' else z['ground']
                # Reference U is for the construction, not its ground path.
                floor_rse=g.get('floor_u_exterior_surface_resistance_m2k_w')
                if floor_rse is None:floor_rse=g['exterior_surface_resistance_m2k_w']
                g['floor_resistance_m2k_w']=1/u-g['interior_surface_resistance_m2k_w']-floor_rse
                if g['floor_resistance_m2k_w']<=0:raise ValueError('Referenční podlaha nemá kladný odpor vrstev.')
                surface['resistance_m2k_w']=g['floor_resistance_m2k_w']
            if surface['boundary']=='ground' and z.get('ground',{}).get('method')=='ISO-13370:2017-basement':
                g=z['ground'];role=surface['ground_role']
                ri=g['interior_surface_resistance_m2k_w'] if role=='floor' else g['wall_interior_surface_resistance_m2k_w']
                declared_re=g.get('floor_u_exterior_surface_resistance_m2k_w' if role=='floor' else 'wall_u_exterior_surface_resistance_m2k_w')
                re=declared_re if declared_re is not None else g['exterior_surface_resistance_m2k_w'] if role=='floor' else g['wall_exterior_surface_resistance_m2k_w']
                value=1/u-ri-re
                if value<=0:raise ValueError('Referenční zemní konstrukce nemá kladný fyzický odpor.')
                g['floor_resistance_m2k_w' if role=='floor' else 'wall_resistance_m2k_w']=value
                surface['resistance_m2k_w']=value
            optics=c.constructions[mat].glazing_optics
            if projected is not None and 'optical_facets' in projected:
                from . import penb_projected_skylight
                rule=c.reference_glazing_optics
                if rule is None:
                    raise ValueError('Hodinová optika světlíku vyžaduje samostatný referenční základ solárního faktoru.')
                values, balance=penb_projected_skylight.optical_gain(projected,compiled['projected_skylight_incident_planes'],
                    reference_optics=rule,manual_reference_blind=c.reference_blind_control=='iso52016_manual')
                plane=surface['solar_plane']+'__'+purpose
                for n,hour in enumerate(z['hours']):
                    hour['irradiation_w_m2'][plane]=values[(n-744)%8760]
                surface['solar_plane']=plane
                surface['window_solar_transmittance']=1.
                projected_skylight_reference[surface['id']].update(optical_balance=balance,
                    optical_area_basis=projected['optical_source_basis'],
                    reference_glazing_basis=rule.source_basis.model_dump(mode='json'),
                    reference_solar_factor=.5,source_locator='Vyhl. 264/2020 příl. 1 tab. 1; ISO 52016-1 Eq. (69), E.2.2 a G.2.2.1.2')
                continue
            if entry.get('construction_kind',mat)=='window' or entry.get('construction_kind',mat)=='door' and optics is not None:
                rule=c.reference_glazing_optics
                if rule is not None and optics is None:
                    raise ValueError('Výslovná referenční optika vyžaduje skutečný doložený podíl prosklení každého okna '+surface['id']+'.')
                correction=rule.incidence_correction_factor if rule is not None else 1.
                fraction=optics.glazing_fraction if optics else 1.
                curtain_optics=entry.get('curtain_wall',{}).get('optics')
                if curtain_optics is not None:
                    fraction=curtain_optics['glazing_fraction']
                fixed_in_irradiance=c5_fixed and surface['boundary']=='outdoors'
                near_planes = compiled.get('solar', {}).get('element_shading_audit', {}).get('near_shaded_planes', ())
                near_in_irradiance = surface['solar_plane'] in near_planes
                detailed_in_irradiance = (surface['boundary']=='outdoors' and c.solar_evidence is not None
                    and c.solar_evidence.method=='iso52016_detailed')
                fixed_factor = 1. if near_in_irradiance or detailed_in_irradiance else c.fixed_shading_factor
                surface['window_solar_transmittance']=.5*correction*fraction*(1 if fixed_in_irradiance else fixed_factor)
                compiled['reference_glazing_optics_audit'].append(dict(surface_id=surface['id'],
                    reference_solar_factor=.5,solar_factor_basis=rule.solar_factor_basis if rule else 'legacy_interpretation_not_independently_accepted',
                    incidence_correction_factor=correction,glazing_fraction=fraction,
                    fixed_shading_factor=fixed_factor,
                    **(dict(net_glass_area_m2=curtain_optics['net_glass_area_m2'],
                        curtain_wall_id=entry['curtain_wall']['id']) if curtain_optics is not None else {}),
                    effective_before_active_shading=surface['window_solar_transmittance'],
                    actual_glass_incidence_rule_inherited=False,
                    source_basis=rule.source_basis.model_dump(mode='json') if rule else None,
                    complete_reference_optics_accepted=False))
                if fixed_in_irradiance:
                    compiled['reference_glazing_optics_audit'][-1].update(
                        fixed_obstacle_application='Eq69_pure_beam_irradiance_not_glass_transmittance',
                        optical_transmittance_without_obstacle_factor=surface['window_solar_transmittance'])
                if near_in_irradiance:
                    compiled['reference_glazing_optics_audit'][-1].update(
                        fixed_obstacle_application='Annex_F1_window_geometry_in_irradiance',
                        optical_transmittance_without_obstacle_factor=surface['window_solar_transmittance'])
                elif detailed_in_irradiance:
                    compiled['reference_glazing_optics_audit'][-1].update(
                        fixed_obstacle_application='source_bound_detailed_skyline_in_irradiance',
                        optical_transmittance_without_obstacle_factor=surface['window_solar_transmittance'])
                if surface['boundary']=='outdoors' and c.reference_blind_control=='iso52016_manual':
                    orientation=penb_shading.reference_orientation(entry['azimuth_deg'],entry['tilt_deg'])
                    if orientation['eligible']:
                        plane=surface['solar_plane'];blind_plane=plane+'__reference_manual_blind'
                        values=[h['irradiation_w_m2'][plane] for h in z['hours']]
                        # An aggregate-total coefficient is embedded in g, so the heat
                        # plane stays raw; only the controller sees the post-fixed value.
                        # With no explicit evidence retain the historical raw controller.
                        control_values=[v*c.fixed_shading_factor for v in values] if c5_aggregate else values
                        control=penb_shading.manual_factors(control_values)
                        for h,factor,value in zip(z['hours'],control['factors'],values):
                            h['irradiation_w_m2'][blind_plane]=value*factor
                        surface['solar_plane']=blind_plane
                        compiled['reference_shading_audit'].append(dict(surface_id=surface['id'],orientation=orientation,
                            closed_hours=sum(f<1 for f in control['factors'][744:]),
                            fixed_obstacle_factor=fixed_factor,active_closed_factor=.2,
                            source_locator=control['source_locator'],threshold_equality=control['threshold_equality'],
                            irradiance_before_active_shading=True,independent_of_actual_blind_control=True))
                        if near_in_irradiance:
                            compiled['reference_shading_audit'][-1].update(
                                control_irradiance='after_fixed_obstacles_before_active_blind',
                                selected_obstacle_operator='Annex_F1_window_geometry_in_irradiance',
                                heat_plane_contains_fixed_factor=True,
                                glass_transmittance_contains_fixed_factor=False)
                        if fixed_in_irradiance or c5_aggregate:
                            compiled['reference_shading_audit'][-1].update(
                                control_irradiance='after_fixed_obstacles_before_active_blind',
                                selected_obstacle_operator=('ISO52016_Eq69_pure_beam_only' if fixed_in_irradiance else 'cz264_C5_aggregate_total_irradiance'),
                                fixed_obstacle_method=(penb_solar_shading.METHOD if fixed_in_irradiance else 'published_C5_aggregate_total_convention'),
                                heat_plane_contains_fixed_factor=fixed_in_irradiance,
                                glass_transmittance_contains_fixed_factor=not fixed_in_irradiance,
                                national_operator_identity_independently_established=False if c5_aggregate else None,
                                full_ISO_detailed_obstacle_choice_verified=False)
        z['thermal_bridges_w_k']=fr*.02*sum(s['area_m2'] for s in z['surfaces'] if s['boundary']!='adiabatic')
        z.pop('thermal_bridges_basis',None)
    conditioned_ids={z.id for z in compiled['actual'].zones if _conditioned(z)}
    reference_zone_by_id={z['id']:z for z in raw['zones']}
    retained_partition_hashes={}
    for p in raw['partitions']+raw['internal_masses']:
        if p['id'] in retained_partitions:
            retained_partition_hashes[p['id']]=_digest(p)
            continue
        owners={p['zone_a'],p['zone_b']}
        conditioned=owners & conditioned_ids
        envelope_partition=len(owners)==2 and len(conditioned)==1
        cold_wall = cold_envelope.get(p['id'])
        if cold_wall is not None:
            if not envelope_partition or conditioned != {cold_wall['zone_id']}:
                raise ValueError('Referenční stěna chladírny neodpovídá skutečné systémové hranici.')
            u = cold_wall['reference_u_w_m2k']
            unheated_partitions[p['id']] = dict(cold_wall,
                conditioned_zone_id=cold_wall['zone_id'], adjacent=c.reference_selections[p['id']].adjacent)
            selected[p['id']] = dict(selected[p['id']],
                required_un20_w_m2k=None, recommended_u_w_m2k=None,
                required_normative_u_w_m2k=cold_wall['required_normative_u_w_m2k'],
                source_locator=cold_wall['source_locator'], source_basis=cold_wall['source_basis'])
        elif selected:
            row=selected[p['id']];rule=c.reference_selections[p['id']]
            if rule.adjacent=='heated_space':
                u=row['recommended_u_w_m2k']
                if u is None:raise ValueError('Vybraný vnitřní referenční prvek nemá ověřenou doporučenou hodnotu.')
            else:
                if not envelope_partition:raise ValueError('Referenční konstrukce k nevytápěnému prostoru vyžaduje právě jednu upravovanou stranu.')
                owner_id,=conditioned
                owner=reference_zone_by_id[owner_id]
                design=c.envelope_design.zone_temperatures_c[owner_id] if c.envelope_design is not None else max((h['heating_setpoint_c'] for h in owner['hours'] if h['heating_enabled']),default=20)
                if owner_id in refrigerated_zones:
                    raise ValueError('Referenční hranice chladírny nebo mrazírny k nevytápěné zóně vyžaduje doložený výběr podle ČSN 14 8102.')
                factor=fr*penb_czech.zone_temperature_factor(design)
                uncapped=factor*row['required_un20_w_m2k']
                cap=factor*envelope_u_cap_un
                u=min(uncapped,cap)
                unheated_partitions[p['id']]=dict(conditioned_zone_id=owner_id,
                    adjacent_zone_id=next(iter(owners-conditioned)),adjacent=rule.adjacent,
                    design_indoor_temperature_c=design,uncapped_u_w_m2k=uncapped,cap_w_m2k=cap,
                    reference_u_w_m2k=u,source_locator='Vyhláška 264/2020 Sb., příloha 1 odst. 6 písm. b), (5)–(8)')
        else:
            u=c.reference_un20[compiled.get('partition_constructions',{}).get(p['id'],'internal')]
        p['resistance_m2k_w']=1/u-(.17 if p['kind']=='window' else 2/7.63)
        if p['resistance_m2k_w']<=0:raise ValueError('Nekladný referenční odpor příčky.')
        if envelope_partition:
            limits[p['id']]=u
    # C_R=165 kJ/(m²K) is an EFFECTIVE zone capacity, not a target sum of
    # physical wall nodes. Preserve the documented capacities unless an
    # explicit reference construction is supplied; never rescale the house.
    capacity_inputs=c.reference_capacity_inputs
    required={e['construction'] for e in rows if e.get('construction_kind',e['construction']) not in ['window','door']}
    required.update(compiled.get('partition_constructions',{}).get(p['id'],'internal') for p in raw['partitions']+raw['internal_masses'] if p['kind']=='opaque')
    if capacity_inputs and set(capacity_inputs)!=required:
        raise ValueError('Referenční kapacitní vstupy musí přesně pokrýt použité neprůsvitné konstrukce; neznámé kapacity se neškálují.')
    capacity_rows={k:penb_capacity.calculate(v) for k,v in capacity_inputs.items()}
    if capacity_rows:
        by_id={e['id']:e for e in rows}
        for z in raw['zones']:
            if z['id'] in unconditioned_shell_zones:continue
            for s in z['surfaces']:
                key=by_id[s['id']]['construction']
                if key in capacity_rows:
                    s.update({k:capacity_rows[key][k] for k in ['capacity_j_m2k','mass_class']})
        for p in raw['partitions']+raw['internal_masses']:
            if p['id'] in retained_partitions:continue
            key=compiled.get('partition_constructions',{}).get(p['id'],'internal')
            if p['kind']=='opaque':p.update({k:capacity_rows[key][k] for k in ['capacity_j_m2k','mass_class']})
    aggregate=[];capacity_decomposition_required=[]
    for z in raw['zones']:
        use=c.zones[z['id']]
        declared=use.reference_internal_capacity
        if declared is not None and (declared.method!='declared_aggregate_internal' or declared.capacity_j_m2k!=165000.):
            raise ValueError('Česká referenční agregovaná vnitřní kapacita vyžaduje doložených 165000 J/(m²K); nelze převzít skutečné B.17.')
        conditioned=z['id'] in conditioned_ids and z['id'] not in unconditioned_shell_zones
        has_internal_mass=any(p['zone_a']==z['id'] for p in raw['internal_masses'])
        if conditioned:
            if has_internal_mass and (declared is not None or use.internal_capacity is not None and use.internal_capacity.method=='declared_aggregate_internal'):
                raise ValueError('Referenční C_R s explicitní hmotou uvnitř zóny vyžaduje doložené rozdělení; nelze jej přičíst dvakrát.')
            if has_internal_mass:
                # Retain the explicitly modelled surfaces until a supported
                # decomposition of their effective storage is available.
                # Adding 165k on top would count the same internal mass twice.
                capacity_decomposition_required.append(z['id'])
                continue
            # C_R is a prescribed reference input, not a missing physical
            # property of the user's building. B.17 describes ACTUAL air and
            # furniture only; inheriting its 10k in the reference was wrong.
            # The aggregate includes internal construction mass; exterior
            # constructions retain their independent physical capacities.
            z['air_furniture_capacity_j_m2k']=165000.
            aggregate.append(dict(zone_id=z['id'],capacity_j_m2k=165000.,source_locator='Vyhl.264/2020 ve znění222/2024 příloha1 tabulka1 C_R; aggregate internal input option ISO52016 §6.5.11',exterior_capacities_scaled=False,
                explicitly_declared=declared is not None,automatically_applied_legal_reference=declared is None,
                reference_area_basis='internal_floor_area',includes='air_furniture_and_internal_constructions',
                separately_modelled_internal_construction_mass_present=False,
                source_basis=declared.source_basis.model_dump(mode='json') if declared is not None else None))
    compiled['reference_capacity_audit']=dict(method='czech_internal_aggregate_no_envelope_scaling' if aggregate else 'explicit_construction_capacities' if capacity_rows else 'inherited_actual_capacities_unverified_reference',
        construction_inputs=capacity_rows,automatic_scaling=False,reference_effective_j_m2k=165000.,
        aggregate_internal_inputs=aggregate,
        parameter_convention_supported=True,source_url='https://www.e-sbirka.cz/sb/2020/264',
        vendor_explanation_url='https://deksoft.eu/technicke-forum/technicka-knihovna/story-199',
        internal_mass_decomposition_required_zones=capacity_decomposition_required,
        reference_effective_capacity_verified=False,
        reason='Referenční vnitřní agregovaná kapacita 165 kJ/(m²K) se pro upravovanou zónu použije automaticky na vnitřní podlahovou plochu bez škálování obálky; úplný nezávislý roční test a rozdělení odděleně zadané vnitřní hmoty zůstávají k ověření.')
    role_inventories=(c.internal_mass_inventories_by_role or {}).get(purpose,{})
    role_inventory_audit={}
    if role_inventories:
        raw,role_inventory_audit=penb_reference_mass_inventory.apply_reference_to_case(raw,role_inventories)
        compiled.setdefault('explicit_internal_mass_inventory_audit',{})[purpose]=role_inventory_audit
        # A complete source-defined budget closes only the selected zones.
        # Retain real outstanding zones rather than a stale pre-application
        # warning, and never equate accounting closure with norm acceptance.
        capacity_decomposition_required=[zid for zid in capacity_decomposition_required
            if zid not in role_inventory_audit or not role_inventory_audit[zid]['selected_budget_accounting_closed']]
        compiled['reference_capacity_audit'].update(
            internal_mass_decomposition_required_zones=capacity_decomposition_required,
            explicit_inventory_applied_zones=sorted(role_inventory_audit),
            explicit_inventory_prescribed_CR_verified_zones=sorted(zid for zid,a in role_inventory_audit.items()
                if a['selected_reference_budget_kj_m2k']==165. and a['selected_budget_accounting_closed']))
    if getattr(c,'reference_internal_mass_policy',None)=='require_source_inventory':
        if capacity_decomposition_required:
            raise ValueError('Chybí úplné zdrojové rozdělení referenční C_R=165kJ/(m²K) pro účel '+purpose+
                ' a zóny '+', '.join(sorted(capacity_decomposition_required))+'. Doložte vlastní inventář internal_mass_inventories_by_role; hmotu nelze zdvojit ani automaticky přeškálovat.')
        compiled['reference_capacity_audit'].update(source_inventory_policy='require_source_inventory',
            reference_internal_CR_operands_closed=True,
            independent_normative_validation_complete=False)
    external_neighbour_audit=None
    if c.external_unconditioned_neighbours is not None:
        from .penb_unconditioned_main import rebuild_reference as rebuild_external_unconditioned
        external_neighbour_audit=rebuild_external_unconditioned(raw,rows,c.external_unconditioned_neighbours,limits,purpose,parameters['thermal_bridge_delta_u_w_m2k'])
    numerical_actual=(c.numerical_ground_domains_by_role or {}).get('actual',{})
    numerical_domains=(c.numerical_ground_domains_by_role or {}).get(purpose,{})
    if set(numerical_domains)!=set(numerical_actual):
        raise ValueError('Každá reference numerické zeminy potřebuje své úplné nově stanovené domény a standardizované výsledky.')
    if numerical_domains:
        from .penb_ground_numerical_domain import apply_raw as apply_numerical_ground
        apply_numerical_ground(raw['zones'],rows,numerical_domains,declared_u=limits)
    role_packages=(c.ground_property_packages_by_role or {}).get(purpose,{})
    if actual_source_package_zones-set(role_packages):
        raise ValueError('An actual source ground package needs an independently rebuilt package for each reference purpose; legacy fallback is not selected silently.')
    for zone in raw['zones']:
        if zone['id'] in role_packages:
            zone['ground_source_packages']=[p.model_dump(mode='json') for p in role_packages[zone['id']]]
    protected_floors=compiled.get('cold_store_floor_audit',{})
    if protected_floors:
        from . import penb_cold_store_floor
        penb_cold_store_floor.apply_role(raw,protected_floors,purpose,parameters['thermal_bridge_delta_u_w_m2k'])
    raw['name']+=' · pracovní česká reference'+(' · požadavek' if purpose=='requirement' else '')
    case=epb_building.Building.model_validate(raw)
    audit={key:compiled[key] for key in AUDIT_KEYS}
    if actual_detail_links:
        audit['coupled_thermal_bridges'] = dict(method='statutory-reference-envelope-surcharge',
            actual_detail_links_excluded=True, delta_u_w_m2k=parameters['thermal_bridge_delta_u_w_m2k'],
            conductance_by_zone_w_k={z.id:z.thermal_bridges_w_k for z in case.zones},
            source_locator='Vyhláška 264/2020 Sb., příloha 1 odst. 4 a tabulka 1')
    if shell_audit:
        retained_faces={s.id:s for z in case.zones if z.id in unconditioned_shell_zones for s in z.surfaces}
        for face_id,row in shell_audit.items():
            face=retained_faces.get(face_id)
            if face is None or _digest(face.model_dump(mode='json'))!=row['retained_surface_sha256']:
                raise ValueError('Referenční adaptér změnil fyzický povrch nevytápěného prostoru mimo systémovou hranici.')
        audit['retained_unconditioned_shell']=shell_audit
    if retained_partition_hashes:
        partitions_by_id={p.id:p for p in [*case.partitions,*case.internal_masses]}
        partition_meta={e['id']:e for e in compiled['reference_elements'] if e['id'] in retained_partitions}
        for ident,digest in retained_partition_hashes.items():
            p=partitions_by_id.get(ident)
            if p is None or _digest(p.model_dump(mode='json'))!=digest:
                raise ValueError('Referenční adaptér změnil příčku mimo systémovou hranici mezi nevytápěnými prostory.')
        audit['retained_unconditioned_partitions']={ident:dict(
            source_ids=partition_meta[ident]['source_ids'],zones=[partition_meta[ident]['zone_a'],partition_meta[ident]['zone_b']],
            retained_partition_sha256=digest,source_locator='Vyhláška 264/2020 Sb., příloha 1 odst. 2')
            for ident,digest in retained_partition_hashes.items()}
    if unheated_partitions:
        audit['unheated_envelope_partitions']=unheated_partitions
    if projected_skylight_reference:
        audit['projected_skylights']=projected_skylight_reference
    if mixed_door_reference:
        audit['curtain_wall_mixed_doors']=mixed_door_reference
    if facade_area_ratio is not None:
        audit['facade_area_ratio']=facade_area_ratio
    if cold_envelope:
        audit['refrigerated_envelope']=cold_envelope
    if protected_floors:
        audit['cold_store_floor']={element_id:floor['roles'][purpose] for element_id,floor in protected_floors.items()}
    if external_neighbour_audit is not None:audit['external_unconditioned_input_audit']=external_neighbour_audit
    if role_inventory_audit:
        audit['explicit_internal_mass_inventory']=role_inventory_audit
    if role_packages:
        package_audit={z.id:penb_ground_property_package.build_for_zone(z,calculation_role=purpose)['audit'] for z in case.zones if z.ground_source_packages is not None}
        compiled.setdefault('source_ground_property_package_audit',{})[purpose]=package_audit
        audit['source_ground_property_package']=package_audit
    if any(z.ventilation_supply_profile is not None for z in case.zones):
        audit['ventilation_supply_audit']=penb_supply_air.audit_rows(case.zones)
    if any(z.passive_balanced_heat_recovery is not None for z in case.zones):
        audit['passive_heat_recovery_audit']=penb_passive_heat_recovery.audit_rows(case.zones)
    audit.update(parameters=parameters,selection_policy=selection_policy,
        actual_input_unchanged=True,configuration_unchanged=True,
        implementation_sha256=IMPLEMENTATION_SHA256,
        complete_reference_calculation_accepted=False)
    return dict(case=case,limits=limits,audit=audit,purpose=purpose,
        requirement_regime=requirement_regime,
        thermal_input_sha256=_digest(case.model_dump(mode='json')),
        full_czech_penb_validated=False,can_issue=False)



def build_references(compiled, configuration, *, requirement_regime,
                     requirement_applicable=True, selection_policy='declared_legacy',
                     boundary_contexts=None):
    """Separate independent inputs even when both purposes share f_R=.7."""
    if not isinstance(requirement_applicable, bool):
        raise ValueError('Použitelnost požadavku musí být explicitní ano/ne.')
    if requirement_applicable and requirement_regime not in REGIMES:
        raise ValueError('Použitelná požadavková reference vyžaduje známý režim.')
    if not requirement_applicable and (configuration.reference_ventilation_supply_profiles or {}).get('requirement'):
        raise ValueError('Profil požadavkové reference nemůže zůstat nepoužitý v režimu bez požadavkového výpočtu.')
    if not requirement_applicable and (configuration.reference_passive_balanced_heat_recovery or {}).get('requirement'):
        raise ValueError('Prediktor požadavkové reference nemůže zůstat nepoužitý v režimu bez požadavkového výpočtu.')
    convention=configuration.reference_ventilation_convention
    if not requirement_applicable and convention is not None and any(
            facts.combined_hourly_air_treatment_basis is not None or facts.detailed_hourly_air_treatment_basis is not None
            for facts in convention.references.get('requirement', {}).values()):
        raise ValueError('Hodinový návrh požadavkové VZT patří nepoužité referenční roli.')
    result = {'classification': build_reference(compiled, configuration,
        purpose='classification', requirement_regime=requirement_regime,
        selection_policy=selection_policy, boundary_contexts=boundary_contexts)}
    result['requirement'] = (build_reference(compiled, configuration,
        purpose='requirement', requirement_regime=requirement_regime,
        selection_policy=selection_policy, boundary_contexts=boundary_contexts)
        if requirement_applicable else None)
    return result


def primary_for_reference(reference, zones, delivered_by_end_use_kwh):
    """Use the computed purpose's needs/ledger; never recycle other outputs."""
    purpose=reference['purpose'];regime=reference['requirement_regime']
    parameters=reference['audit']['parameters']
    if purpose!=parameters['purpose'] or regime!=parameters['requirement_regime']:
        raise ValueError('Účel referenčního výsledku odporuje auditovanému zadání.')
    case=penb_czech.ReferencePrimary(purpose=purpose,requirement_regime=regime,
        zones=zones,reference_delivered_by_end_use_kwh=delivered_by_end_use_kwh)
    return penb_czech.reference_primary(case)
