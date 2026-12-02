"""Read the untouched original ISO insert, including its December warm-up.

Requires the existing .venv-penb environment with xlrd; runs no spreadsheet
formulas or macros. Does not overwrite original input or target fixtures.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import xlrd

ROOT=Path(__file__).resolve().parents[1]


def run(output):
    source=ROOT/'validation/penb/iso52016-climate-table26-2026-10-22.json'
    review=json.loads(source.read_text())
    climate=ROOT/'validation/penb/iso52016-2017/ISO_52016_1_BESTEST_ClimData_2016.08.24.xls'
    if hashlib.sha256(climate.read_bytes()).hexdigest()!=review['climate_sha256']:
        raise ValueError('Original ISO electronic climate changed')
    sheet=xlrd.open_workbook(climate).sheet_by_index(0)
    original=[sheet.row_values(i) for i in range(5,9509)]
    if len(original)!=9504 or original[:744]!=original[-744:]:
        # Hour/week columns differ; compare actual weather and month only.
        if any(a[1]!=b[1] or a[5:]!=b[5:] for a,b in zip(original[:744],original[-744:])):
            raise ValueError('Initial December climate differs from the final month')
    annual=original[744:];checks=[]
    for m in range(1,13):
        rows=[r for r in annual if r[1]==m]
        values={'temperature_c':math.fsum(r[5] for r in rows)/len(rows)}
        expected={'temperature_c':review['month_temperature_c'][m-1]}
        for plane,column,published in zip(review['solar_planes'],[6,7,8,9,13],review['monthly_total_irradiation_kwh_m2'][m-1]):
            values[plane]=math.fsum(r[column] for r in rows)/1000;expected[plane]=published
        for key,value in values.items():
            checks.append(dict(month=m,metric=key,calculated=value,published=expected[key],
                delta=value-expected[key],within_printed_precision=abs(value-expected[key])<.05))
    result=dict(method='Original ISO hourly insert versus current printed table26a',
        hours=8760,warmup_hours=744,checks=checks,matching=sum(r['within_printed_precision'] for r in checks),
        source_review_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        original_climate_sha256=review['climate_sha256'],climate_values_modified=False,
        historical_method_used=False,printed_precision_is_solver_acceptance=False,can_issue=False)
    output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists():raise ValueError('Use a fresh destination for evidence')
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='checks'}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    run(p.parse_args().output.resolve())
