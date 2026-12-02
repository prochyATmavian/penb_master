"""Read EPB cached component values without evaluating formulas or macros.

The workbook contains clear output-link/unit/time-scaling errors. Keep the
original unchanged, compare only identified component cells, reject a claim
that the whole draft validates the final 2017 national calculation.
"""
import hashlib,json
from pathlib import Path
import openpyxl

BASE=Path(__file__).resolve().parents[1]/'validation/penb/distribution-2014'


def extract():
    metadata=json.loads((BASE/'source.json').read_text());p=BASE/'original.xlsm'
    assert hashlib.sha256(p.read_bytes()).hexdigest()==metadata['sha256']
    w=openpyxl.load_workbook(p,data_only=True,read_only=True)
    def v(sheet,cell):return w[sheet][cell].value
    def i(cell):return v('Method_input',cell)
    def s(cell):return v('Simplified_input_correlation',cell)
    def c(cell):return v('Method_calculation',cell)
    basis=dict(title='Public EPB distribution draft: saved component cache',edition='2014-02-07 draft',sha256=metadata['sha256'],
        locator='Method_input D6/D7/D8/D15/D16/D20/D52; Simplified_input_correlation D12/D31/D47–D50; Method_calculation D5/D8/D18–D20/D23/D29–D38')
    # D30 is calculated from the cooling design inputs; preserve its actual
    # numerical operating/design flow ratio for this component comparison,
    # without pretending it is a coherent heating design example.
    pump=dict(source_basis=basis,design_flow_m3_h=c('D30'),design_pressure_kpa=c('D29'),
        design_electric_kw=c('D32')*s('D47'),control_c1=s('D49'),control_c2=s('D50'),
        hydraulic_correction=s('D39'),to_water_fraction=.75,to_room_fraction=.25,room_zone_id='room')
    circuit=dict(method='water-heating-distribution-explicit-1',id='draft-component',source_basis=basis,
        served_zone_ids=['room'],pipes=[dict(id='base',length_m=s('D31'),linear_transmittance_w_mk=s('D12'),
            ambient_zone_id='room',recoverable_fraction=c('D18'))],pump=pump,
        water_capacity_kwh_m3k=i('D52'),operation_mode='declared_schedule',operating_hours=i('D20'),
        emitter_supply_c=i('D6'),emitter_return_c=i('D7'))
    keys=dict(mean_water_c='D5',pipe_loss_kwh='D8',emitter_input_kwh='D20',emitter_plus_pipe_kwh='D23',
        load_fraction='D34',hydraulic_kwh='D35',auxiliary_electricity_kwh='D36',
        recoverable_auxiliary_kwh='D37',auxiliary_to_water_kwh='D38')
    expected={key:dict(cell='Method_calculation!'+cell,value=c(cell)) for key,cell in keys.items()}
    fixture=dict(source_url=metadata['url'],source_sha256=metadata['sha256'],
        input=dict(circuit=circuit,emitter_input_kwh=c('D20'),zone_air_c={'room':i('D16')}),expected=expected,
        pipe_recovery=dict(cell='Method_calculation!D19',value=c('D19')),absolute_tolerance=1e-9,
        expected_values_from_saved_cache_only=True,full_case_validated=False,
        synthetic_inputs='Pump electrical design power is reconstructed from saved hydraulic design power and saved expenditure factor; no product claim or adoption of final-standard pump defaults.',
        rejected_source_values=dict(output_auxiliary_kwh=v('Method_output','D24'),actual_auxiliary_kwh=c('D36'),
            output_recovered_heat_kwh=v('Method_output','D20'),heating_design_delta_k=i('D38'),
            used_cooling_design_delta_k=i('D39'),stub_specific_heat_kwh_kgk=i('D53')),
        reason='Celý návrhový příklad není přijat, protože výstupy chybně odkazují na tlakovou ztrátu, návrhový průtok používá chladicí rozdíl teplot, tepelná kapacita vody pro TV má chybnou jednotku a časové součiny nejsou obecně konzistentní.',
        scope='Nine saved component quantities plus pipe recovery only; one-hour operating example, no final EN15316-3 or Czech national acceptance.')
    out=BASE/'components.json';out.write_text(json.dumps(fixture,ensure_ascii=False,indent=2)+'\n')
    metadata.update(components_sha256=hashlib.sha256(out.read_bytes()).hexdigest(),stage='bounded_component_cache_extracted')
    (BASE/'source.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':extract()
