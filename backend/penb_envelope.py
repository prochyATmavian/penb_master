"""Explicit design temperatures for the assessed envelope, never hourly fitting.

Actual boundaries and reference ground minimum use decree264 Annex1(4–6).
The source of adjacent design temperatures is explicit: an unheated-zone
temperature must come from a justified method, not a hard-coded b=0.5.
"""
import math
from typing import Literal
import numpy as np
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_refrigerated_envelope import RefrigeratedZone
from .penb_ground_floor_requirement import FloorCheck
from .penb_ground_numerical_domain import CoupledBufferDomain, coupled_buffers


class BufferGroundDesign(Model):
    source_basis: Basis
    conductance_w_k: float = Field(gt=0,le=1e7,allow_inf_nan=False,
        description='Doložená návrhová vazba téže zemní domény v W/K.')
    equivalent_boundary_temperature_c: float = Field(ge=-60,le=60,allow_inf_nan=False,
        description='Doložená ekvivalentní teplota na zemní straně ve stejném návrhovém stavu.')


class UnconditionedDesignRoom(Model):
    outdoor_ventilation_w_k: float = Field(ge=0,le=1e7,allow_inf_nan=False,
        description='Doložený návrhový měrný tepelný tok Hve,ue včetně infiltrace, v W/K.')
    outdoor_bridges_w_k: float = Field(ge=-1e7,le=1e7,allow_inf_nan=False)
    direct_gains_w: float = Field(ge=0,le=1e7,allow_inf_nan=False)
    characterization_outdoor_ventilation_w_k: float | None = Field(default=None,ge=0,le=1e7,
        allow_inf_nan=False,exclude_if=lambda value: value is None,
        description='Smluvní venkovní větrání pro Uem podle ISO 13789 čl. 9.4, pokud se liší od návrhového údaje.')
    ground: BufferGroundDesign | None = Field(default=None,exclude_if=lambda value: value is None,
        description='Návrhový okraj explicitně modelovaného nevytápěného prostoru. Standardizované H_g se bere ze zemního modelu.')


class UnconditionedDesignLink(Model):
    zone_a: str
    zone_b: str
    ventilation_w_k: float = Field(ge=0,le=1e7,allow_inf_nan=False)
    bridges_w_k: float = Field(ge=-1e7,le=1e7,allow_inf_nan=False)


class UnconditionedDesignBalance(Model):
    source_basis: Basis
    rooms: dict[str,UnconditionedDesignRoom] = Field(min_length=1,max_length=20)
    links: list[UnconditionedDesignLink] = Field(default_factory=list,max_length=190)
    coupled_ground_domains: dict[str,CoupledBufferDomain] | None = Field(default=None,min_length=1,max_length=10,
        exclude_if=lambda value: value is None)


class FixedUnconditionedResponse(Model):
    method: Literal['sourced-steady-outdoor-temperature-response']
    source_basis: Basis
    probe_outdoor_temperature_c: float = Field(ge=-60,le=5,allow_inf_nan=False)
    probe_zone_temperature_c: float = Field(ge=-60,le=100,allow_inf_nan=False,
        description='Druhý doložený ustálený stav při změně pouze venkovní teploty. Odezva pro Uem používá podmínky ISO 13789 čl. 9.4. Původní stav používá pevnou návrhovou teplotu zóny.')

    def factor(self, outdoor, adjacent):
        step=self.probe_outdoor_temperature_c-outdoor
        if abs(step)<1e-8:
            raise ValueError('Druhý návrhový stav musí mít odlišnou venkovní teplotu.')
        factor=(self.probe_zone_temperature_c-adjacent)/step
        if not 0.<=factor<=1.:
            raise ValueError('Doložená ustálená odezva pasivního souseda musí ležet od 0 do 1.')
        return factor


