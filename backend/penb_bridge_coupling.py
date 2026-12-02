"""Reduce sourced stationary heat-flow runs to reciprocal boundary couplings."""
from itertools import combinations
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.optimize import nnls

from .models import Model
from .penb_bridge_results import SOURCE
from .penb_normative import Basis
from .penb_opening_transmittance import digest


Identifier = Annotated[str, Field(min_length=1, max_length=100)]
Temperature = Annotated[float, Field(ge=-100, le=200)]
HeatFlow = Annotated[float, Field(ge=-1e8, le=1e8)]
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class NumericalRun(Model):
    id: Identifier
    source_basis: Basis
    boundary_temperature_c: dict[Identifier, Temperature] = Field(min_length=3, max_length=12)
    heat_flow_into_detail: dict[Identifier, HeatFlow] = Field(min_length=3, max_length=12)


class AccountedPath(Model):
    id: Identifier
    boundaries: tuple[Identifier, Identifier]
    conductance_w_k: float = Field(gt=0, le=1e8)
    source_basis: Basis


class Indoor(Model):
    kind: Literal['indoor_operative']
    air_c: Temperature
    mean_radiant_c: Temperature

    @property
    def temperature_c(self):
        return (self.air_c + self.mean_radiant_c) / 2


class Outdoor(Model):
    kind: Literal['outdoor_air']
    temperature_c: Temperature


class OperatingState(Model):
    id: Identifier
    boundaries: dict[Identifier, Annotated[Indoor | Outdoor, Field(discriminator='kind')]] = Field(
        min_length=3, max_length=12)


class Request(Model):
    source_basis: Basis
    numerical_model_validation_basis: Basis
    geometry_and_boundary_basis: Basis
    dimension_system: Literal['internal', 'external']
    flow_unit: Literal['W', 'W/m']
    section_length_m: float | None = Field(default=None, gt=0, le=1e4)
    boundaries: dict[Identifier, Literal['indoor_operative', 'outdoor_air']] = Field(min_length=3, max_length=12)
    source_balance_tolerance: float = Field(gt=0, le=10,
        description='Doložená absolutní přesnost toků a uzávěry převzatého podkladu v jeho jednotce W nebo W/m.')
    tolerance_source_basis: Basis
    runs: list[NumericalRun] = Field(min_length=2, max_length=60)
    check_runs: list[NumericalRun] = Field(default_factory=list, max_length=30)
    accounted_paths: list[AccountedPath] = Field(max_length=500,
        description='Úplný soupis cest téhož detailu již započtených v hlavním modelu, včetně odpovídající délky.')
    accounted_paths_basis: Basis
    operating_states: list[OperatingState] = Field(default_factory=list, max_length=8760)

    @model_validator(mode='after')
    def boundary_inventory(self):
        if (self.flow_unit == 'W/m') != (self.section_length_m is not None):
            raise ValueError('Výsledek 2D ve W/m vyžaduje délku detailu. Výsledek 3D ve W ji nepřebírá.')
        ids = self.boundaries.keys()
        runs = self.runs + self.check_runs
        if len({run.id for run in runs}) != len(runs):
            raise ValueError('Numerické běhy vyžadují jedinečná ID.')
        for run in runs:
            if run.boundary_temperature_c.keys() != ids or run.heat_flow_into_detail.keys() != ids:
                raise ValueError(f'{run.id}: výpočet musí obsahovat teploty a toky všech zadaných prostředí.')
            if abs(math.fsum(run.heat_flow_into_detail.values())) > self.source_balance_tolerance:
                raise ValueError(f'{run.id}: součet toků do detailu překračuje doloženou přesnost podkladu.')
        if len({path.id for path in self.accounted_paths}) != len(self.accounted_paths):
            raise ValueError('Započtené tepelné cesty vyžadují jedinečná ID.')
        for path in self.accounted_paths:
            if len(set(path.boundaries)) != 2 or set(path.boundaries) - ids:
                raise ValueError(f'{path.id}: započtená cesta musí spojit dvě různé hranice téhož detailu.')
        if len({state.id for state in self.operating_states}) != len(self.operating_states):
            raise ValueError('Provozní stavy vyžadují jedinečná ID.')
        for state in self.operating_states:
            if {key: value.kind for key, value in state.boundaries.items()} != self.boundaries:
                raise ValueError(f'{state.id}: provozní stav musí obsahovat odpovídající druh teploty na každé hranici.')
        return self


