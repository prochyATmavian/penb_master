"""Audit declared-performance systems on the same hourly load boundary.

Native thermal loads are an EXPLICIT conditional boundary for this component
check, never evidence of an independent whole-building thermal calculation.
Own-load ledger is separately generated from our independently solved loads.
DHW pipe length is an equivalent diagnostic, not reference physical geometry.
"""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_normative,penb_profiles,penb_czech
from scripts.validate_public_penb_native import read_export,series,comparison,dump,lighting_component


def declared_ledger(heat_w,*,reference=False):
    if len(heat_w)!=8760 or any(not math.isfinite(x) for x in heat_w):raise ValueError('Complete finite thermal year required')
    useful=58*1000*4180*50/3600/8760
    # Recorded actual UI values, with its TWO decimal loss-rate resolution.
    loss=(2*150 if reference else 2*1409.08)/24
    dhw_out=useful+loss
    result=dict(heat_em_w=[],heat_gen_out_w=[],backup_h_out_w=[],hp_h_out_w=[],
        backup_h_in_w=[],hp_h_in_w=[],backup_w_out_w=[],hp_w_out_w=[],
        backup_w_in_w=[],hp_w_in_w=[],dhw_out_w=[],dhw_including_source_heat_w=[])
    for q in heat_w:
        emitted=penb_normative.system_delivery(max(0,q),1,1,.88 if reference else .83)
        output=penb_normative.system_delivery(max(0,q),1,.9 if reference else .92,.88 if reference else .83)
        # A prescribed seasonal coverage replay; no claim of an independent
        # temperature-dependent HP dispatch or shared-device time budget.
        h_backup=output*.06;h_hp=output*.94;w_backup=dhw_out*.06;w_hp=dhw_out*.94
        values=dict(heat_em_w=emitted,heat_gen_out_w=output,backup_h_out_w=h_backup,hp_h_out_w=h_hp,
            backup_h_in_w=penb_normative.system_delivery(h_backup,.92 if reference else .95,1,1),
            hp_h_in_w=penb_normative.system_delivery(h_hp,.92 if reference else 4.2,1,1),
            backup_w_out_w=w_backup,hp_w_out_w=w_hp,
            backup_w_in_w=penb_normative.system_delivery(w_backup,.88 if reference else .95,1,1),
            hp_w_in_w=penb_normative.system_delivery(w_hp,.88 if reference else 2.9,1,1),
            dhw_out_w=dhw_out,
            dhw_including_source_heat_w=dhw_out+w_backup*(1/(.88 if reference else .95)-1)+(w_hp*(1/.88-1) if reference else 0))
        for k,v in values.items():result[k].append(v)
    return result


def run(actual,reference,own,output):
    output.mkdir(parents=True,exist_ok=False)
    report=dict(schema='declared-systems-conditional-boundary-1',cases={},
        full_hourly_thermal_validation=False,physical_dhw_reference_proven=False,
        full_en15316_equipment_method_accepted=False,missing_auxiliary_is_not_physical_zero=True,
        complete_unsigned_penb=False,can_issue=False)
    annual_ledgers={}
    for label,path in [('actual',actual),('reference',reference)]:
        data=read_export(path);ref=label=='reference'
        load=series(data,'Z1','Phi_HC_ld_un_ztc_t','W')
        calc=declared_ledger(load,reference=ref)
        mapping=[('Z1','Q_H_em','heat_em_w'),('Z1','Q_H_dis+st','heat_gen_out_w'),
            ('K1','Q_H_sys_Z1','backup_h_out_w'),('TČ2','Q_H_sys_Z1','hp_h_out_w'),
            ('K1','Q_H_gen','backup_h_in_w'),('TČ2','Q_H_gen','hp_h_in_w'),
            ('K1','Q_W_sys_1','backup_w_out_w'),('TČ2','Q_W_sys_1','hp_w_out_w'),
            ('K1','Q_W_gen','backup_w_in_w'),('TČ2','Q_W_gen','hp_w_in_w'),
            ('TVsys1','Qw_TVsys_nd','dhw_out_w'),('TVsys1','Qw_TVsys','dhw_including_source_heat_w')]
        checks=[comparison(sheet+'.'+field,calc[key],series(data,sheet,field,'W'),'W',1e-7) for sheet,field,key in mapping]
        basis=penb_normative.Basis(title='Explicit current native lighting input contract',edition='2026-10-23',
            sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),locator='LED actual controls and current national reference separately')
        light=lighting_component(penb_profiles.expand('Obyt2'),basis,reference=ref)
        checks.append(comparison('lighting',[h['total_wh'] for h in light['hourly']],series(data,'Z1-L1','Qel_item','W'),'W',1e-7))
        report['cases'][label]=dict(native_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            thermal_load_source='Native export as conditional COMPONENT input; does not validate thermal calculation',
            checks=checks,passed=sum(c['passed'] for c in checks),total=len(checks),
            heating_need_kwh=math.fsum(max(0,q) for q in load)/1000,
            limitation='Seasonal performance and prescribed shares; no detailed HP cycling/map validation or unknown auxiliaries')
        if ref:
            # Explicit forensic alternative derived from the RECORDED actual
            # FOc=.95, not a fitted free parameter. Preserve legal FOc,R=1.
            inherited=lighting_component(penb_profiles.expand('Obyt2'),basis,reference=True,reference_occupancy_control=.95)
            report['reference_lighting_diagnostic']=dict(
                legal_reference_occupancy_control=1.,recorded_actual_occupancy_control=.95,
                legal_locator='264/2020 consolidated222/2024 Annex1 Table1 F_OC,R=1',
                primary_legal_url='https://e-sbirka.gov.cz/sb/2020/264',
                comparison=comparison('reference retaining recorded actual FOc',
                    [h['total_wh'] for h in inherited['hourly']],series(data,'Z1-L1','Qel_item','W'),'W',1e-7),
                legal_choice_lighting_kwh=light['total_kwh'],
                diagnostic_inherited_choice_kwh=inherited['total_kwh'],
                legal_reference_default_changed=False,
                vendor_error_independently_proven=False,
                resolution='Verify native reference FOc and related controls explicitly; retain both variants, do not fit our default to the vendor annual result.')
        annual_ledgers[label]={k:math.fsum(v)/1000 for k,v in calc.items()}
    own_result=json.loads(gzip.decompress(own.read_bytes()))
    calc=declared_ledger([h['zones']['Z1']['power_w'] for h in own_result['hourly']])
    annual_ledgers['own_independent_thermal_actual']={k:math.fsum(v)/1000 for k,v in calc.items()}
    report['annual_component_ledgers_kwh']=annual_ledgers
    report['own_thermal_input_result_sha256']=hashlib.sha256(own.read_bytes()).hexdigest()
    report['source_code_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    dump(output/'verification.json',report)
    for name,value in report['cases'].items():print(name,value['passed'],value['total'],[(c['id'],c['maximum_absolute_difference']) for c in value['checks'] if not c['passed']])
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['actual','reference','own','output']:p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();run(a.actual,a.reference,a.own,a.output)