_NA4_OUTDOOR_C = (-12, -15, -18, -21)
_NA4_VALUES = {
    'attic_leaky': (-6, -9, -12, -15),
    'attic_tight_uninsulated': (-3, -6, -9, -12),
    'attic_tight_insulated': (0, 0, -3, -6),
    'ventilated_double_roof_cavity': (-9, -12, -15, -18),
    'room_mostly_adjacent_to_heated': (15, 15, 15, 15),
    'room_mixed_without_exterior_door': (6, 6, 3, 3),
    'room_mixed_with_exterior_door': (0, 0, -3, -3),
    'internal_staircase': (0, 0, -3, -3),
    'room_mostly_adjacent_to_outdoors_with_door': (-3, -6, -9, -12),
    'basement_partly_below_grade_unventilated': (3, 3, 0, 0),
    'basement_partly_below_grade_ventilated': (0, 0, -3, -3),
}
_NA4_RANGES = {'basement_fully_below_grade': (5, 10), 'plant_room': (15, 20)}


class UnconditionedNA4Room(Model):
    room_type: Literal[
        'attic_leaky', 'attic_tight_uninsulated', 'attic_tight_insulated',
        'ventilated_double_roof_cavity', 'room_mostly_adjacent_to_heated',
        'room_mixed_without_exterior_door', 'room_mixed_with_exterior_door',
        'internal_staircase', 'room_mostly_adjacent_to_outdoors_with_door',
        'basement_partly_below_grade_unventilated', 'basement_partly_below_grade_ventilated',
        'basement_fully_below_grade', 'plant_room']
    source_basis: Basis
    staircase_storey: int | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    selected_temperature_c: float | None = Field(default=None, allow_inf_nan=False,
        exclude_if=lambda value: value is None,
        description='Doložená volba v normovém intervalu pro plně zapuštěný sklep nebo strojovnu.')

    @model_validator(mode='after')
    def validate_selection(self):
        if (self.room_type == 'internal_staircase') != (self.staircase_storey is not None):
            raise ValueError('Podlaží zadejte právě pro vnitřní schodiště podle poznámky k tabulce NA.4.')
        interval = _NA4_RANGES.get(self.room_type)
        chosen = self.selected_temperature_c
        if interval is None and chosen is not None:
            raise ValueError('U pevného řádku tabulky NA.4 teplotu nelze přepsat.')
        if interval is not None and (chosen is None or not interval[0] <= chosen <= interval[1]):
            raise ValueError('Tabulka NA.4 vyžaduje doloženou volbu uvnitř normového intervalu.')
        return self

    def temperature(self, outdoor_c):
        if outdoor_c not in _NA4_OUTDOOR_C:
            raise ValueError('Tabulka NA.4 vyžaduje zimní návrhovou teplotu −12, −15, −18 nebo −21 °C.')
        if self.selected_temperature_c is not None:
            return self.selected_temperature_c
        base = _NA4_VALUES[self.room_type][_NA4_OUTDOOR_C.index(outdoor_c)]
        storey = self.staircase_storey
        if storey is None or storey == 1:
            return base
        return base + (3 if storey <= 4 else 6)


