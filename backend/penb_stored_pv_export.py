"""Actual PV export after the already calculated battery/water subsystem.

No alternative physical PV calculation is run here. ISO52000 Eq20 is applied
to the FINAL external port, never to pre-battery or pre-heater surplus.
"""
from copy import deepcopy
import csv
import gzip
import math
from .penb_normative import CZ_NREN
from .penb_pv_export import SOURCE_REVIEW
from .penb_pv_export_project import net_annual_service_book

METHOD='CZ264-final-PV-export-after-electrical-and-thermal-storage-v1'


def apply(result, configuration, *, reference=False):
    evidence=configuration.pv.stored_export_evidence
    if evidence is None or reference:
        return result
    if result.get('CHP_PV_composition') is not None:
        # The CHP record owns its own credit. This adds only the separately
        # identified PV remainder; CHP export is never credited twice.
        pass
    elif result.get('photovoltaic_grid_export') is not None:
        raise ValueError('Stejný fyzický export již má zápočet jiné větve.')
    if result.get('stored_photovoltaic_grid_export') is not None:
        raise ValueError('Zápočet exportu akumulace se smí použít právě jednou.')
    if CZ_NREN['onsite_solar']!=0. or CZ_NREN['electricity']!=2.1:
        raise ValueError('Změněné české faktory vyžadují nový přezkum exportu.')
    rows=result.get('hourly')
    if not isinstance(rows,list) or len(rows)!=8760:
        raise ValueError('Export akumulace potřebuje aktuálních 8760 fyzických hodin.')
    physical=[]
    for i,h in enumerate(rows):
        if h.get('hour_of_year')!=i+1:
            raise ValueError('Čas exportu nesouhlasí se současným výpočtem.')
        value=h.get('export_kwh')
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
            raise ValueError('Chybí nezáporný konečný export za oběma zásobami.')
        physical.append(value)
    out=deepcopy(result)
    credits=[v*2.1 for v in physical]
    before=[h['nonrenewable_primary_kwh']for h in rows]
    for h,credit in zip(out['hourly'],credits):
        h['nonrenewable_primary_kwh']-=credit
        h['stored_PV_grid_export_credit_kwh']=credit
    from .penb_hourly import MONTH_HOURS
    start=0
    for m,count in zip(out['monthly'],MONTH_HOURS):
        m['nonrenewable_primary_kwh']-=math.fsum(credits[start:start+count])
        start+=count
    total=math.fsum(credits)
    out['annual_nonrenewable_primary_kwh']=math.fsum(h['nonrenewable_primary_kwh']for h in out['hourly'])
    out['export_credit_kwh']+=total
    out['net_primary_carrier_end_uses_kwh']=net_annual_service_book(
        out['primary_carrier_end_uses_kwh'],out['annual_nonrenewable_primary_kwh'])
    out['stored_photovoltaic_grid_export']=dict(method=METHOD,
        evidence=evidence.model_dump(mode='json'),physical_export_kwh=physical,
        credit_kwh=credits,annual_credit_kwh=total,
        before_primary_kwh=before,source_review=SOURCE_REVIEW,
        physical_flow_stage='after_all_electrical_and_thermal_storage',
        producer='PV_only_separate_from_CHP_export',
        delivered_energy_and_gross_service_book_unchanged=True,
        export_is_not_negative_delivered_electricity=True,
        export_step_A=0.,export_step_B=2.1,k_exp=1.,whole_PENB_accepted=False)
    out['iso52000_accounting_audit']=dict(out.get('iso52000_accounting_audit',{}),
        stored_PV_export_method=METHOD,actual_grid_export_after_storage=True,
        stored_PV_export_credit_kwh=total)
    return out


def validate_output(result, *, hourly_archive=None):
    record=result.get('stored_photovoltaic_grid_export')
    if not isinstance(record,dict):return False
    from .penb_pv_export import GridExportEvidence
    GridExportEvidence.model_validate(record['evidence'])
    rows=result.get('hourly')
    if rows is None:
        # Both PDF writers receive a compact result. The solver writes its
        # independent hourly ledger alongside the report before rendering.
        if hourly_archive is None:
            raise ValueError('K ověření přetoků chybí hodinové výsledky soustav.')
        with gzip.open(hourly_archive,'rt',encoding='utf-8',newline='') as stream:
            rows=[dict(hour_of_year=int(row['hour_of_year']),
                       export_kwh=float(row['export_kwh']),
                       stored_PV_grid_export_credit_kwh=float(row['stored_PV_grid_export_credit_kwh']),
                       nonrenewable_primary_kwh=float(row['nonrenewable_primary_kwh']))
                  for row in csv.DictReader(stream)]
    if len(rows)!=8760 or any(row['hour_of_year']!=i for i,row in enumerate(rows,1)):
        raise ValueError('Pro zápočet přetoků musí být doloženo všech 8760 hodin ve správném pořadí.')
    exports=[h['export_kwh'] for h in rows]
    if exports!=record['physical_export_kwh']:
        raise ValueError('Změněný fyzický export po akumulaci.')
    credits=[e*2.1 for e in exports]
    if credits!=record['credit_kwh'] or not math.isclose(math.fsum(credits),record['annual_credit_kwh'],abs_tol=1e-8):
        raise ValueError('Změněný zdrojový zápočet exportu po akumulaci.')
    for h,before,credit in zip(rows,record['before_primary_kwh'],credits,strict=True):
        if h['stored_PV_grid_export_credit_kwh']!=credit or not math.isclose(h['nonrenewable_primary_kwh'],before-credit,abs_tol=1e-9):
            raise ValueError('Export neodpovídá současnému hodinovému výsledku.')
    return True
