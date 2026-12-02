"""Explicit ISO52016 §6.5.11 internal mass inventory, without a new default.

The legal C_R scalar does not prescribe a nodal decomposition. This module
implements the inspected permission to put directly accessible intra-zone
mass into the environment aggregate. It proves accounting and operands for
an explicitly selected inventory, never a mandatory Czech embedding policy.
Source reading: penb-reference-operand-closure-2026-10-29/normative001.
"""
import hashlib
import json
import math
from copy import deepcopy
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

VERSION = 'iso52016-explicit-internal-mass-inventory-1'


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class Part(Model):
    id: str = Field(min_length=1, max_length=100)
    zone_id: str = Field(min_length=1, max_length=100)
    scope: Literal['intrazonal', 'interzone', 'exterior', 'ground']
    capacity_j_k: float = Field(gt=0, le=1e14)
    access_resistance_m2k_w: float = Field(ge=0, le=100)
    storage_owner: Literal['environment_aggregate', 'separate_nodes']
    node_id: str | None = Field(default=None, min_length=1, max_length=100)
    source_basis: Basis

    @model_validator(mode='after')
    def eligible_owner(self):
        if self.storage_owner == 'environment_aggregate':
            if self.scope != 'intrazonal' or self.access_resistance_m2k_w != 0:
                raise ValueError('Only directly accessible intra-zone mass without thermal resistance may enter the environment aggregate.')
            if self.node_id is not None:
                raise ValueError('Lumped mass cannot retain the same storage in a separate node.')
        elif self.node_id is None:
            raise ValueError('Separately represented mass requires its actual storage node identifier.')
        return self


class ZoneInventory(Model):
    zone_id: str = Field(min_length=1, max_length=100)
    useful_area_m2: float = Field(gt=0, le=1e6)
    useful_area_basis: Basis
    air_furniture_capacity_j_m2k: float = Field(gt=0, le=1e7)
    air_furniture_basis: Basis
    parts: list[Part] = Field(default_factory=list, max_length=10000)
    # This selects a declared budget to check. It does NOT invent a national
    # interpretation of what that budget contains or distribute a residual.
    selected_reference_budget_kj_m2k: float | None = Field(default=None, gt=0, le=1e4)
    selected_reference_budget_basis: Basis | None = None
    selected_reference_representation: Literal['lumped_accessible_internal', 'explicit_internal_inventory'] | None = None

    @model_validator(mode='after')
    def complete_inventory(self):
        selected = [self.selected_reference_budget_kj_m2k,
                    self.selected_reference_budget_basis, self.selected_reference_representation]
        if any(v is not None for v in selected) and not all(v is not None for v in selected):
            raise ValueError('A selected reference budget requires its own source and unit.')
        if len({p.id for p in self.parts}) != len(self.parts):
            raise ValueError('A physical mass part must occur exactly once.')
        if any(p.zone_id != self.zone_id for p in self.parts):
            raise ValueError('All internal mass parts must belong to the selected zone.')
        return self


