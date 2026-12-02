"""Read-only provenance of actual operational inputs, before any comparison job.

The source ledger and the native model are separate views: a declaration in
the PENB domain is not proof that Ideal Loads consumes it. No source writes,
automatic approval, solver execution or optimistic replacement of missing data.
"""
import json
import copy
import threading
from collections import Counter, OrderedDict

from . import source_data, construction_inputs, energy, ground, weather_selection
from .geometry import thermal_rooms
from .zone_conditions import air_volume

VERSION = 'calculation-review-1'
LABELS = dict(documented='Doloženo', estimated='Odhad / pracovní scénář',
              default='Náhradní nebo výchozí hodnota', derived='Odvozeno / zjednodušení',
              missing='Chybí', conflict='Rozpor',derived_pending='K automatickému dopočítání')
MATERIAL_FIELDS = dict(thickness=('Tloušťka výpočetního materiálu', 'm'),
    conductivity=('Ekvivalentní tepelná vodivost', 'W/mK'), density=('Hustota', 'kg/m³'),
    specific_heat=('Měrná tepelná kapacita', 'J/kgK'), roughness=('Drsnost povrchu', ''),
    thermal_absorptance=('Tepelná pohltivost', '1'), solar_absorptance=('Sluneční pohltivost', '1'),
    visible_absorptance=('Pohltivost viditelného záření', '1'),
    u_factor=('U výplně předané solveru', 'W/m²K'),
    solar_heat_gain_coefficient=('Solární faktor SHGC', '1'),thermal_resistance=('Tepelný odpor výplně', 'm²K/W'))
_cache = OrderedDict()
_cache_lock = threading.RLock()


def digest(value):
    return source_data.digest(value)


def report(doc):
    # Source coverage/hash reconciliation is ALWAYS fresh, even for a cached
    # compilation. Concurrent UI/API reads of identical inputs compile once.
    ledger = source_data.assess(doc)
    from .energy_export import code_signature
    raw = doc.model_dump(mode='json')
    raw.pop('approved_revision', None)
    try:
        weather_hash = ground.file_hash(weather_selection.resolve(doc)['path'])
    except (ValueError, OSError) as exc:
        weather_hash = str(exc)
    key = digest(dict(document=raw, code=code_signature(), weather=weather_hash,
                      source_issues=ledger['issues'], pages=ledger['pages']))
    with _cache_lock:
        if key not in _cache:
            _cache[key] = _report(doc, ledger)
            while len(_cache) > 3:
                _cache.popitem(last=False)
        return copy.deepcopy(_cache[key])


