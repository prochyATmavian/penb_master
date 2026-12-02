"""Report the actual zoning choice instead of inventing a national approval.

ISO52016 6.4.7 permits a choice; informative B.7 supplies the uncoupled
default. D.2 requires the partitioning and interzone inputs in the report.
A non-default calculation therefore needs its own recorded justification.
The report records operands and missing evidence, never accepts a client
boolean or infers a Czech national choice from a vendor's result.
"""
import hashlib
from .penb_normative import Basis

SOURCE='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210'


def prepare(case,choice_basis=None):
    method=case.partition_coupling
    basis=Basis.model_validate(choice_basis).model_dump(mode='json') if choice_basis is not None else None
    normative=method in ('uncoupled_iso52016','annex_d_previous_surface')
    default=method=='uncoupled_iso52016'
    return dict(method='iso52016-zone-method-input-report-1',selected_method=method,
        selected_default_B7=default,
        B7_is_informative_default_not_a_statutory_prohibition=True,
        coupled_choice_is_not_automatically_Czech_national_default=not default,
        choice_basis=basis,
        choice_documentation_complete=normative and (default or basis is not None),
        missing_evidence=[] if normative and (default or basis is not None) else
            ['Doklad a zdůvodnění volby propojených zón podle6.4.7 a přílohyD; případná závazná národní volba má přednost.'] if normative else
            ['Zvolená fyzikální výzkumná metoda nenahrazuje zdrojově popsanou volbu ISO52016.'],
        source_url=SOURCE,source_locator='ČSN EN ISO52016-1:2019+Opr1:2023 §6.4.7, B.7, D.1/D.2/D.4; ČSN730331-1:2020 D.1',
        zones=[dict(id=z.id,name=z.name,floor_area_m2=z.floor_area_m2,
            unconditioned=z.unconditioned,source_basis=z.source_basis.model_dump(mode='json')) for z in case.zones],
        partitions=[p.model_dump(mode='json') for p in case.partitions],
        directed_airflow=case.directed_airflow.model_dump(mode='json') if case.directed_airflow is not None else None,
        surface_iteration=case.surface_boundary_iteration.model_dump(mode='json') if case.surface_boundary_iteration is not None else None,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        source_authenticity_verified=False,independent_method_validation_complete=False,
        whole_PENB_accepted=False,can_issue=False)
