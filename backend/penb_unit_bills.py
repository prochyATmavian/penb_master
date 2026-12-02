"""Source-bound documentary alternative for a unit owner, §7a(7).

This prepares a bill bundle, never an energy class or a PENB. The selected
three-year billing window and its currency have an explicit source: fiscal
and billing years are not silently replaced by calendar-year assumptions.
Source authenticity and the case-specific legal determination remain review
tasks; complete interval coverage alone cannot discharge another duty.
"""
import calendar
from datetime import date
from typing import Literal
from pydantic import Field, StrictBool, model_validator
from .models import Model
from .penb_normative import Basis

Carrier=Literal['electricity','gas','heat']
CARRIERS=('electricity','gas','heat')


def anniversary(d,years):
    y=d.year+years
    return date(y,d.month,min(d.day,calendar.monthrange(y,d.month)[1]))


class Invoice(Model):
    id:str=Field(min_length=1,max_length=150)
    unit_id:str=Field(min_length=1,max_length=150)
    carrier:Carrier
    source_basis:Basis
    period_start:date
    period_end_exclusive:date

    @model_validator(mode='after')
    def dates(self):
        if self.period_start>=self.period_end_exclusive:
            raise ValueError('Vyúčtování vyžaduje kladné období [od, do).')
        return self


class Supply(Model):
    carrier:Carrier
    supplied_to_unit:StrictBool
    source_basis:Basis


class Request(Model):
    method:Literal['CZ406-7a7-unit-owner-invoice-bundle-1']
    unit_id:str=Field(min_length=1,max_length=150)
    unit_registration_basis:Basis
    requesting_party_is_unit_owner:Literal[True]
    written_request_basis:Basis
    written_request_delivered_on:date
    request_recipient:Literal['owners_association','building_manager']
    certificate_not_delivered_as_of:date
    non_delivery_basis:Basis
    # An explicit reviewed billing window accommodates non-calendar years.
    # Its source must establish these are the preceding three billing years
    # for this transaction, not simply any three conveniently chosen years.
    three_year_window_start:date
    three_year_window_end_exclusive:date
    preceding_three_years_and_currency_basis:Basis
    supplies:list[Supply]=Field(min_length=3,max_length=3)
    invoices:list[Invoice]=Field(max_length=1000)

    @model_validator(mode='after')
    def coherent(self):
        if anniversary(self.three_year_window_start,3)!=self.three_year_window_end_exclusive:
            raise ValueError('Zdrojové období musí pokrýt tři souvislé roky, nikoli tři libovolné faktury.')
        if self.written_request_delivered_on>self.certificate_not_delivered_as_of:
            raise ValueError('Nepředání průkazu nelze doložit k datu před doručením písemné žádosti.')
        if self.three_year_window_end_exclusive>self.certificate_not_delivered_as_of:
            raise ValueError('Vyúčtování nemůže pokrývat budoucí období.')
        if {x.carrier for x in self.supplies}!=set(CARRIERS):
            raise ValueError('Doložte dodávku nebo nepřítomnost elektřiny, plynu a tepla právě jednou.')
        if len({x.id for x in self.invoices})!=len(self.invoices):
            raise ValueError('Vyúčtování mají duplicitní identifikátory.')
        for bill in self.invoices:
            if bill.unit_id!=self.unit_id:
                raise ValueError('Vyúčtování patří jiné jednotce; společný účet celého domu ji nenahrazuje.')
            if bill.period_end_exclusive>self.certificate_not_delivered_as_of:
                raise ValueError('Vyúčtování obsahuje budoucí interval.')
            if not next(x for x in self.supplies if x.carrier==bill.carrier).supplied_to_unit:
                raise ValueError('Vyúčtování odporuje doložené nepřítomnosti dodávky.')
        return self


def prepare(value):
    r=Request.model_validate(value.model_dump(mode='python') if isinstance(value,Request) else value)
    rows=[];questions=[]
    for supply in r.supplies:
        selected=[x for x in r.invoices if x.carrier==supply.carrier]
        gaps=[];cursor=r.three_year_window_start
        if supply.supplied_to_unit:
            for bill in sorted(selected,key=lambda x:(x.period_start,x.period_end_exclusive,x.id)):
                start=max(bill.period_start,r.three_year_window_start)
                end=min(bill.period_end_exclusive,r.three_year_window_end_exclusive)
                if end<=start:continue
                if start>cursor:gaps.append((cursor,start))
                cursor=max(cursor,end)
            if cursor<r.three_year_window_end_exclusive:
                gaps.append((cursor,r.three_year_window_end_exclusive))
        for start,end in gaps:
            questions.append(dict(field='invoices.'+supply.carrier,
                reason='Doložte vyúčtování pro jednotku '+r.unit_id+' za chybějící interval '+str(start)+' až '+str(end)+' (konec se nezapočítává).'))
        rows.append(dict(carrier=supply.carrier,supplied_to_unit=supply.supplied_to_unit,
            source_basis=supply.source_basis.model_dump(mode='json'),invoice_ids=[x.id for x in selected],
            uncovered_intervals=[dict(start=str(a),end_exclusive=str(b)) for a,b in gaps],
            complete=not gaps))
    return dict(method=r.method,unit_id=r.unit_id,documentary_bundle_complete=not questions,
        source_facts=r.model_dump(mode='json'),coverage=rows,missing_inputs=questions,
        source_locator='406/2000 §7a(3), §7a(7)',
        source_url='https://e-sbirka.gov.cz/sb/2000/406',
        invoice_bundle_is_not_PENB=True,energy_class=None,
        unit_owner_advertising_class_relief='conditional_on_7a7_source_facts_and_complete_bundle',
        intermediary_obligations_not_waived=True,whole_building_obligations_unchanged=True,
        source_window_currency_authenticated=False,source_facts_authenticated=False,
        energy_calculation_performed=False,case_specific_legal_determination=False,can_issue=False)