class DesignConditions(Model):
    source_basis: Basis
    outdoor_temperature_c: float = Field(ge=-60,le=5)
    zone_temperatures_c: dict[str,float] = Field(min_length=1,max_length=20,
        description='Pevné návrhové teploty. Vynechte místnosti se samostatnou bilanční nebo tabulkovou metodou.')
    unconditioned_na4_by_zone: dict[str, UnconditionedNA4Room] | None = Field(
        default=None, min_length=1, max_length=20, exclude_if=lambda value: value is None,
        description='Doložený řádek ČSN EN 12831-1, tabulky NA.4, pro nevytápěnou zónu u vytápěné obálky.')
    refrigerated_zones: dict[str, RefrigeratedZone] | None = Field(default=None, min_length=1, max_length=20,
        exclude_if=lambda value: value is None)
    ground_floor_checks: dict[str, FloorCheck] | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None)
    unconditioned_balance_by_role: dict[Literal['actual','classification','requirement'],UnconditionedDesignBalance] | None = Field(
        default=None,exclude_if=lambda value: value is None,
        description='Ustálený výpočet pro Uem podle ISO 13789, příloha C. Uveďte skutečné a použitelné referenční návrhové podklady.')
    cold_uem_fixed_responses_by_role: dict[Literal['actual','classification','requirement'],
        dict[str,FixedUnconditionedResponse]] | None = Field(default=None,min_length=1,max_length=3,
            exclude_if=lambda value: value is None,
            description='Doložené dvoubodové odezvy samostatně řešených sousedů mrazírny, zvlášť pro výpočtové role.')

    @model_validator(mode='after')
    def balance_roles(self):
        balances=self.unconditioned_balance_by_role
        table_rooms=(self.unconditioned_na4_by_zone or {}).keys()
        if table_rooms & self.zone_temperatures_c.keys():
            raise ValueError('Tabulková a pevná návrhová teplota se pro tutéž zónu vylučují.')
        for room in (self.unconditioned_na4_by_zone or {}).values():
            room.temperature(self.outdoor_temperature_c)
        responses=self.cold_uem_fixed_responses_by_role
        if responses is not None:
            if not self.refrigerated_zones:
                raise ValueError('Doloženou odezvu pevného souseda lze použít pouze pro obálku mrazírny.')
            if any(zone.uem_temperature_convention is not None for zone in self.refrigerated_zones.values()):
                raise ValueError('Pro Uem mrazírny zvolte buď konvenci DEKSOFT, nebo doložené dvoubodové odezvy sousedů.')
            if not {'actual','classification'} <= responses.keys() or not responses['actual'] or any(
                    rows.keys()!=responses['actual'].keys() for rows in responses.values()):
                raise ValueError('Doložte stejné sousedy pro hodnocenou budovu a všechny použitelné reference.')
            for rows in responses.values():
                if rows.keys()-self.zone_temperatures_c.keys():
                    raise ValueError('Doložená odezva patří pouze zóně s pevnou návrhovou teplotou.')
                for zid,response in rows.items():
                    response.factor(self.outdoor_temperature_c,self.zone_temperatures_c[zid])
        if balances is None:return self
        if not {'actual','classification'} <= balances.keys():
            raise ValueError('Bilance návrhové teploty potřebuje podklady skutečné a klasifikační role.')
        rooms=balances['actual'].rooms.keys()
        if rooms & (self.zone_temperatures_c.keys() | table_rooms) or any(b.rooms.keys()!=rooms for b in balances.values()):
            raise ValueError('Každá role musí řešit tytéž nevytápěné prostory bez současně zadané pevné nebo tabulkové teploty.')
        ground_rooms={zid for zid,room in balances['actual'].rooms.items() if room.ground is not None}
        if any({zid for zid,room in balance.rooms.items() if room.ground is not None}!=ground_rooms
                for balance in balances.values()):
            raise ValueError('Každá role musí doložit stejné zemní hranice nevytápěné sítě.')
        coupled=balances['actual'].coupled_ground_domains or {}
        domains={key:source.zone_ids for key,source in coupled.items()}
        if any({key:source.zone_ids for key,source in (balance.coupled_ground_domains or {}).items()}!=domains
                for balance in balances.values()):
            raise ValueError('Hodnocená budova i obě reference musí používat stejné zóny společných zemních domén.')
        if (ground_rooms or domains) and not self.refrigerated_zones:
            raise ValueError('Zemní hranice návrhové sítě vyžaduje doloženou obálku mrazírny.')
        return self


def partition_transmittance(partition):
    films=.17 if partition.kind=='window' else (
        1/(partition.hci_a_w_m2k+partition.hri_a_w_m2k)+1/(partition.hci_b_w_m2k+partition.hri_b_w_m2k))
    return 1/(partition.resistance_m2k_w+films)


