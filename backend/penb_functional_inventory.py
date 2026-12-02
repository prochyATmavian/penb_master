"""Fixed-scope implementation ledger, distinct from case/norm acceptance.

This reads developer-owned evidence and never grants calculation acceptance
from a client flag, file existence, test count, or commercial classification.
"""
import hashlib
import json
from pathlib import Path
from typing import Literal
from pydantic import Field, HttpUrl, model_validator
from .models import Model

ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/'docs/penb-functional-inventory.json'
AREAS=('structured_inputs','geometry','constructions','climate_profiles','hourly_thermal',
    'interzone_mass','ground','references','window_optics','shading','control_temperature',
    'heating_sources','distribution_emission','dhw_storage','ventilation','cooling_humidity',
    'lighting','pv','solar_thermal','energy_classification','alternatives','document_export','monthly')


class Leaf(Model):
    id: str = Field(min_length=3)
    area: str
    title: str = Field(min_length=5)
    applicability: str = Field(min_length=5)
    legal_or_standard_clause: str = Field(min_length=5)
    edition_and_correction: str = Field(min_length=3)
    Czech_selection: str = Field(min_length=5)
    input_schema: str = Field(min_length=3)
    output_schema: str = Field(min_length=3)
    implementation_location: list[str] = Field(min_length=1)
    integration_location: list[str] = Field(min_length=1)
    source_evidence: list[str]
    external_references: list[HttpUrl] = Field(default_factory=list)
    accepted_special_envelope_scope: dict[str, str] | None = None
    vacancy_handoff_status: str | None = None
    remaining_work: list[str]
    work_kind: Literal['none_for_declared_scope','existing_variant_audit','missing_integration',
        'missing_algorithm','unresolved_interpretation','independent_validation','missing_source_interface',
        'optional_extension']
    scope_decision_evidence: str | None = Field(default=None,exclude_if=lambda value:value is None)
    implementation_complete: bool
    independent_validation_complete: bool

    @model_validator(mode='after')
    def scope_and_state(self):
        if self.area not in AREAS or not self.id.startswith(self.area+'.'):
            raise ValueError('Funkce musí patřit do zachované oblasti; přejmenování nesmí zmenšit rozsah.')
        if self.implementation_complete != (self.work_kind=='none_for_declared_scope'):
            raise ValueError('Nedokončená metoda se nesmí označit za implementovanou změnou jediného příznaku.')
        if self.work_kind!='none_for_declared_scope' and not self.remaining_work:
            raise ValueError('Nedokončená metoda vyžaduje konkrétní zbývající práci.')
        return self


def _source_file(relative):
    p=(ROOT/relative).resolve()
    if not p.is_relative_to(ROOT) or not p.is_file():
        raise ValueError('Evidence implementace odkazuje mimo zdrojový projekt nebo na chybějící soubor: '+relative)
    return p


def inspect(manifest=None):
    data=json.loads(PATH.read_text()) if manifest is None else manifest
    if [x['id'] for x in data['retained_areas']]!=list(AREAS):
        raise ValueError('Původních23oblastí a jejich pořadí musí zůstat zachované.')
    leaves=[Leaf.model_validate(x) for x in data['leaves']]
    if len({x.id for x in leaves})!=len(leaves) or {x.area for x in leaves}!=set(AREAS):
        raise ValueError('Konkrétní funkce musejí mít jedinečnéID a pokrývat všech23oblastí.')
    files={name:hashlib.sha256(_source_file(name).read_bytes()).hexdigest()
        for row in leaves for name in row.implementation_location+row.integration_location+row.source_evidence}
    optional=[row for row in leaves if row.work_kind=='optional_extension']
    for row in optional:
        if not row.scope_decision_evidence:
            raise ValueError('Volitelné rozšíření vyžaduje doložené rozhodnutí o rozsahu.')
        decision=json.loads(_source_file(row.scope_decision_evidence).read_text())
        if (decision.get('leaf_id')!=row.id or decision.get('required_for_current_scope') is not False
                or decision.get('decision_source')!='explicit_user_instruction'
                or not decision.get('user_instruction')):
            raise ValueError('Rozhodnutí nevyřazuje tuto funkci z povinného rozsahu.')
        files[row.scope_decision_evidence]=hashlib.sha256(_source_file(row.scope_decision_evidence).read_bytes()).hexdigest()
    pending=[row.model_dump(mode='json') for row in leaves
        if not row.implementation_complete and row.work_kind!='optional_extension']
    # An independent verification campaign belongs to phase B. Treating its
    # absent acceptance as a missing algorithm in phase A makes B depend on
    # its own completion. Preserve the item and every acceptance gate; only
    # the implementation entry condition is separated from verification.
    pending_implementation=[row for row in pending if row['work_kind']!='independent_validation']
    pending_validation=[row for row in pending if row['work_kind']=='independent_validation']
    scope_review=bool(data['scope_audit_complete'])
    implementation_complete=scope_review and not pending_implementation and bool(data['implementation_complete'])
    return dict(version=data['version'],retained_area_count=len(AREAS),leaf_function_count=len(leaves),
        required_leaf_function_count=len(leaves)-len(optional),
        optional_extensions=[row.model_dump(mode='json') for row in optional],
        scope_audit_complete=scope_review,
        declared_implemented_leaf_count=sum(x.implementation_complete for x in leaves),
        declared_implementation_is_not_normative_acceptance=True,
        percentage_not_inferred_from_headings=True,
        source_file_sha256=files,
        leaves=[row.model_dump(mode='json') for row in leaves],remaining_functions=pending,
        remaining_implementation_functions=pending_implementation,
        remaining_independent_validation=pending_validation,
        validation_completion_is_not_phase_B_entry_condition=True,
        implementation_complete=implementation_complete,
        can_begin_full_flow_test_campaign=implementation_complete,
        independent_normative_validation_complete=False,
        current_phase='A_functionality_before_whole_building_tests',
        only_deferred='Authenticated ENEX portal submission',
        whole_PENB_accepted=False,can_issue=False)


def summary():
    result=inspect()
    return {k:result[k] for k in ['version','retained_area_count','leaf_function_count','required_leaf_function_count',
        'scope_audit_complete','declared_implemented_leaf_count','implementation_complete',
        'can_begin_full_flow_test_campaign','independent_normative_validation_complete',
        'current_phase','whole_PENB_accepted','can_issue']}
