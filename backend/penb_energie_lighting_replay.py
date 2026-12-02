"""Source-input-only lighting recalculation of the preserved current LT case."""
import hashlib
import json
from pathlib import Path
import re
import numpy as np
from . import penb_lighting,penb_climate

BASE=Path(__file__).resolve().parents[1]/'validation/penb/energie-lt-current-2026-10-21'
CONTROLS=BASE.parent/'energie-lt-lighting-controls-2026-10-21'


def verified_controls():
    manifest=json.loads((CONTROLS/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        if Path(name).name!=name or hashlib.sha256((CONTROLS/name).read_bytes()).hexdigest()!=expected:
            raise ValueError('Změnil se originální vstup osvětlení Energie.')
    controls={r['Id']:r for r in json.loads((CONTROLS/'control-capture.json').read_text())}
    if controls[199]['CheckState']!=0:raise ValueError('Nenulová pohotovost osvětlení potřebuje vlastní ověřenou vstupní řadu.')
    return controls


def calculate(input_block,label):
    verified_controls()
    name='Demo LT 2026_REFERENCE.txt' if label=='reference' else 'Demo LT 2026.txt'
    file=BASE/'run-001/derived'/name;text=file.read_text()
    preserved=json.loads((BASE/'manifest.json').read_text())['files']
    relative=file.relative_to(BASE).as_posix()
    if hashlib.sha256(file.read_bytes()).hexdigest()!=preserved[relative]:raise ValueError('Změnil se vstupní protokol osvětlení.')
    def value(label):
        matches=re.findall(r'^\s*'+re.escape(label)+r':\s*([-+0-9,.]+)',text,re.M)
        if len(matches)!=1:raise ValueError('Nejednoznačný vstup osvětlení: '+label)
        return float(matches[0].replace(',','.'))
    basis=dict(title='Preserved Energie2026LT lighting input protocol',edition='2026.0LT',sha256=preserved[relative],
        locator='Floor area, daylight percent, pL,MF,Fc,Foc,FL and luminous efficiency; no calculated output used as input')
    p=penb_lighting.Parameters(source_basis=basis,
        specific_power_w_m2_lx=value('Měrný příkon systému osvětlení'),
        light_source_factor=value('Činitel typu světelných zdrojů'),
        maintenance_factor=value('Činitel údržby systému osvětlení'),
        constant_illuminance_factor=value('Činitel konstantní osvětlenosti'),
        occupancy_control_factor=value('Činitel systému řízení osv. soustavy'),
        occupancy_dependency='standard_piecewise',daylight_method='explicit_indoor_lux_shortfall',
        controls_standby_power_w=0,emergency_charging_power_w=0)
    if 'Provoz při dostatečném denním osvětlení: \tosvětlení je vypnuté' not in text:
        raise ValueError('Neověřený odlišný režim provozu za denního světla.')
    header,rows=input_block
    required=header.index('Lighting: required illuminance multiplied by factor for reduced power of area FCA [lx]')
    absence=header.index('Lighting: Absence factor [-]')
    number=lambda x:float(x.replace(',','.'))
    factor=value('Prům. činitel denní osvětlenosti')/100
    c=penb_lighting.Request(parameters=p,floor_area_m2=value('Podlah. plocha (celková vnitřní)'),
        lighting_heat_fraction=1-value('Průměrná účinnost zdrojů světla')/100,
        required_lux_includes_usage_and_area_factor_confirmed=True,
        hours=[penb_lighting.Hour(required_illuminance_lx=number(row[required]),absence_factor=number(row[absence]),
            indoor_daylight_lx=w['illuminance_lx']*factor) for row,w in zip(rows,penb_climate.hourly())])
    result=penb_lighting.calculate(c)
    # Only a propagation of the exported FA precision and printed output unit.
    # 0/.5/.75 are exact declared profile fractions; other source FA values
    # have seven decimal places. This is not a normative acceptance margin.
    limits=[]
    for h,r in zip(c.hours,result['hourly']):
        slope=abs((1-p.occupancy_control_factor)/.2) if h.absence_factor<.2 else 1 if h.absence_factor<.9 else abs(7-10*p.occupancy_control_factor)
        fa_error=0 if h.absence_factor in [0,.5,.75,1] else .5e-7
        limits.append(.0005+r['equivalent_installed_power_w']*p.constant_illuminance_factor*r['whole_hour_daylight_factor']*slope*fa_error)
    return dict(result=result,source_input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        output_precision_limits_wh=np.array(limits),
        scope='Own lighting calculation at exported required-lux/absence input boundaries and original MPO illuminance; blind/daylight geometry not independently validated')
