"""Source-bound ČSN 14 8102 values and the separate statutory U limits."""
from decimal import Decimal
from typing import Literal

from pydantic import Field

from .models import Model
from .penb_normative import Basis
from .penb_cold_store_floor import HourlyFloor

INTERNAL_WALL_R_HUNDREDTHS = (190, 455, 700, 795, 890, 1135)
DEKSOFT_UEM_TEMPERATURE_C = 20.
DEKSOFT_UEM_SOURCE = 'https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/story-45'


class NormativeValue(Model):
    required_u_w_m2k: float = Field(gt=0, le=10,
        description='Doložené normové U podle ČSN 14 8102:1993 se Z1 pro tuto konstrukci a návrhovou teplotu. U výplně uveďte normové U obvodové stěny před navýšením.')
    source_basis: Basis


class PanelTable4(Model):
    source_basis: Basis
    adjacent_relative_humidity_percent: float | None = Field(default=None, ge=0, le=100,
        exclude_if=lambda value: value is None,
        description='Návrhová relativní vlhkost sousedního prostoru pro vnitřní panel. U venkovního panelu se nezadává.')


class CladdingTable1(Model):
    source_basis: Basis
    exterior_exposure: Literal['still_air', 'dense_development', 'sparse_development'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    cellar_design_c: float | None = Field(default=None, ge=-40, le=60, exclude_if=lambda value: value is None,
        description='Doložená návrhová teplota sklepa pod podlahou chladírny. Nad +10 °C se přebírá odpor z vnitřní stěny podle poznámky k tabulce 1.')


class RefrigeratedZone(Model):
    design_indoor_c: float = Field(ge=-50, le=60)
    source_basis: Basis
    uem_temperature_convention: Literal['deksoft_20_c', 'deksoft_design_c'] | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Srovnání Uem s DEKSOFTem: doporučených +20 °C nebo vlastní návrhová teplota (při shodě s venkem b = 0). Hodinové chlazení a výběr normového U používají vlastní doložené teploty.')
    normative_u_by_element: dict[str, NormativeValue] = Field(max_length=10000,
        description='Doložené hodnoty podle ID prvků z náhledu modelu pro vnější obálku a neprůsvitné konstrukce k modelovaným nevytápěným zónám mimo výběr tabulky 1.')
    unheated_wall_table_1: dict[str, Basis] | None = Field(default=None, min_length=1, max_length=10000,
        exclude_if=lambda value: value is None,
        description='ID vnitřních obkladových stěn k modelovaným nevytápěným zónám. Podklad musí doložit použitelnost čl. 3.2 a tabulky 1 ČSN 14 8102, včetně návrhové vlhkosti.')
    cladding_table_1: dict[str, CladdingTable1] | None = Field(default=None, min_length=1, max_length=10000,
        exclude_if=lambda value: value is None,
        description='ID konstrukcí podle tabulky 1. Vnější stěna nebo střecha vyžaduje doloženou expozici, vnitřní strop nebo podlaha charakter sousedního prostoru. Podlaha na terénu vyžaduje doloženou konstrukci s ochrannou rovinou.')
    panel_table_4: dict[str, PanelTable4] | None = Field(default=None, min_length=1, max_length=10000,
        exclude_if=lambda value: value is None,
        description='ID doložených panelových plášťů podle čl. 4.2 ČSN 14 8102. Podporuje svislé stěny a vodorovné stropy k venku nebo modelované nevytápěné zóně.')
    protected_floor: HourlyFloor | None = Field(default=None,exclude_if=lambda value: value is None)


def zones(configuration):
    design = getattr(configuration, 'envelope_design', None)
    return getattr(design, 'refrigerated_zones', None) or {}


def uem_comparison(configuration):
    result = {}
    for zone_id, spec in zones(configuration).items():
        method = spec.uem_temperature_convention
        if method is None:
            continue
        row = dict(method=method, design_indoor_c=spec.design_indoor_c, comparison_only=True)
        if method == 'deksoft_20_c':
            row.update(uem_indoor_c=DEKSOFT_UEM_TEMPERATURE_C, source_url=DEKSOFT_UEM_SOURCE)
        else:
            row.update(uem_indoor_c=spec.design_indoor_c,
                source_locator='DEKSOFT ENERGETIKA HOD 8.1.4, REBUILD_COLD_UEM_20261109, protokoly Uem −20 a −18 °C')
        result[zone_id] = row
    return result


def element_ids(configuration):
    return {element_id for spec in zones(configuration).values()
            for element_id in (*spec.normative_u_by_element, *(spec.unheated_wall_table_1 or {}),
                               *(spec.cladding_table_1 or {}), *(spec.panel_table_4 or {}))}


def temperature_band(design_indoor_c):
    """CSN 14 8102:1993, 3.2.2."""
    # The published ranges have integer endpoints. Intermediate values and
    # individually designed cold stores below -40 °C need a separate basis.
    rows = (('A', 11, 60), ('B', -4, 10), ('C', -17, -5),
            ('D', -22, -18), ('E', -27, -23), ('F', -40, -28))
    for band, low, high in rows:
        if low <= design_indoor_c <= high:
            return band
    raise ValueError('Návrhová teplota nemá jednoznačné pásmo podle ČSN 14 8102.')


def internal_wall_reference(design_indoor_c):
    """Tables 1 and 2 of CSN 14 8102, vertical internal wall."""
    band = temperature_band(design_indoor_c)
    resistance = Decimal(INTERNAL_WALL_R_HUNDREDTHS['ABCDEF'.index(band)]) / 100
    return band, float(resistance), Decimal(1) / (resistance + Decimal('.25'))


def _surface_orientation(tilts):
    if tilts and all(abs(tilt - 90) <= 1e-6 for tilt in tilts):
        return 'vertical'
    if tilts and all(min(abs(tilt), abs(tilt - 180)) <= 1e-6 for tilt in tilts):
        return 'horizontal'
    return None


def cladding_reference(element_id, metadata, cladding, design_indoor_c, *, adjacent_position=None):
    """Tables 1 and 2 of CSN 14 8102 for non-ground opaque cladding."""
    tilts = metadata.get('exact_source_tilts_deg', ())
    orientation = _surface_orientation(tilts)
    cold_alpha = 8
    exposure = cladding.exterior_exposure
    cellar_temperature = cladding.cellar_design_c
    if adjacent_position is None:
        if exposure is None or cellar_temperature is not None or metadata.get('boundary') != 'Outdoors':
            raise ValueError(f'{element_id}: venkovní obklad vyžaduje doloženou expozici k venkovnímu vzduchu.')
        kind = metadata.get('element_kind')
        if orientation == 'vertical' and kind == 'wall':
            column, values = 'external_wall', (285, 550, 795, 890, 980, 1230)
        elif kind in {'roof', 'ceiling'} and tilts and all(abs(tilt) <= 1e-6 for tilt in tilts):
            column, values = 'external_ceiling', (435, 700, 945, 1040, 1135, 1380)
        else:
            raise ValueError(f'{element_id}: venkovní obklad zde vyžaduje svislou stěnu nebo vodorovnou střechu.')
        other_alpha = dict(still_air=15, dense_development=23, sparse_development=30)[exposure]
    else:
        if exposure is not None or orientation != 'horizontal':
            raise ValueError(f'{element_id}: vnitřní vodorovný obklad vyžaduje doložený strop nebo podlahu nad sklepem.')
        other_alpha = 6
        if adjacent_position == 'above' and cellar_temperature is None:
            column, values = 'internal_ceiling', (150, 415, 660, 755, 850, 1095)
        elif adjacent_position == 'below' and cellar_temperature is not None and cellar_temperature > design_indoor_c:
            if cellar_temperature <= 10:
                column, values = 'floor_above_cellar', (None, 265, 510, 605, 700, 945)
            else:
                # Table 1 footnote selects the wall's construction resistance.
                # Table 2 uses the actual horizontal surface heat transfer.
                column, values = 'internal_wall', INTERNAL_WALL_R_HUNDREDTHS
        else:
            raise ValueError(f'{element_id}: doložte sklep teplejší než chladírna nebo použijte doložené normové U.')

    band = temperature_band(design_indoor_c)
    entry = values['ABCDEF'.index(band)]
    if entry is None:
        raise ValueError(f'{element_id}: tabulka 1 pro tuto konstrukci a teplotní pásmo mez neuvádí.')
    resistance = Decimal(entry) / 100
    films = Decimal(1) / cold_alpha + Decimal(1) / other_alpha
    return Decimal(1) / (resistance + films), dict(
        temperature_band=band, table_1_column=column, construction_resistance_m2k_w=float(resistance),
        cold_side_alpha_w_m2k=cold_alpha, adjacent_side_alpha_w_m2k=other_alpha,
        exterior_exposure=exposure, cellar_design_c=cellar_temperature,
        normative_lookup='table_1_cladding',
        source_locator='ČSN 14 8102 čl. 3.2.5–3.2.7 a tabulky 1 a 2')


def ground_floor_reference(element_id, cladding, design_indoor_c, protected_floor):
    """Use the floor assembly R from Table 1 and separately documented U films."""
    if cladding.exterior_exposure is not None or cladding.cellar_design_c is not None:
        raise ValueError(f'{element_id}: podlaha na terénu nemá expozici venkovnímu vzduchu ani sklep.')
    band = temperature_band(design_indoor_c)
    entry = (None, 75, 320, 415, 510, 755)['ABCDEF'.index(band)]
    if entry is None:
        raise ValueError(f'{element_id}: tabulka 1 pro podlahu na terénu v tomto pásmu mez neuvádí.')
    plane = protected_floor.by_role['classification']
    rsi = plane.floor_u_interior_resistance_m2k_w
    if rsi is None:
        rsi = plane.balance.room_surface_resistance_m2k_w
    rse = plane.floor_u_exterior_resistance_m2k_w
    resistance = Decimal(entry) / 100
    u = Decimal(1) / (resistance + Decimal(str(rsi)) + Decimal(str(rse)))
    return u, dict(temperature_band=band, table_1_column='floor_on_ground',
        construction_resistance_m2k_w=float(resistance), floor_u_interior_resistance_m2k_w=rsi,
        floor_u_exterior_resistance_m2k_w=rse, normative_lookup='table_1_ground_floor',
        source_locator='ČSN 14 8102 čl. 3.2.5–3.2.6 a tabulka 1')


def panel_reference(element_id, metadata, panel, design_indoor_c, *, internal, adjacent_position=None):
    """CSN 14 8102, 3.2.7, 4.2.3 and 4.2.4."""
    tilts = metadata.get('exact_source_tilts_deg', ())
    vertical = _surface_orientation(tilts) == 'vertical'
    humidity = panel.adjacent_relative_humidity_percent
    if internal:
        if not vertical and not (adjacent_position == 'above' and _surface_orientation(tilts) == 'horizontal'):
            raise ValueError(f'{element_id}: tabulka 4 zde vyžaduje vnitřní stěnový nebo stropní panel.')
        if humidity is None or humidity > 60:
            raise ValueError(f'{element_id}: pro vnitřní panel doložte návrhovou vlhkost nejvýše 60 %, nebo zadejte individuálně doložené U.')
        warm_side_c = 20
    else:
        if humidity is not None:
            raise ValueError(f'{element_id}: venkovní panel používá návrhové podmínky podle čl. 3.2.7.')
        kind = metadata.get('element_kind')
        if vertical and kind == 'wall':
            warm_side_c = 25
        elif kind in {'roof', 'ceiling'} and tilts and all(abs(tilt) <= 1e-6 for tilt in tilts):
            warm_side_c = 35
        else:
            raise ValueError(f'{element_id}: tabulka 4 zde vyžaduje venkovní svislou stěnu nebo vodorovnou střechu.')

    band = temperature_band(design_indoor_c)
    difference = Decimal(warm_side_c) - Decimal(str(design_indoor_c))
    # Entries are in mW/(m² K), indexed by the upper inclusive temperature
    # difference and by operating band A–F. Blank cells are outside scope.
    limits = (
        (925, 625, 360, 330, 300, 240),
        (625, 480, 300, 270, 240, 220),
        (480, 360, 240, 230, 220, 180),
        (None, 300, 220, 200, 180, 160),
        (None, None, 180, 170, 165, 150),
        (None, None, None, 160, 150, 145),
        (None, None, None, None, 140, 120),
    )
    for upper_k, row in zip(range(10, 71, 10), limits, strict=True):
        if 0 <= difference <= upper_k:
            milliwatts = row['ABCDEF'.index(band)]
            if milliwatts is None:
                break
            return Decimal(milliwatts) / 1000, dict(
                temperature_band=band, summer_warm_side_design_c=warm_side_c,
                design_temperature_difference_k=float(difference), tabulated_upper_difference_k=upper_k,
                adjacent_relative_humidity_percent=humidity, normative_lookup='table_4_panel',
                source_locator='ČSN 14 8102 čl. 3.2.7, 4.2.3 a 4.2.4 a tabulka 4')
    raise ValueError(f'{element_id}: teplotní pásmo a rozdíl nemají hodnotu v tabulce 4 ČSN 14 8102.')


def bind(configuration, compiled, document):
    """Bind an exact model inventory and check all original project source bytes."""
    declared = zones(configuration)
    if not declared:
        return {}

    from .penb_measures_proposals import _original_sources

    actual_zones = {zone.id: zone for zone in compiled['actual'].zones}
    conditioned = {z.id for z in actual_zones.values() if not z.unconditioned and
                   (z.heating_capacity_w > 0 or z.cooling_capacity_w > 0)}
    temperatures = configuration.envelope_design.zone_temperatures_c
    reference_elements = {row['id']: row for row in compiled.get('reference_elements', ())}
    sources = set()
    audit = {}
    for zone_id, spec in declared.items():
        zone = actual_zones.get(zone_id)
        if zone_id not in conditioned or zone.cooling_capacity_w <= 0:
            raise ValueError(f'{zone_id}: chladírna nebo mrazírna musí odpovídat doložené zóně s aktivním chlazením.')
        if spec.design_indoor_c != temperatures.get(zone_id):
            raise ValueError(f'{zone_id}: návrhová teplota podkladu ČSN 14 8102 nesouhlasí s návrhovou teplotou zóny.')
        exterior = {row['id']: row for row in compiled['envelope'] if
                    row['zone_id'] == zone_id and row['boundary'] != 'Adiabatic'}
        ground_ids = {element_id for element_id,row in exterior.items() if row['boundary']=='Ground'}
        if spec.protected_floor is not None:
            floor_id = spec.protected_floor.element_id
            geometry = next((row for row in compiled['reference_elements'] if row['id']==floor_id),{})
            tilts = geometry.get('exact_source_tilts_deg',[])
            if (ground_ids != {floor_id} or exterior[floor_id]['construction_kind']!='floor'
                    or not tilts or any(abs(tilt-180)>1e-8 for tilt in tilts)):
                raise ValueError(f'{zone_id}: ochranná rovina vyžaduje jedinou vodorovnou podlahu na zemině.')
            if 'classification' not in spec.protected_floor.by_role:
                raise ValueError(f'{zone_id}: ochranná rovina vyžaduje samostatné zadání klasifikační role.')
        if any(row['boundary'] != 'Outdoors' and not (spec.protected_floor and element_id in ground_ids)
               for element_id,row in exterior.items()):
            raise ValueError(f'{zone_id}: chladírna nebo mrazírna má hranici vyžadující samostatné ověření zeminy nebo nevytápěného prostoru.')
        unheated_partitions = {p.id: p for p in compiled['actual'].partitions
            if zone_id in (p.zone_a, p.zone_b) and not {p.zone_a, p.zone_b} <= conditioned}
        walls = spec.unheated_wall_table_1 or {}
        documented = spec.normative_u_by_element
        claddings = spec.cladding_table_1 or {}
        panels = spec.panel_table_4 or {}
        assigned = walls.keys() | documented.keys() | claddings.keys() | panels.keys()
        if len(assigned) != len(walls) + len(documented) + len(claddings) + len(panels):
            raise ValueError(f'{zone_id}: pro tutéž konstrukci zvolte právě jeden postup ČSN 14 8102.')
        if walls.keys() - unheated_partitions.keys() or unheated_partitions.keys() - assigned:
            raise ValueError(f'{zone_id}: doložte volbu ČSN 14 8102 pro každou hranici k modelovanému nevytápěnému prostoru.')
        if assigned != (exterior.keys() | unheated_partitions.keys()):
            raise ValueError(f'{zone_id}: podklady podle ČSN 14 8102 musí přesně pokrývat prvky teplosměnné obálky této zóny.')
        if unheated_partitions and configuration.reference_selection_policy != 'source_checked_geometry':
            raise ValueError(f'{zone_id}: vnitřní konstrukce chladírny vyžaduje zdrojově ověřenou geometrii reference.')
        adjacent_positions = {}
        if (claddings.keys() | panels.keys()) & unheated_partitions.keys():
            from .geometry import thermal_rooms
            levels = {room.id: room.elevation for room in thermal_rooms(document)}
            for ident, partition in unheated_partitions.items():
                neighbour = partition.zone_b if partition.zone_a == zone_id else partition.zone_a
                height_difference = levels[neighbour] - levels[zone_id]
                adjacent_positions[ident] = 'level'
                if height_difference > 1e-6:
                    adjacent_positions[ident] = 'above'
                elif height_difference < -1e-6:
                    adjacent_positions[ident] = 'below'
        for element_id, partition in unheated_partitions.items():
            adjacent = partition.zone_b if partition.zone_a == zone_id else partition.zone_a
            if partition.kind != 'opaque':
                raise ValueError(f'{element_id}: tento postup ČSN 14 8102 vyžaduje neprůsvitnou vnitřní konstrukci.')
            metadata = reference_elements.get(element_id, {})
            if element_id in panels:
                panel = panels[element_id]
                basis = panel.source_basis
                value, calculation = panel_reference(element_id, metadata, panel, spec.design_indoor_c,
                    internal=True, adjacent_position=adjacent_positions[element_id])
            elif element_id in claddings:
                cladding = claddings[element_id]
                basis = cladding.source_basis
                value, calculation = cladding_reference(element_id, metadata, cladding, spec.design_indoor_c,
                    adjacent_position=adjacent_positions[element_id])
            elif element_id in walls:
                basis = walls[element_id]
                tilts = metadata.get('exact_source_tilts_deg', [])
                if not tilts or any(abs(tilt - 90) > 1e-6 for tilt in tilts):
                    raise ValueError(f'{element_id}: sloupec tabulky 1 vyžaduje vnitřní stěnu.')
                band, r, value = internal_wall_reference(spec.design_indoor_c)
                calculation = dict(temperature_band=band, construction_resistance_m2k_w=r,
                    surface_resistance_m2k_w=.125, normative_lookup='table_1_internal_wall',
                    source_locator='ČSN 14 8102 čl. 3.2.2 a tabulky 1 a 2; příloha 1 odst. 6 písm. a) a tabulka 2 vyhlášky')
            else:
                norm = documented[element_id]
                basis = norm.source_basis
                value = Decimal(str(norm.required_u_w_m2k))
                calculation = dict(normative_lookup='documented_input',
                    source_locator='ČSN 14 8102; příloha 1 odst. 6 písm. a) a tabulka 2 vyhlášky')
            sources.add(basis.sha256)
            audit[element_id] = dict(zone_id=zone_id, adjacent_zone_id=adjacent,
                design_indoor_c=spec.design_indoor_c,
                required_normative_u_w_m2k=float(value), reference_u_w_m2k=float(value),
                changed_limit_u_w_m2k=float(value * Decimal('.70')), source_basis=basis.model_dump(mode='json'),
                zone_source_basis=spec.source_basis.model_dump(mode='json'),
                standard='ČSN 14 8102:1993 + Z1', **calculation)
        sources.add(spec.source_basis.sha256)
        sources.add(configuration.zones[zone_id].declared_profile.source_basis.sha256)
        for element_id, row in exterior.items():
            opening = row['construction_kind'] in ('window', 'door')
            if element_id in panels:
                panel = panels[element_id]
                basis = panel.source_basis
                base, calculation = panel_reference(element_id, reference_elements.get(element_id, {}),
                    panel, spec.design_indoor_c, internal=False)
            elif element_id in claddings:
                cladding = claddings[element_id]
                basis = cladding.source_basis
                if element_id in ground_ids:
                    base, calculation = ground_floor_reference(element_id, cladding, spec.design_indoor_c,
                        spec.protected_floor)
                else:
                    base, calculation = cladding_reference(element_id, reference_elements.get(element_id, {}),
                        cladding, spec.design_indoor_c)
            else:
                norm = documented[element_id]
                basis = norm.source_basis
                base = Decimal(str(norm.required_u_w_m2k))
                calculation = dict(normative_lookup='documented_input',
                    source_locator='příloha 1 odst. 6 písm. a) a tabulka 2 vyhlášky č. 264/2020 Sb.')
            sources.add(basis.sha256)
            reference_u = base * Decimal('1.30') if opening else base
            # For openings, the decree supplies the missing normative U
            # before Table 2 applies its separate renovation factor.
            if opening:
                calculation['changed_limit_source_locator'] = (
                    'Vyhláška č. 264/2020 Sb., příloha 1 odst. 6 písm. a) a tabulka 2, '
                    'vyložené společně podle vypořádání připomínek k příloze 1, bod 126.')
            audit[element_id] = dict(zone_id=zone_id, design_indoor_c=spec.design_indoor_c,
                required_normative_u_w_m2k=float(base),
                reference_u_w_m2k=float(reference_u),
                changed_limit_u_w_m2k=float(reference_u * Decimal('.70')),
                source_basis=basis.model_dump(mode='json'),
                zone_source_basis=spec.source_basis.model_dump(mode='json'),
                standard='ČSN 14 8102:1993 + Z1', **calculation)
    for sha in sorted(sources):
        try:
            _original_sources(document, sha)
        except ValueError as error:
            raise ValueError(f'Chladírna nebo mrazírna: chybí ověřitelný původní podklad s otiskem {sha}.') from error
    responses = configuration.envelope_design.cold_uem_fixed_responses_by_role or {}
    response_sources = {item.source_basis.sha256 for rows in responses.values() for item in rows.values()}
    for sha in sorted(response_sources - sources):
        try:
            _original_sources(document, sha)
        except ValueError as error:
            raise ValueError(f'Odezva nevytápěného souseda mrazírny nemá ověřitelný původní podklad s otiskem {sha}.') from error
    balances = configuration.envelope_design.unconditioned_balance_by_role or {}
    ground_sources = {room.ground.source_basis.sha256 for balance in balances.values()
        for room in balance.rooms.values() if room.ground is not None}
    for balance in balances.values():
        for domain in (balance.coupled_ground_domains or {}).values():
            ground_sources.update(domain.source_hashes())
    for sha in sorted(ground_sources - sources - response_sources):
        try:
            _original_sources(document, sha)
        except ValueError as error:
            raise ValueError(f'Zemní návrhový okraj mrazírny nemá ověřitelný původní podklad s otiskem {sha}.') from error
    return audit
