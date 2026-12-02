"""Prevent accepting an incomplete or differently occupied native run."""
import csv
import pytest
from scripts.validate_penb_gain_three_way import energie,number


def sample(path,*,reference=True,people='2,5',duplicate=False):
    columns=['Hour','Temperature: heating [°C]','Internal gains: people [W/m2]',
        'Internal gains: appliances [W/m2]','Hot water: water volume [m3/h]',
        'Natural ventilation: air change rate in naturally ventilated part of zone [1/h]',
        'Forced ventilation: supply air flow [m3/h]','Forced ventilation: exhaust air flow [m3/h]']
    with path.open('w',encoding='cp1250',newline='') as stream:
        writer=csv.writer(stream,delimiter=';');writer.writerow(columns)
        for h in range(1,8761):writer.writerow([h,'20',people,'0','0,001','0','0','0'])
        for power in ['123,456','789,012'][:2 if reference else 1]:
            writer.writerow(['Hour','Energy need for heating [Wh]'])
            for h in range(1,8761):writer.writerow([1 if duplicate and h==2 else h,power])
    return path


def test_two_annual_sections_are_separate_and_decimal_units_retained(tmp_path):
    rows,audit=energie(sample(tmp_path/'native.csv'))
    assert audit['annual_input_hours_verified']==8760
    assert number(rows['actual'][0]['Energy need for heating [Wh]'])==123.456
    assert number(rows['reference'][-1]['Energy need for heating [Wh]'])==789.012
    with pytest.raises(ValueError):number('')


@pytest.mark.parametrize('change',[{'reference':False},{'people':'2,4'},{'duplicate':True}])
def test_native_control_cannot_pass_missing_reference_changed_gains_or_hours(tmp_path,change):
    with pytest.raises(ValueError):energie(sample(tmp_path/'native.csv',**change))
