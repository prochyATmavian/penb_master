"""Extract sound cached component values only; never execute the draft XLS.

This normalizer imports no production solver. The complete example is
explicitly rejected: saved heat/load/part-power values contradict one another.
"""
import hashlib,json
from pathlib import Path
import xlrd

BASE=Path(__file__).resolve().parents[1]/'validation/penb/boiler-2013'


def extract():
    source=json.loads((BASE/'source.json').read_text())
    assert hashlib.sha256((BASE/'original.xls').read_bytes()).hexdigest()==source['sha256']
    b=xlrd.open_workbook(BASE/'original.xls')
    def value(sheet,cell):
        import re
        letters,row=re.fullmatch(r'([A-Z]+)([0-9]+)',cell).groups();col=0
        for char in letters:col=col*26+ord(char)-64
        return b.sheet_by_name(sheet).cell_value(int(row)-1,col-1)
    def v(cell):return value('calculation 5.2',cell)
    basis=dict(title='Public EPB Center draft boiler spreadsheet, component cache only',edition='2013-09-27 draft',sha256=source['sha256'],
        locator='calculation 5.2: N4/N6–N8/N11/N13/N15/N16/N19–N21/N40–N42/N53/N55/N57; calculation 4.: E13/E14; In-output:F7/F12')
    e=dict(source_basis=basis,method='EN-15316-4-1:2017-efficiency-points',boiler_type='non_condensing',
        nominal_output_kw=value('calculation 4.','E13'),intermediate_load_fraction=value('calculation 4.','E14')/value('calculation 4.','E13'),
        fuel_hhv_lhv_ratio=v('N11'),full_efficiency_lhv=v('N4')/100,intermediate_efficiency_lhv=v('N13')/100,
        full_test_water_c=v('N7'),intermediate_test_water_c=v('N16'),full_correction_fraction_per_k=v('N6')/100,
        intermediate_correction_fraction_per_k=v('N15')/100,standby_fuel_input_fraction=v('N19'),standby_test_water_c=v('N21'),
        auxiliary_full_kw=v('N40'),auxiliary_intermediate_kw=v('N41'),auxiliary_standby_kw=v('N42'),
        ambient_unrecoverable_fraction=v('N55'),standby_envelope_fraction=v('N57'),auxiliary_to_water_fraction=v('N53'))
    hours=value('In-output','F7');beta=value('In-output','F12')
    case=dict(equipment=e,source_basis=basis,output_kwh=e['nominal_output_kw']*hours*beta,operating_hours=hours,
        mean_water_c=v('N8'),return_water_c=40,ambient_c=v('N20'))
    expected={
        'full_corrected_efficiency_lhv':dict(cell='E4',value=v('E4')/100),
        'intermediate_corrected_efficiency_lhv':dict(cell='E13',value=v('E13')/100),
        'full_loss_kw':dict(cell='E11',value=v('E11')),
        'standby_loss_kw':dict(cell='E19',value=v('E19')),
        'auxiliary_electricity_kwh':dict(cell='E42 * In-output!F7',value=v('E42')*hours),
        'recoverable_envelope_kwh':dict(cell='E57',value=v('E57'))}
    data=dict(source_url=source['url'],source_sha256=source['sha256'],input=case,expected=expected,
        absolute_tolerance=1e-9,expected_values_from_saved_cache_only=True,full_case_validated=False,
        synthetic_inputs='Q is reconstructed from the saved beta, Pn and hours only to exercise interpolation; return40 is irrelevant for this noncondensing route.',
        rejected_source_values=dict(declared_output_kwh=value('calculation 4.','E8'),saved_intermediate_kw=v('N14'),declared_intermediate_kw=value('calculation 4.','E14')),
        reason=source['reason'],scope='Six sound component quantities only; 2013 draft does not independently validate the complete final 2017 method or Czech PENB.')
    p=BASE/'components.json';p.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    source.update(stage='bounded_component_cache_extracted',components_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
    (BASE/'source.json').write_text(json.dumps(source,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':extract()