def _report(doc, ledger):
    blockers = [{**i, 'scenario_id': None} for i in ledger['issues']]
    facts = ledger['facts']
    targets = {}
    for f in facts:
        if f['transfer_status'] == 'documented_used':
            for t in f['actual_targets']:
                if t.get('matches'):
                    targets.setdefault(t['path'], []).append(f)
    inputs, scenarios = [], []
    types = (doc.construction_inputs or {}).get('types', {})

    def add(scenario, group, subject, parameter, value, unit='', *, basis='default',
            refs=None, note='', path=None, native_path=None):
        matched = targets.get(path, []) if path else []
        # A matching backend value is not enough: scenario overrides may differ.
        if matched and all(source_data.equal(f['value'], value) for f in matched):
            basis = 'documented'
            refs = [s for f in matched for s in f['source_refs']]
        inputs.append(dict(scenario_id=scenario, group=group, subject=subject,
                           parameter=parameter, value=value, unit=unit, basis=basis,
                           label=LABELS[basis], source_refs=refs or [], note=note,
                           backend_path=path, native_path=native_path))

    weather = None
    try:
        weather = weather_selection.resolve(doc)
    except (ValueError, OSError) as exc:
        blockers.append(dict(code='weather_missing', scenario_id=None, message=str(exc)))

    for variant in [None, *doc.variants]:
        key = variant.id if variant else 'baseline'
        name = variant.name if variant else 'Výchozí stav'
        entry = dict(id=key, name=name, ready=False, ground_ready=False, native_input_sha256=None)
        scenarios.append(entry)
        if not ledger['ready'] or weather is None:
            continue
        try:
            # Compile exactly the production model, retaining constant ground
            # only for inspection; seasonal readiness is checked separately.
            model, _ = energy.epjson(doc, variant, weather, apply_ground=False)
            entry['reference_input_sha256'] = digest(model)
        except (ValueError, KeyError, OSError) as exc:
            blockers.append(dict(code='native_input_invalid', scenario_id=key,
                                 message=name + ': ' + str(exc)))
            continue
        try:
            if doc.settings.ground_mode == 'seasonal-foundation':
                # This checks existence, convergence, actual materials, weather
                # and soil for EVERY requested variant, including baseline-only.
                ground.apply_boundary(doc, model, weather, variant)
            entry['ground_ready'] = True
            entry['native_input_sha256'] = digest(model)
        except (ValueError, KeyError, OSError) as exc:
            derivable=True
            reason=''
            try:
                geometry=ground.foundation_geometry(model)
                ground.native_program(geometry['foundation_kind'])
                if geometry['foundation_kind']=='slab':
                    from .ground_slab import make_input
                    make_input(doc,model,geometry,[21]*12)  # Method preflight only; never the actual indoor reference.
            except (ValueError,KeyError,OSError) as method_error:
                derivable=False;reason=str(method_error)
            blockers.append(dict(code='ground_profile_not_ready', scenario_id=key,
                                 category='derived_pending' if derivable else 'method_unavailable',
                                 required_from_user=False,can_prepare=derivable,
                                 message=name + ': ' + ('Aplikace dopočítá sezónní teploty styku se zeminou z počasí, základů a provozu.' if derivable else reason),
                                 next_action='Spustit automatické odvození pro všechny varianty. Teploty zeminy nejsou požadovaný podklad.' if derivable else 'Doplnit podporu výpočetní metody; teploty nepožadovat po uživateli.'))
        entry['ready'] = entry['ground_ready']

        surface_use = {}
        for group in ('BuildingSurface:Detailed', 'FenestrationSurface:Detailed', 'InternalMass'):
            for sid, surface in model.get(group, {}).items():
                surface_use.setdefault(surface['construction_name'], []).append(sid)
                if group == 'InternalMass':
                    add(key, 'constructions', sid, 'Akumulační plocha vnitřní příčky', surface['surface_area'], 'm²',
                        basis='derived', note='Zachovaná příčka uvnitř sloučené zóny; materiál a kapacita jsou samostatně označené náhrady.',
                        native_path='/InternalMass/' + sid + '/surface_area')
        for name_c, owners in sorted(surface_use.items()):
            if name_c in model.get('Construction:AirBoundary', {}):
                air = model['Construction:AirBoundary'][name_c]
                add(key, 'connections', name_c, 'Promísení mezi zónami', air, basis='estimated',
                    note='Pracovní proudění, nikoli měřený komínový efekt.',
                    native_path='/Construction:AirBoundary/' + name_c)
                continue
            c = types.get(name_c.removeprefix('source-')) if name_c.startswith('source-') else None
            refs = c['source_refs'] if c else []
            add(key, 'constructions', name_c, 'Použité analytické plochy', owners,
                basis='derived', note='Skuteční příjemci této konstrukce v nativním vstupu.')
            if c:
                assignments = {k: a for field in ('assignments', 'surface_assignments')
                               for k, a in (doc.construction_inputs or {}).get(field, {}).items()
                               if a['construction_id'] == name_c[7:]}
                add(key, 'constructions', name_c, 'Přiřazení skladby k modelu', assignments,
                    basis='estimated' if any(a['basis'] == 'inferred' for a in assignments.values()) else 'derived',
                    refs=refs, note='Původ samotné skladby a jistota jejího prostorového přiřazení jsou dvě různé vlastnosti.')
                overridden = bool(variant and c['kind'] in ('window', 'door') and
                                  getattr(variant, c['kind'] + '_u') is not None)
                u = getattr(variant, c['kind'] + '_u') if overridden else c['u_w_m2k']
                add(key, 'constructions', name_c, 'U před případnou přidanou izolací', u, 'W/m²K',
                    basis='estimated' if overridden or c.get('u_basis') == 'estimated' else 'documented',
                    refs=[] if overridden else refs,
                    note='Hodnota opatření.' if overridden else 'U celé zdrojové skladby. Prostorové přiřazení může být odhadnuté.',
                    path=None if overridden else '/construction_inputs/types/' + name_c[7:] + '/u_w_m2k')
                add(key, 'constructions', name_c, 'Zdrojové vrstvy', c.get('layers'), basis='documented' if c.get('layers') else 'missing', refs=refs,
                    note='Vrstvy uchovány; provozní solver používá ekvivalent U a celkové kapacity, nikoli každou vrstvu samostatně.')
            construction = model['Construction'].get(name_c, {})
            for field, material_name in construction.items():
                for group in ('Material', 'Material:NoMass', 'WindowMaterial:SimpleGlazingSystem'):
                    material = model.get(group, {}).get(material_name)
                    if material is None:
                        continue
                    for prop, value in material.items():
                        basis, note, prop_refs, path = 'default', 'Náhradní / výchozí parametr provozního solveru; není doložené měření.', [], None
                        measure = material_name.endswith('-measure') or material_name.endswith('_insulation')
                        if prop == 'u_factor' and c:
                            basis = 'estimated' if overridden or c.get('u_basis') == 'estimated' else 'documented'
                            prop_refs = [] if overridden else refs
                            note = 'U výplně skutečně předané nativnímu modelu.'
                        elif prop in ('thickness', 'conductivity', 'density', 'specific_heat') and measure:
                            basis = 'estimated' if prop in ('thickness', 'conductivity') else 'default'
                            note = 'Parametr zadaného opatření; hustota a kapacita izolace jsou náhradní hodnoty.'
                        elif c and prop in ('thickness', 'conductivity', 'density', 'specific_heat'):
                            eq = construction_inputs.equivalent(c)
                            known = bool(c.get('layers')) if prop == 'thickness' else eq['capacity_j_m2k'] is not None
                            if prop == 'conductivity':
                                basis, note, prop_refs = 'derived', 'Ekvivalentní vodivost z U, zvolené konvence odporů a tloušťky. Není zdrojová λ jednotlivé vrstvy.', refs
                            elif known:
                                basis, note, prop_refs = 'derived', 'Odvozeno z doložených vrstev pro jednovrstvý provozní ekvivalent.', refs
                            else:
                                note = 'Ve zdrojové skladbě chybí hustota / kapacita nebo tloušťka; zde je skutečně použitá náhradní hodnota.'
                        elif prop == 'solar_heat_gain_coefficient':
                            path = '/settings/shgc' if not variant or variant.shgc is None else None
                            if variant and variant.shgc is not None:
                                basis, note = 'estimated', 'SHGC zadaného opatření.'
                        elif not c:
                            fallback_paths = dict(thickness='/settings/' + name_c + '_thickness_m',
                                                  density='/settings/wall_density', specific_heat='/settings/wall_specific_heat')
                            path = fallback_paths.get(prop)
                            if prop == 'u_factor':
                                path = '/settings/window_u' if not variant or variant.window_u is None else None
                        label, unit = MATERIAL_FIELDS.get(prop, (prop, ''))
                        add(key, 'materials', material_name, label, value, unit, basis=basis, refs=prop_refs, note=note,
                            path=path, native_path='/' + group + '/' + material_name + '/' + prop)
            if not c:
                kind = name_c if name_c in ('wall', 'roof', 'floor', 'window', 'door') else None
                if kind:
                    u = getattr(variant, kind + '_u', None) if variant else None
                    add(key, 'constructions', name_c, 'U základní konstrukce', u if u is not None else getattr(doc.settings, kind + '_u'), 'W/m²K',
                        basis='estimated' if u is not None else 'default', path=None if u is not None else '/settings/' + kind + '_u')

        conditions = (doc.zoning or {}).get('thermal_conditions', {})
        for room in thermal_rooms(doc):
            c = conditions.get(room.id, {})
            path = '/zoning/thermal_conditions/' + room.id
            add(key, 'zones', room.name, 'Vzduchový objem', air_volume(doc, room), 'm³',
                basis='derived', refs=[s for v in c.get('air_volume_components', []) for s in v['source_refs']],
                note='Součet zdrojových částí s odhadnutým přiřazením.' if c.get('air_volume_components') else 'Geometrický pracovní objem; chybí samostatné doložení čistého vzduchového objemu.',
                native_path='/Zone/' + room.id + '/volume')
            if room.thermal_role != 'conditioned':
                continue
            thermostat = model['ThermostatSetpoint:DualSetpoint'][model['ZoneControl:Thermostat'][room.id]['control_1_name']]
            for field, label in [('heating', 'Teplota vytápění'), ('cooling', 'Teplota chlazení')]:
                schedule = thermostat[field + '_setpoint_temperature_schedule_name']
                value = model['Schedule:Constant'][schedule]['hourly_value']
                changed = field == 'heating' and bool(variant and variant.temperature_reduction)
                add(key, 'zones', room.name, label, value, '°C',
                    basis='estimated' if changed else c.get('basis', 'default') if field == 'heating' else 'default',
                    refs=c.get('source_refs', []) if field == 'heating' and not changed else [],
                    path=None if changed or field == 'cooling' else path + '/heating_setpoint_c' if c else '/settings/setpoint',
                    native_path='/Schedule:Constant/' + schedule + '/hourly_value',
                    note='Konstantní celoroční teplota; bez skutečného hodinového provozního rozvrhu.')
            inf = model['ZoneInfiltration:DesignFlowRate'][room.id]
            add(key, 'zones', room.name, 'Výměna vzduchu předaná solveru', inf, basis='estimated' if c.get('annual_ventilation') else 'default',
                refs=[s for v in c.get('annual_ventilation', []) for s in v['source_refs']],
                note='Roční průměr citelného mechanického větrání po ZZT plus infiltrace; bez hodinového modelu VZT.' if c.get('annual_ventilation') else 'Pracovní výměna vzduchu; neprokazuje naměřenou netěsnost.',
                native_path='/ZoneInfiltration:DesignFlowRate/' + room.id)
            add(key, 'zones', room.name, 'Vnitřní zisky', doc.settings.gains_w_m2, 'W/m²', path='/settings/gains_w_m2',
                note='Konstantní zisky po celý rok; bez samostatného doloženého rozvrhu osob, osvětlení a zařízení.',
                native_path='/OtherEquipment/' + room.id)
        add(key, 'environment', 'Zemina', 'Režim', doc.settings.ground_mode, basis='derived' if entry['ground_ready'] and doc.settings.ground_mode == 'seasonal-foundation' else 'derived_pending' if not entry['ground_ready'] else 'default',
            note='Kontrola profilů pro tuto konkrétní variantu; výchozí profil se na jiné varianty nekopíruje.')
        if doc.settings.ground_mode == 'constant':
            add(key, 'environment', 'Zemina', 'Stálá teplota', doc.settings.ground_temperature, '°C', path='/settings/ground_temperature', note='Referenční nebo ruční předpoklad, není sezonní výpočet.')
        else:
            for prop, unit in [('soil_conductivity', 'W/mK'), ('soil_density', 'kg/m³'), ('soil_specific_heat', 'J/kgK')]:
                add(key, 'environment', 'Zemina', prop, getattr(doc.settings, prop), unit, path='/settings/' + prop, note='Parametr přípravy půdního profilu; bez místního průzkumu je to náhradní hodnota.')
            profile = (doc.ground_model or {}).get('profiles', {}).get(key)
            add(key, 'environment', 'Zemina', 'Měsíční teploty desky', profile.get('floor_monthly_c') if profile and entry['ground_ready'] else None, '°C',
                basis='derived' if entry['ground_ready'] else 'derived_pending', note='Odvozeno z počasí, skutečných základů a provozu nativním Slab/Basement. Není měření; uživatel profil nedodává. Vlastnosti půdy zůstávají samostatně označené předpoklady.')
        add(key, 'environment', 'Okolí', 'Stínicí plochy', sum(len(model.get(g, {})) for g in ('Shading:Building:Detailed', 'Shading:Site:Detailed')), basis='derived',
            note='Geometrie okolí a sezónní vegetace obsahují vlastní nejistoty; mikroklima a místní vítr se z mapy neurčují.')
        if doc.site_context:
            add(key, 'environment', 'Vegetace', 'Propustnost korun', doc.settings.context_canopy_mode, basis='estimated',
                note='Zvolený pracovní model sezónní nebo celoročně neprůhledné koruny; nejde o naměřenou místní propustnost.')
        add(key, 'system', 'Výpočetní metoda', 'Vytápění a chlazení', 'Ideal Loads · neomezený výkon', basis='derived',
            note='Ideální dodávka tepla/chladu do zón. Nejde o model účinnosti kotle, TČ, rozvodů, spotřeby paliva, TUV ani ventilátorů.')

    source_rows = [{k: f.get(k) for k in ('id', 'subject', 'property', 'value', 'unit', 'status', 'state',
                                        'transfer_status', 'transfer_label', 'source_refs', 'actual_targets', 'note')}
                   for f in facts]
    saved_review = (doc.reconstruction or {}).get('evidence_review') or {}
    from .reconstruction_review import signature, source_hashes
    review_current = bool(saved_review and saved_review.get('geometry_signature') == signature(doc)
                          and saved_review.get('source_hashes') == source_hashes(doc))
    preparation=[b for b in blockers if b.get('can_prepare')]
    result = dict(version=VERSION, project_id=doc.id, revision=doc.revision,
                  model_state=ledger['model_state'], ready=not blockers, blockers=blockers,
                  ready_for_preparation=bool(preparation) and len(preparation)==len(blockers),
                  preparation_tasks=[dict(id='derive_ground_temperatures',tool='prepare_ground_model',
                      arguments=dict(project_id=doc.id,expected_revision=doc.revision,baseline_only=False),
                      scenario_ids=[b['scenario_id'] for b in preparation],requires_user_temperature_data=False,
                      temperature_basis='derived',soil_properties_basis='explicit_assumptions_unless_documented')] if preparation else [],
                  scenarios=scenarios, inputs=inputs, input_counts=dict(Counter(v['basis'] for v in inputs)),
                  source_facts=source_rows, source_counts=ledger['counts'], page_counts=ledger['page_counts'],
                  reconstruction_review=dict(current=review_current, items=saved_review.get('items', [])),
                  unused_catalog_types=sorted(set(types) - set(construction_inputs.consumption(doc)['used_types'])),
                  weather={k: v for k, v in (weather or {}).items() if k != 'path'},
                  weather_sha256=ground.file_hash(weather['path']) if weather else None,
                  source_files=[dict(asset_id=e['id'], filename=e.get('filename'), sha256=e.get('sha256')) for e in doc.evidence],
                  limits=['Doložený návrh není automaticky skutečný stav stavby.',
                          'Převzato do zadání PENB neznamená použito provozním solverem.',
                          'Výchozí hodnoty nejsou ideální ani ověřené hodnoty budovy.',
                          'Odvozená hodnota může obsahovat odhadnuté vstupy; bezchybnost extrakce není certifikována.'])
    from .energy_export import code_signature
    raw = doc.model_dump(mode='json')
    raw.pop('approved_revision', None)
    result['input_signature'] = digest(raw)
    result['code_sha256'] = code_signature()
    result['review_sha256'] = digest(result)
    return result


def require_ready(doc, review_sha256=None):
    reviewed = report(doc)
    if not reviewed['ready']:
        raise ValueError('Výpočet nelze spustit: ' + '; '.join(b['message'] for b in reviewed['blockers'][:8]))
    if not review_sha256 or review_sha256 != reviewed['review_sha256']:
        raise ValueError('Před spuštěním načtěte a prohlédněte aktuální přehled vstupů výpočtu (get_calculation_review); změněná data vyžadují nový přehled.')
    return reviewed


def save_snapshot(job, reviewed):
    from . import store
    folder = store.DATA / 'runs' / job['id']
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'calculation-review.json'
    path.write_text(json.dumps(reviewed, ensure_ascii=False, indent=2))
    job['calculation_review'] = dict(version=VERSION, review_sha256=reviewed['review_sha256'],
                                   revision=reviewed['revision'], input_counts=reviewed['input_counts'],
                                   source_counts=reviewed['source_counts'])
    store.put_job(job)
