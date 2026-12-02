"""Read public OOXML as data only; preserve cached targets independently.

No macros, Excel execution, proprietary executable or target fitting.
"""
import hashlib
import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'validation/penb/vendor-current-2026-10-21'
NS={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}


def extract():
    path=BASE/'dek-annex7.xlsx';digest=hashlib.sha256(path.read_bytes()).hexdigest()
    with zipfile.ZipFile(path) as archive:
        sheet=ET.fromstring(archive.read('xl/worksheets/sheet1.xml'))
        cells={c.attrib['r']:c for c in sheet.findall('.//m:c',NS)}
        def number(address):
            cell=cells[address]
            if cell.attrib.get('t') in ['s','str','e']:raise ValueError(address)
            return float(cell.find('m:v',NS).text)
        def formula(address):return cells[address].find('m:f',NS).text
        def allocation(row,off=False):
            # Inputs are literal source cells G/H/I/J, not expected outputs.
            own=0. if off else number(f'G{row}')
            previous=number(f'H{row}');available=number(f'I{row}')
            return dict(id=('producer-' if off else 'building-')+str(row),
                generated_mwh=own+previous+available,used_on_producer_mwh=own,
                previously_allocated_mwh=previous,available_before_mwh=available,
                allocated_to_assessed_mwh=number(f'J{row}'))
        case=dict(source_basis=dict(title='DEKSOFT public annex 7 workbook',edition='1.0; decree264/2020 amended222/2024; retrieved2026-10-21',sha256=digest,
            locator='tab. přílohy 7; literal G/H/I/J rows15,23–25,33; generated input derived from literal local/previous/free components'),
            assessed_generation_mwh=number('G15')+number('H15'),assessed_own_use_mwh=number('G15'),assessed_free_mwh=number('H15'),
            buildings=[allocation(n) for n in [23,24,25]],off_building_producers=[allocation(33,True)])
        mapping={'I15':'allocated_from_buildings_mwh','J15':'allocated_from_off_building_mwh',
            'K15':'assessed_total_use_mwh','J26':'allocated_from_buildings_mwh',
            'K26':'buildings_available_after_mwh','J34':'allocated_from_off_building_mwh',
            'K34':'off_building_available_after_mwh','J36':'total_generated_mwh',
            'J37':'total_used_mwh','J38':'total_available_mwh','J41':'balance_error_mwh'}
        targets=[dict(cell=cell,metric=metric,expected=number(cell),formula=formula(cell)) for cell,metric in mapping.items()]
        for n,row in enumerate([23,24,25]):
            targets.append(dict(cell=f'K{row}',metric=f'buildings.{n}.available_after_mwh',expected=number(f'K{row}'),formula=formula(f'K{row}')))
        targets.append(dict(cell='K33',metric='off_building_producers.0.available_after_mwh',expected=number('K33'),formula=formula('K33')))
    for name,obj in [('dek-annex7-input.json',case),('dek-annex7-expected.json',dict(source_sha256=digest,targets=targets,
        expected_kind='Unchanged cached values from public vendor workbook; not outputs of our engine',
        tolerance=dict(absolute_mwh=1e-9,origin='Numerical comparison criterion, not a prescribed legal acceptance tolerance')) )]:
        (BASE/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(source_sha256=digest,comparisons=len(targets),independent_unique_metrics=len(set(t['metric'] for t in targets)))))


if __name__=='__main__':extract()