def _cold_buffer_reductions(matrix, ids, rooms, outside, pairs, fixed, conditioned, cold_zone_ids,
        fixed_responses, ground, refrigerated_ids, basement_exits):
    """Decompose the steady buffer equations into outdoor, other boundary and gain responses."""
    neighbours = {zid: set() for zid in rooms}
    for (a, b), conductance in pairs.items():
        if conductance > 0:
            if a in neighbours:
                neighbours[a].add(b)
            if b in neighbours:
                neighbours[b].add(a)

    eligible = {}
    visited = set()
    for zid in rooms:
        if zid in visited:
            continue
        component, anchors = {zid}, set()
        pending = [zid]
        while pending:
            current = pending.pop()
            adjacent = neighbours[current]
            new_rooms = (adjacent & rooms.keys()) - component
            pending.extend(new_rooms)
            component.update(new_rooms)
            anchors.update(adjacent - rooms.keys())
        visited.update(component)
        serves_freezer = bool(anchors & cold_zone_ids or (component & ground.keys() and anchors & refrigerated_ids))
        if serves_freezer and anchors <= (conditioned | fixed_responses.keys()):
            for member in component:
                eligible[member] = (sorted(component), sorted(anchors))
    if not eligible:
        return {}

    # Uniform cold/ambient boundary projection reduces to 7.5 Eq. (5)/(6).
    # Keeping separate right-hand sides makes the C.1 extension auditable.
    rows=[i for i,zid in enumerate(ids) if zid in eligible]
    ids=[ids[i] for i in rows]
    matrix=matrix[np.ix_(rows,rows)]
    anchors=sorted({anchor for _, group in eligible.values() for anchor in group})
    columns={anchor:i for i,anchor in enumerate(anchors,1)}
    index={zid:i for i,zid in enumerate(ids)}
    ground_columns={zid:i for i,zid in enumerate((zid for zid in ids if zid in ground),len(anchors)+1)}
    rhs=np.zeros((len(ids),len(anchors)+len(ground_columns)+3))
    rhs[:,0]=[outside[zid] for zid in ids]
    for zid,column in ground_columns.items():
        rhs[index[zid],column]=ground[zid]
        if zid in basement_exits:
            rhs[index[zid],-2]=outside[zid]
    rhs[:,-1]=[rooms[zid].direct_gains_w for zid in ids]
    for (a,b),conductance in pairs.items():
        for zid,anchor in ((a,b),(b,a)):
            if zid in eligible and anchor in columns:
                rhs[index[zid],columns[anchor]]+=conductance
    solution=np.linalg.solve(matrix,rhs)
    if not np.isfinite(solution).all() or np.max(abs(matrix@solution-rhs))>1e-6:
        raise ValueError('Výpočet teplotní redukce pasivní hranice mrazírny se neuzavřel.')
    result = {}
    for zid, values in zip(ids, solution, strict=True):
        buffer_ids,anchor_ids=eligible[zid]
        weights={anchor:float(values[columns[anchor]]) for anchor in anchor_ids}
        ground_weights={member:float(values[ground_columns[member]]) for member in buffer_ids if member in ground_columns}
        direct=float(values[0])
        if (min(direct,*weights.values(),*ground_weights.values()) < -1e-10
                or not math.isclose(math.fsum([direct,*weights.values(),*ground_weights.values()]),1.,abs_tol=1e-10,rel_tol=0.)):
            raise ValueError('Odezvy návrhové sítě mrazírny musejí být nezáporné a dát součet 1.')
        external=math.fsum(weights[z]*fixed_responses[z]['reduction_b'] for z in anchor_ids if z in fixed_responses)
        weight=direct+external
        if not -1e-10 <= weight <= 1. + 1e-10:
            raise ValueError('Vliv venkovní teploty v pasivní síti musí být v intervalu 0 až 1.')
        inside_ids=[anchor for anchor in anchor_ids if anchor in conditioned]
        uniform=(set(anchor_ids)<=conditioned and len({fixed[a] for a in inside_ids})==1)
        result[zid] = dict(reduction_b=float(np.clip(weight, 0., 1.)), buffer_zone_ids=buffer_ids,
            conditioned_zone_ids=inside_ids,uniform_conditioned_zone_ids=inside_ids if uniform else [],
            outdoor_response_direct=direct,outdoor_response_through_fixed_neighbours=external,
            fixed_boundary_temperature_response_by_zone=weights,direct_gain_temperature_shift_k=float(values[-1]),
            **(dict(ground_temperature_response_by_zone=ground_weights,
                outdoor_response_via_grounded_buffers=float(values[-2])) if ground_weights else {}),
            method=('ISO13789-7.5-passive-outdoor-conductance-response' if uniform and not any(
                rooms[member].direct_gains_w for member in buffer_ids) else 'ISO13789-C1-mixed-boundary-outdoor-response'))
    return result