def _matrix(temperatures, ids, incidence):
    # Each column is a single reciprocal pair, with opposite signs at its two ports.
    values = np.asarray([temperatures[key] for key in ids])
    return incidence * (values @ incidence)


class AreaPath(Model):
    id: Identifier
    source_surface_id: Annotated[str, Field(min_length=1, max_length=300)]
    area_m2: float = Field(gt=0, le=1e6)


class ProjectDetail(Model):
    exterior_boundary: Identifier
    zone_by_boundary: dict[Identifier, Identifier] = Field(min_length=2, max_length=11)
    area_paths: list[AreaPath] = Field(min_length=2, max_length=500)
    numerical: Request


class ProjectInventory(Model):
    geometry_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    complete_exterior_detail_survey_basis: Basis
    details: dict[Identifier, ProjectDetail] = Field(min_length=1, max_length=100)


def calculate(raw):
    request = Request.model_validate(raw)
    ids = sorted(request.boundaries)
    pairs = list(combinations(range(len(ids)), 2))
    incidence = np.zeros((len(ids), len(pairs)))
    for column, (i, j) in enumerate(pairs):
        incidence[i, column], incidence[j, column] = 1., -1.
    matrix = np.vstack([_matrix(run.boundary_temperature_c, ids, incidence) for run in request.runs])
    flows = np.asarray([run.heat_flow_into_detail[key] for run in request.runs for key in ids])
    if np.linalg.matrix_rank(matrix) != len(pairs):
        raise ValueError('Teplotní kombinace neumožňují rozlišit všechny součinitele vazeb.')
    try:
        coefficients, _ = nnls(matrix, flows)
    except RuntimeError as error:
        raise ValueError('Odvození nezáporných součinitelů z převzatých běhů nedosáhlo řešení.') from error
    run_checks = []
    for role, runs in (('identification', request.runs), ('check', request.check_runs)):
        for run in runs:
            predicted = _matrix(run.boundary_temperature_c, ids, incidence) @ coefficients
            measured = np.asarray([run.heat_flow_into_detail[key] for key in ids])
            maximum_error = float(np.max(np.abs(predicted-measured)))
            if maximum_error > request.source_balance_tolerance:
                raise ValueError(f'{run.id}: žádná převzatá bilance v doložené přesnosti nepotvrdila reciproční nezáporné vazby.')
            run_checks.append(dict(id=run.id, role=role, predicted_heat_flow_into_detail=dict(zip(ids, predicted.tolist())),
                maximum_absolute_error=maximum_error))

    length = request.section_length_m if request.flow_unit == 'W/m' else 1.
    gross = coefficients * length
    accounted_paths = {}
    for path in request.accounted_paths:
        accounted_paths.setdefault(tuple(sorted(path.boundaries)), []).append(path)
    accounted = []
    rows = []
    for (i, j), value in zip(pairs, gross, strict=True):
        pair = (ids[i], ids[j])
        paths = accounted_paths.get(pair, ())
        total = math.fsum(path.conductance_w_k for path in paths)
        accounted.append(total)
        rows.append(dict(boundaries=list(pair), gross_conductance_w_k=float(value),
            already_accounted_w_k=total, incremental_conductance_w_k=float(value)-total,
            already_accounted_path_ids=[path.id for path in paths]))

    incremental = gross - accounted
    operating_states = []
    for state in request.operating_states:
        temperatures = {key: value.temperature_c for key, value in state.boundaries.items()}
        operator = _matrix(temperatures, ids, incidence)
        operating_states.append(dict(id=state.id, boundary_temperature_c=temperatures,
            gross_heat_flow_into_detail_w=dict(zip(ids, (operator @ gross).tolist())),
            incremental_heat_flow_into_detail_w=dict(zip(ids, (operator @ incremental).tolist()))))
    payload = request.model_dump(mode='json')
    return dict(method='stationary_reciprocal_couplings_from_source_heat_flows',
        source=dict(standard=SOURCE['standard'], catalogue=SOURCE['catalogue'], url=SOURCE['url'],
                    subject_clauses=['3.16–3.18', '10.3', '12.2', 'Annex E']),
        input=payload, input_sha256=digest(payload), implementation_sha256=IMPLEMENTATION_SHA256,
        source_heat_flow_unit=request.flow_unit, source_balance_tolerance=request.source_balance_tolerance,
        pair_conductances=rows, source_run_checks=run_checks, operating_states=operating_states,
        numerical_field_solved_here=False, supplied_numerical_model_validated_here=False,
        main_assessment_integrated=False, can_issue=False)