def calculate(inventory: ZoneInventory | dict, *, represented_node_capacity_j_k: dict[str, float]):
    """Build the aggregate and reconcile every separately owned mass node.

    The node map must come from the caller's current source/model inventory;
    a source title or digest is provenance, not independent authentication.
    Nodes outside this explicitly selected inventory are not an input here.
    """
    c = ZoneInventory.model_validate(inventory)
    if any(not isinstance(k, str) or not k or not math.isfinite(v) or v <= 0
           for k, v in represented_node_capacity_j_k.items()):
        raise ValueError('Represented node capacities require unique nonempty IDs and positive finite capacities.')
    grouped = {}
    for part in c.parts:
        if part.storage_owner == 'separate_nodes':
            grouped.setdefault(part.node_id, []).append(part.capacity_j_k)
    assigned = {key: math.fsum(values) for key, values in grouped.items()}
    if set(assigned) != set(represented_node_capacity_j_k):
        raise ValueError('Every selected separately represented storage node must have exactly one complete part inventory.')
    if any(not math.isclose(value, represented_node_capacity_j_k[key], rel_tol=1e-12, abs_tol=1e-7)
           for key, value in assigned.items()):
        raise ValueError('Mass part capacities do not equal their actual separately represented node capacities.')
    air = c.useful_area_m2 * c.air_furniture_capacity_j_m2k
    lumped = math.fsum(p.capacity_j_k for p in c.parts if p.storage_owner == 'environment_aggregate')
    capacity = air + lumped
    selected = c.selected_reference_budget_kj_m2k
    expected = None if selected is None else selected * 1000 * c.useful_area_m2
    separate_inside = math.fsum(p.capacity_j_k for p in c.parts
        if p.scope == 'intrazonal' and p.storage_owner == 'separate_nodes')
    if c.selected_reference_representation == 'lumped_accessible_internal' and separate_inside:
        raise ValueError('A selected lumped internal reference budget cannot also retain unexplained intra-zone storage in separate nodes.')
    budget_capacity = capacity + (separate_inside if c.selected_reference_representation == 'explicit_internal_inventory' else 0.)
    if expected is not None and not math.isclose(budget_capacity, expected, rel_tol=1e-12, abs_tol=1e-7):
        raise ValueError('The explicitly selected reference aggregate budget is not closed; no residual mass is allocated automatically.')
    result = dict(method=VERSION, zone_id=c.zone_id, useful_area_m2=c.useful_area_m2,
        air_furniture_capacity_j_k=air, directly_accessible_internal_capacity_j_k=lumped,
        environment_capacity_j_k=capacity,
        environment_areal_capacity_j_m2k=capacity/c.useful_area_m2,
        separately_represented_capacity_j_k=math.fsum(assigned.values()),
        separate_node_inventory=assigned,
        selected_reference_budget_kj_m2k=selected,
        selected_reference_budget_j_k=expected,
        selected_reference_representation=c.selected_reference_representation,
        represented_reference_internal_budget_j_k=budget_capacity if selected is not None else None,
        selected_budget_accounting_closed=expected is not None,
        inventory_sha256=_digest(c.model_dump(mode='json')),
        represented_nodes_sha256=_digest(represented_node_capacity_j_k),
        source_bases_authenticated=False,
        eligible_mass_and_exclusive_storage_accounting_verified=True,
        no_boundary_mass_reallocated=True,
        mandatory_Czech_CR165_embedding_proven=False,
        different_mass_distributions_claimed_dynamically_equivalent=False,
        whole_PENB_acceptance=False, can_issue=False,
        source_locator='ČSN EN ISO52016-1:2019 §6.5.11 Eq63 and note2; B.17')
    result['observation_sha256'] = _digest(result)
    return result


def validate_zones(inventories: list[ZoneInventory | dict], *, represented_nodes_by_zone: dict[str, dict[str, float]]):
    """Validate a multi-zone inventory without counting a shared mass twice."""
    cases = [ZoneInventory.model_validate(row) for row in inventories]
    if len({c.zone_id for c in cases}) != len(cases):
        raise ValueError('A zone inventory must occur exactly once.')
    parts = [p.id for c in cases for p in c.parts]
    nodes = [key for row in represented_nodes_by_zone.values() for key in row]
    if len(set(parts)) != len(parts) or len(set(nodes)) != len(nodes):
        raise ValueError('A physical part or shared storage node cannot be owned by multiple zones.')
    if set(represented_nodes_by_zone) != {c.zone_id for c in cases}:
        raise ValueError('The current represented-node map must cover exactly the selected zones.')
    return {c.zone_id: calculate(c, represented_node_capacity_j_k=represented_nodes_by_zone[c.zone_id]) for c in cases}


