"""Detailed M7 comparison of separately calculated technology cases.

Like the detailed ENERGETIKA route, this consumes the actual case books;
it never approximates a technology replacement by scaling its old energy.
Supplied case provenance is retained, not authenticated by a cost operator.
"""
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_alternative_models import Economics,Family
from . import penb_alternative_cashflow as cash,penb_measures,penb_economics15459

METHOD='separately-calculated-technology-case-comparison-v1'


class Case(Model):
    id:str=Field(min_length=1,max_length=100)
    role:Literal['original','post_steps_1_3','alternative','replacement']
    source_basis:Basis
    configuration_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    physical_input_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    nonrenewable_primary_kwh:float=Field(strict=True,ge=-1e14,le=1e14,allow_inf_nan=False)
    physical_book:cash.PhysicalBook


class Request(Model):
    id:str=Field(min_length=1,max_length=100)
    purpose:Literal['variant_comparison','PENB_H']
    family:Family
    technical_basis:Basis
    before:Case
    after:Case
    replacement:Case|None=None
    economics:Economics
    global_cost:penb_economics15459.Comparison|None=None

    @model_validator(mode='after')
    def roles(self):
        if self.before.role not in ('original','post_steps_1_3') or self.after.role!='alternative':
            raise ValueError('Porovnání potřebuje výchozí stav a samostatný alternativní stav.')
        if self.purpose=='PENB_H' and self.before.role!='post_steps_1_3':
            raise ValueError('Část H vyžaduje výchozí stav po doporučených opatřeních 1–3.')
        if (self.family=='district_heat')!=(self.replacement is not None):
            raise ValueError('SZTE vyžaduje samostatně vypočtený nealternativní náhradní zdroj.')
        if self.replacement is not None and (self.replacement.role!='replacement'
                or self.economics.district_comparison_design_ref is None):
            raise ValueError('Náhradní případ SZTE vyžaduje vlastní roli a doložený návrh.')
        cases=[self.before,self.after]+([self.replacement]if self.replacement else [])
        if len({c.id for c in cases})!=len(cases):
            raise ValueError('Porovnávané případy potřebují odlišná ID.')
        boundary=(self.before.physical_book.ownership_id,self.before.physical_book.scope,
                  self.before.physical_book.other_load_profile_kwh)
        if any((c.physical_book.ownership_id,c.physical_book.scope,c.physical_book.other_load_profile_kwh)
               !=boundary for c in cases):
            raise ValueError('Varianty musejí sdílet doloženou hranici a stejnou ostatní spotřebu.')
        return self


def calculate(request):
    r=Request.model_validate(cash._validation_data(request))
    # Cost the replacement against SZTE; the environmental comparison still
    # uses the actual baseline after steps1–3, never the replacement's primary.
    cost_before=r.replacement or r.before
    costs=cash.compare(cost_before.physical_book,r.after.physical_book,r.economics)
    saving=costs['annual_saving_czk']*(-1 if r.family=='district_heat'else 1)
    inputs=penb_measures.Alternative(id=r.id,system=r.family,technically_feasible=True,
        technical_basis=r.technical_basis,
        economics=penb_measures.EconomicComparison(
            comparison='non_alternative_replacement'if r.family=='district_heat'else'alternative_investment',
            investment_czk=r.economics.investment_czk,annual_saving_czk=saving,
            lifetime_years=r.economics.lifetime_years,basis=r.economics.source_basis),
        before_nonrenewable_primary_kwh=r.before.nonrenewable_primary_kwh,
        after_nonrenewable_primary_kwh=r.after.nonrenewable_primary_kwh,
        energy_calculation_basis=r.after.source_basis)
    return dict(method=METHOD,purpose=r.purpose,input_sha256=cash.digest(r),
        cases={label:dict(id=c.id,role=c.role,source_basis=c.source_basis.model_dump(mode='json'),
            configuration_sha256=c.configuration_sha256,physical_input_sha256=c.physical_input_sha256,
            physical_book_sha256=cash.digest(c.physical_book))
            for label,c in [('before',r.before),('after',r.after),('replacement',r.replacement)]if c is not None},
        cashflow=costs,derived_assessment=penb_measures.calculate(inputs),
        alternative_input=inputs.model_dump(mode='json'),
        global_cost=(penb_economics15459.compare_cases(r.global_cost)if r.global_cost else None),
        global_cost_energy_case_binding_verified=False,
        technology_independent_cost_boundary=True,case_energy_recalculated=False,
        case_sources_authenticated=False,energy_methods_accepted=False,
        complete_H_requires_all_four_families=True,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,input_schema=Request.model_json_schema(),
        endpoint='/api/penb/variants/compare',
        sources=['Vyhláška264/2020 §7 ve znění222/2024','ČSN EN15459-1:2018'],
        source_case_method_review_separate=True,technology_permutations_not_enumerated=True,
        complete_H_requires_all_four_families=True,can_issue=False)