def resolve_design_temperatures(case,design,conditioned,role,*,tabular_temperatures=None,
        cold_zone_ids=frozenset(),refrigerated_ids=frozenset()):
    """Steady C.1 balances with one energy equation per modeled buffer."""
    fixed={**design.zone_temperatures_c, **(tabular_temperatures or {})}
    responses_by_role=design.cold_uem_fixed_responses_by_role
    fixed_responses={}
    if responses_by_role is not None:
        if role not in responses_by_role:
            raise ValueError(f'Chybí doložená odezva pevného souseda pro výpočtovou roli {role}.')
        if responses_by_role[role].keys() & conditioned:
            raise ValueError('Odezvu pevného nevytápěného souseda nelze přidělit upravované zóně.')
        fixed_responses={zid:dict(reduction_b=item.factor(design.outdoor_temperature_c,fixed[zid]),
            design_temperature_c=fixed[zid],source=item.model_dump(mode='json')) for zid,item in responses_by_role[role].items()}
    if design.unconditioned_balance_by_role is None:
        return fixed,dict(role=role,cold_fixed_neighbour_responses=fixed_responses) if fixed_responses else None
    spec=design.unconditioned_balance_by_role.get(role)
    if spec is None:
        raise ValueError('Chybí samostatné podklady návrhové bilance pro výpočtovou roli '+str(role)+'.')
    zones={z.id:z for z in case.zones}
    rooms=spec.rooms
    if rooms.keys() & conditioned or (set(fixed)|set(rooms))!=set(zones):
        raise ValueError('Návrhová bilance musí pokrýt jen doložené nevytápěné prostory; teploty ostatních zón musejí být zadané.')
    ids=sorted(rooms)
    index={zid:i for i,zid in enumerate(ids)}
    coupled=coupled_buffers(case,rooms,conditioned,spec.coupled_ground_domains,role) if spec.coupled_ground_domains else {}
    coupled_by_zone={zid:domain for domain in coupled.values() for zid in rooms.keys() & domain['design_exterior'].keys()}
    outside={};characterization_outside={};pairs={};ground={};standardized_ground={};ground_temperature={}
    for zid,room in rooms.items():
        surfaces=zones[zid].surfaces
        ground_surfaces=[s for s in surfaces if s.boundary=='ground']
        if any(s.boundary not in ('outdoors','adiabatic','ground') for s in surfaces):
            raise ValueError(f'{zid}: návrhová síť vyžaduje venkovní, doloženou zemní nebo adiabatickou hranici.')
        domain=coupled_by_zone.get(zid)
        if domain is not None and room.ground is not None:
            raise ValueError(f'{zid}: společná zemní doména už obsahuje vlastní vnější vazbu zóny.')
        if bool(ground_surfaces)!=(room.ground is not None or domain is not None):
            raise ValueError(f'{zid}: zemina v návrhové síti vyžaduje vlastní metodu s fyzickými plochami a doloženým návrhovým okrajem.')
        if room.ground is not None:
            from .penb_ground_characterization import buffer_ground
            ground[zid]=room.ground.conductance_w_k
            ground_temperature[zid]=room.ground.equivalent_boundary_temperature_c
            standardized_ground[zid]=buffer_ground(zones[zid],ground_surfaces)
        elif domain is not None:
            ground[zid]=domain['design_exterior'][zid]
            ground_temperature[zid]=domain['design_exterior_temperature_c']
            standardized_ground[zid]=dict(conductance_w_k=domain['characterization_exterior'][zid],
                faces=domain['audit']['physical_ground_face_ids_by_zone'][zid],outside_exits_belong_to_basement_path=False)
        surface_conductance=math.fsum(s.area_m2/(s.resistance_m2k_w+(.17 if s.kind=='window' else
            1/(s.hci_w_m2k+s.hri_w_m2k)+1/24.14)) for s in surfaces if s.boundary=='outdoors')
        outside[zid]=surface_conductance+room.outdoor_bridges_w_k+room.outdoor_ventilation_w_k
        standard_air=room.characterization_outdoor_ventilation_w_k
        characterization_outside[zid]=outside[zid] if standard_air is None else (
            surface_conductance+room.outdoor_bridges_w_k+standard_air)
        if min(outside[zid],characterization_outside[zid])<0:
            raise ValueError(f'{zid}: celková vazba nevytápěného prostoru k venkovnímu prostředí nesmí být záporná.')
    for p in case.partitions:
        if p.zone_a in rooms or p.zone_b in rooms:
            key=tuple(sorted((p.zone_a,p.zone_b)))
            pairs[key]=pairs.get(key,0.)+p.area_m2*partition_transmittance(p)
    ground_pair_adjustments={}
    for domain in coupled.values():
        for key,conductance in domain['design_internal'].items():
            if not rooms.keys() & set(key):
                continue
            pairs[key]=pairs.get(key,0.)+conductance
            ground_pair_adjustments[key]=domain['characterization_internal'][key]-conductance
    supplements=set()
    conditioned_ventilation={}
    for link in spec.links:
        key=tuple(sorted((link.zone_a,link.zone_b)))
        if link.zone_a==link.zone_b or set(key)-zones.keys() or not rooms.keys() & set(key) or key in supplements:
            raise ValueError('Návrhová vazba musí spojovat dvě různé známé zóny s nevytápěnou stranou a mít jedinečnou dvojici.')
        supplements.add(key)
        pairs[key]=pairs.get(key,0.)+link.ventilation_w_k+link.bridges_w_k
        if (cold_zone_ids or ground) and link.ventilation_w_k and set(key) & conditioned and set(key) & rooms.keys():
            conditioned_ventilation[key]=link.ventilation_w_k
    for link in [*case.air_links,*case.thermal_links,*(case.operative_bridge_links or [])]:
        if link.zone_a not in rooms and link.zone_b not in rooms:continue
        if link.zone_b is not None and tuple(sorted((link.zone_a,link.zone_b))) not in supplements:
            raise ValueError('Hodinová vazba nevytápěné zóny potřebuje vlastní návrhovou hodnotu přenosu.')
    directed=case.directed_airflow
    if directed is not None and (
            any(directed.outdoor_supply_m3_h.get(zid,0.) or directed.outdoor_exhaust_m3_h.get(zid,0.) for zid in ids)
            or any(link.source_zone in rooms or link.target_zone in rooms for link in directed.transfers)):
        raise ValueError('Jednosměrná mezizónová výměna vyžaduje samostatnou návrhovou bilanci hmoty a tepla.')
    matrix=np.diag([outside[zid]+ground.get(zid,0.) for zid in ids])
    rhs=np.array([outside[zid]*design.outdoor_temperature_c+rooms[zid].direct_gains_w+
        ground.get(zid,0.)*ground_temperature.get(zid,0.) for zid in ids])
    for (a,b),h in pairs.items():
        if h<0:raise ValueError('Celková vazba mezi místnostmi nesmí být záporná.')
        for owner,other in ((a,b),(b,a)):
            if owner not in index:continue
            i=index[owner]
            matrix[i,i]+=h
            if other in index:matrix[i,index[other]]-=h
            else:rhs[i]+=h*fixed[other]
    try:
        # A positive definite Laplacian requires every connected group to
        # reach a fixed-temperature node or the exterior.
        np.linalg.cholesky(matrix)
        values=np.linalg.solve(matrix,rhs)
    except np.linalg.LinAlgError as error:
        raise ValueError('Návrhová síť obsahuje nevytápěný prostor bez tepelné vazby na známou teplotu.') from error
    residual=float(np.max(np.abs(matrix@values-rhs)))
    if not np.isfinite(values).all() or residual>1e-6:
        raise ValueError('Ustálená návrhová bilance nevytápěných prostor se numericky neuzavřela.')
    temperatures=dict(zip(ids,map(float,values)))
    basement_exits={zid for zid,entry in standardized_ground.items() if entry['outside_exits_belong_to_basement_path']}
    cold_reductions = (_cold_buffer_reductions(matrix, ids, rooms, outside, pairs, fixed, conditioned, cold_zone_ids,
        fixed_responses,ground,refrigerated_ids,basement_exits) if cold_zone_ids or ground else {})
    for zid,response in cold_reductions.items():
        rebuilt=math.fsum([response['outdoor_response_direct']*design.outdoor_temperature_c,
            response['direct_gain_temperature_shift_k'],*(weight*fixed[anchor]
                for anchor,weight in response['fixed_boundary_temperature_response_by_zone'].items()),
            *(weight*ground_temperature[member]
                for member,weight in response.get('ground_temperature_response_by_zone',{}).items())])
        if not math.isclose(rebuilt,temperatures[zid],abs_tol=1e-8,rel_tol=0.):
            raise ArithmeticError('Součet vlivů sousedů, venku a zisků musí obnovit návrhovou teplotu mrazírenské hranice.')
    if cold_reductions and (conditioned_ventilation or ground or characterization_outside!=outside):
        # ISO 13789 §9.4 sets the airflow between conditioned and
        # unconditioned spaces to zero for transmission characterization.
        # It remains in the physical design-temperature balance above.
        characterization_matrix=matrix.copy()
        characterization_pairs=pairs.copy()
        standard_ground={zid:audit['conductance_w_k'] for zid,audit in standardized_ground.items()}
        for zid in ids:
            characterization_matrix[index[zid],index[zid]]+=(
                characterization_outside[zid]-outside[zid]+standard_ground.get(zid,0.)-ground.get(zid,0.))
        for (a,b),delta in ground_pair_adjustments.items():
            characterization_pairs[a,b]+=delta
            for owner,other in ((a,b),(b,a)):
                if owner in index:
                    i=index[owner]
                    characterization_matrix[i,i]+=delta
                    if other in index:
                        characterization_matrix[i,index[other]]-=delta
        for key,airflow in conditioned_ventilation.items():
            zid=next(zone for zone in key if zone in rooms)
            characterization_pairs[key]-=airflow
            if characterization_pairs[key]<0:
                raise ValueError('Vazba prostupem do nevytápěné zóny bez větrání nesmí být záporná.')
            characterization_matrix[index[zid],index[zid]]-=airflow
        characterized=_cold_buffer_reductions(characterization_matrix,ids,rooms,characterization_outside,
            characterization_pairs,fixed,conditioned,cold_zone_ids,fixed_responses,standard_ground,refrigerated_ids,
            basement_exits)
    else:
        characterized=cold_reductions
    cold_reductions={zid:response for zid,response in cold_reductions.items() if zid in characterized}
    if ground.keys()-cold_reductions.keys():
        raise ValueError('Doložený zemní okraj musí patřit do úplné návrhové sítě mrazírny.')
    for zid,response in cold_reductions.items():
        standard=characterized[zid]
        response['design_outdoor_response_b']=response['reduction_b']
        ground_share=math.fsum(standard.get('ground_temperature_response_by_zone',{}).values())
        b=standard['reduction_b']+ground_share
        if not -1e-10<=b<=1.+1e-10:
            raise ArithmeticError('Venkovní a zemní odezva mrazírenské hranice musí dát platný redukční činitel.')
        response['reduction_b']=float(np.clip(b,0.,1.))
        if 'ground_temperature_response_by_zone' in standard:
            response.update(method='ISO13370-and-ISO13789-mixed-grounded-buffer-response',
                characterization_grounded_buffer_b=ground_share+standard['outdoor_response_via_grounded_buffers'],
                characterization_ground_only_b=ground_share,
                design_ground_temperatures_c={member:ground_temperature[member]
                    for member in response['ground_temperature_response_by_zone']})
        response['characterization_basis']='ČSN EN ISO 13789:2019 čl. 9.4, bez výměny vzduchu mezi upravovanou a nevytápěnou zónou'
        response['characterization_excluded_ventilation_w_k']=math.fsum(
            value for key,value in conditioned_ventilation.items() if set(key) & set(response['buffer_zone_ids']))
    conditioned_ground_by_face={face:dict(
        htr_via_buffers_w_k=math.fsum(h*cold_reductions[zid]['reduction_b'] for zid,h in links.items()),
        conductances_to_buffers_w_k=links)
        for domain in coupled.values() for face,links in domain['characterization_conditioned_face_links'].items()}
    return {**fixed,**temperatures},dict(role=role,temperatures_c=temperatures,
        outdoor_conductance_w_k=outside,connections=[dict(zones=list(key),conductance_w_k=h) for key,h in sorted(pairs.items())],
        max_residual_w=residual,source_basis=spec.source_basis.model_dump(mode='json'),
        **(dict(cold_buffer_reductions=cold_reductions) if cold_reductions else {}),
        **(dict(cold_fixed_neighbour_responses=fixed_responses) if fixed_responses else {}),
        **(dict(characterization_outdoor_conductance_w_k=characterization_outside)
            if characterization_outside!=outside and cold_reductions else {}),
        **(dict(ground_boundaries={zid:dict(design=(rooms[zid].ground.model_dump(mode='json') if rooms[zid].ground else
                dict(conductance_w_k=ground[zid],equivalent_boundary_temperature_c=ground_temperature[zid])),
            characterization=audit) for zid,audit in standardized_ground.items()}) if ground else {}),
        **(dict(coupled_ground_domains={key:value['audit'] for key,value in coupled.items()}) if coupled else {}),
        **(dict(conditioned_ground_by_face=conditioned_ground_by_face) if conditioned_ground_by_face else {}),
        source_locator='ČSN EN ISO 13789:2019 čl. 7.5 rovnice 5–7 a příloha C, rovnice C.1')