def apply_to_case(raw_case: dict, inventories: dict[str, ZoneInventory | dict]):
    """Apply an opt-in inventory to current raw role input, before validation.

    Derive scope/capacity of separate storage owners from the actual physical
    constructions; a client cannot call a party wall 'intrazonal'. Every
    explicitly modelled mass inside a selected zone must be accounted for.
    Only the environment aggregate changes; physical R/C and topology remain.
    This numerical transfer does not authenticate the inventory source.
    """
    raw = deepcopy(raw_case)
    zones = {z['id']: z for z in raw['zones']}
    if set(inventories) - set(zones):
        raise ValueError('Internal mass inventory names an unknown physical zone.')
    cases = {key: ZoneInventory.model_validate(value) for key, value in inventories.items()}
    nodes = {}
    for zone in raw['zones']:
        for surface in zone['surfaces']:
            if surface['id'] in nodes:
                raise ValueError('Physical storage identifiers must be globally unique.')
            nodes[surface['id']] = dict(zone_ids={zone['id']},
                scope='ground' if surface['boundary'] == 'ground' else 'exterior',
                capacity=surface['area_m2']*surface['capacity_j_m2k'])
    for part in [*raw.get('partitions', []), *raw.get('internal_masses', [])]:
        if part['id'] in nodes:
            raise ValueError('Physical storage identifiers must be globally unique.')
        same = part['zone_a'] == part['zone_b']
        nodes[part['id']] = dict(zone_ids={part['zone_a'], part['zone_b']},
            scope='intrazonal' if same else 'interzone',
            capacity=part['area_m2']*part['capacity_j_m2k'])
    maps = {}
    for key, case in cases.items():
        zone = zones[key]
        if case.zone_id != key or not math.isclose(case.useful_area_m2, zone['floor_area_m2'], rel_tol=0, abs_tol=1e-8):
            raise ValueError('Source inventory useful area/zone differs from the current role model.')
        separate = {part.node_id for part in case.parts if part.storage_owner == 'separate_nodes'}
        required_inside = {node for node, value in nodes.items()
            if value['scope'] == 'intrazonal' and key in value['zone_ids'] and value['capacity'] > 0}
        if not required_inside <= separate:
            raise ValueError('Every separately modelled intra-zone mass needs an exclusive inventory owner before aggregation.')
        for part in case.parts:
            if part.storage_owner != 'separate_nodes':
                continue
            actual = nodes.get(part.node_id)
            if actual is None or key not in actual['zone_ids'] or part.scope != actual['scope']:
                raise ValueError('Declared mass owner/scope differs from the actual physical storage construction.')
        maps[key] = {node: nodes[node]['capacity'] for node in separate}
    audits = validate_zones(list(cases.values()), represented_nodes_by_zone=maps)
    for key, audit in audits.items():
        zones[key]['air_furniture_capacity_j_m2k'] = audit['environment_areal_capacity_j_m2k']
    return raw, audits


def apply_reference_to_case(raw_case: dict, inventories: dict[str, ZoneInventory | dict]):
    """Adopt an explicit reference decomposition without overriding legal C_R.

    Actual inventories may omit a budget. A conditioned Czech reference may
    not: its two permitted representations both need an exclusive, source-
    defined inventory equalling165kJ per useful m2. This does not establish a
    mandatory nodal representation or authenticate the source declaration.
    """
    zones={z['id']:z for z in raw_case['zones']}
    selected={key:ZoneInventory.model_validate(value) for key,value in inventories.items()}
    for key,value in selected.items():
        if key not in zones:
            raise ValueError('Reference mass inventory names an unknown physical zone.')
        z=zones[key]
        conditioned=not z.get('unconditioned',False) and (z.get('heating_capacity_w',0)>0 or z.get('cooling_capacity_w',0)>0)
        if conditioned and value.selected_reference_budget_kj_m2k!=165.:
            raise ValueError('A conditioned Czech reference inventory must retain the prescribed C_R=165kJ/(m²K); an actual or different budget cannot replace it.')
    return apply_to_case(raw_case,selected)