def reduction(indoor_c,adjacent_c,outdoor_c):
    if not all(math.isfinite(v) for v in [indoor_c,adjacent_c,outdoor_c]) or indoor_c<=outdoor_c:
        raise ValueError('Teplotní redukce vyžaduje konečné doložené teploty a vytápěný prostor teplejší než návrhový venek.')
    return max(0.,(indoor_c-adjacent_c)/(indoor_c-outdoor_c))


def area_bridge_conductance(rows,delta_u):
    if any('bridge_htr_w_k' in r for r in rows):
        return math.fsum(r.get('bridge_htr_w_k',r.get('system_boundary_area_m2',r['area_m2'])*delta_u) for r in rows)
    return delta_u*math.fsum(r.get('system_boundary_area_m2',r['area_m2']) for r in rows)


def aggregate(elements,bridge_delta_u,*,detailed_bridge_conductance_w_k=None):
    if not math.isfinite(bridge_delta_u) or bridge_delta_u<0:
        raise ValueError('Přirážka tepelných vazeb nesmí být záporná nebo nekonečná.')
    rows=[]
    for raw in elements:
        a,u,b=(raw[k] for k in ['area_m2','u_assessed_w_m2k','reduction_b'])
        boundary_area=raw.get('system_boundary_area_m2',a)
        minimum=raw.get('minimum_reference_ground_h_w_k',0.)
        if not all(math.isfinite(v) for v in [a,boundary_area,u,b,minimum]) or a<=0 or boundary_area<=0 or u<=0 or b<0 or minimum<0:
            raise ValueError('Neplatná plocha, U, redukce nebo minimální referenční tok obálky.')
        h=max(a*u*b,minimum)
        rows.append(dict(raw,htr_w_k=h,included_in_area=h>0 or raw.get('deksoft_keep_zero_conductance_area') is True))
    area=math.fsum(r.get('system_boundary_area_m2',r['area_m2']) for r in rows if r['included_in_area'])
    if area<=0:raise ValueError('Chybí kladná teplosměnná plocha hodnocené obálky.')
    conduction=math.fsum(r['htr_w_k'] for r in rows)
    if detailed_bridge_conductance_w_k is not None:
        if bridge_delta_u != 0 or not math.isfinite(detailed_bridge_conductance_w_k):
            raise ValueError('Podrobný součet tepelných vazeb nahrazuje plošnou přirážku; nelze je sečíst.')
        bridges=detailed_bridge_conductance_w_k
    else:
        bridges=area_bridge_conductance([r for r in rows if r['included_in_area']],bridge_delta_u)
    if conduction+bridges<0 or (conduction+bridges==0 and not any(
            row.get('deksoft_keep_zero_conductance_area') is True for row in rows)):
        raise ValueError('Součet plošného prostupu a tepelných vazeb musí být kladný.')
    result=dict(mean_u_w_m2k=(conduction+bridges)/area,area_m2=area,htr_w_k=conduction+bridges,
        htr_constructions_w_k=conduction,thermal_bridges_w_k=bridges,
        thermal_bridge_delta_u=bridge_delta_u,elements=rows,
        scope='Explicit design-temperature envelope, including conditioned/unheated interfaces once; sources, full national boundary derivation and building method remain subject to review.',
        can_issue=False,full_czech_penb_validated=False)
    if detailed_bridge_conductance_w_k is not None:
        result.update(thermal_bridge_delta_u=bridges/area,
            thermal_bridge_method='source-bound-exterior-psi-chi-inventory',
            delta_U_is_equivalent_for_reporting_only=True)
    return result
