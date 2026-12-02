"""Read-only elimination of massless I-class wall nodes, not a calibration.

Use actual exported Ta, Tr and load to audit the air equation. The coefficient
inferred for a vendor remains a diagnostic observation, never a normative input.
The first 744 h are retained but excluded from the inference to eliminate the
arbitrary reconstructed internal initial state; annual comparisons retain all h.
"""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from openpyxl import load_workbook
sys.path.insert(0,str(Path(__file__).resolve().parent))
from compare_energie_lt_controlled_run import blocks, values


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def audit(z, ta, tr, q, gains, te):
    surfaces = z['surfaces']
    assert all(s['mass_class'] == 'I' and s['boundary'] == 'outdoors'
               and s['kind'] == 'opaque' and s['solar_absorptance'] == 0
               and s['nodal_conductance'] is None for s in surfaces)
    assert z['internal_convective_fraction'] == z['heating_convective_fraction']
    a = np.array([s['area_m2'] for s in surfaces])
    hci = np.array([s['hci_w_m2k'] for s in surfaces])
    hri = np.array([s['hri_w_m2k'] for s in surfaces])
    he = np.array([s['hce_w_m2k']+s['hre_w_m2k'] for s in surfaces])
    # Four massless nodes in series plus the external film: exact elimination.
    g = 1/np.array([s['resistance_m2k_w']+1/h for s,h in zip(surfaces, he)])
    sky = np.array([s['sky_view']*s['hre_w_m2k']/h*z['sky_temperature_difference_k']
                    for s,h in zip(surfaces, he)])
    cd = np.array([s['capacity_j_m2k']/3600 for s in surfaces])
    conv = z['internal_convective_fraction']
    ti = np.full(len(a), 20.)
    qconv, tr_error = [], []
    for n in range(8760):
        ti = (cd*ti+g*(te[n]-sky)+hci*ta[n]+hri*tr[n]
              +(1-conv)*(gains[n]+q[n])/a.sum())/(cd+g+hci+hri)
        qconv.append(float(np.sum(a*hci*(ti-ta[n]))))
        tr_error.append(float(np.sum(a*ti)/a.sum()-tr[n]))
    ca = z['floor_area_m2']*z['air_furniture_capacity_j_m2k']/3600
    dt = np.r_[0.,np.diff(ta)]
    boundary = te-ta
    rhs = ca*dt-np.array(qconv)-z['thermal_bridges_w_k']*boundary-conv*(gains+q)
    # Same predeclared inference window for own positive control and vendor.
    mask = np.arange(8760) >= 744
    beta = float(np.dot(boundary[mask],rhs[mask])/np.dot(boundary[mask],boundary[mask]))
    residual = rhs-beta*boundary
    expected = z['air_capacity_wh_m3k']*z['hours'][744]['airflow_m3_h']
    normative_residual = rhs-expected*boundary
    return dict(hours_retained=8760,inference_hours=int(mask.sum()),
        initial_state_exclusion_hours=744,
        inferred_hve_w_k=beta,
        inferred_volumetric_capacity_wh_m3k=beta/z['hours'][744]['airflow_m3_h'],
        source_normative_hve_w_k=expected,
        source_normative_capacity_wh_m3k=z['air_capacity_wh_m3k'],
        inferred_air_balance_residual_max_w=float(abs(residual[mask]).max()),
        source_air_balance_residual_max_w=float(abs(normative_residual[mask]).max()),
        surface_mean_reconstruction_residual_max_k=float(abs(np.array(tr_error)[mask]).max()),
        coefficient_is_diagnostic_not_new_source=True,
        production_inputs_or_results_modified=False)


def run(archive, dek, output, energie=None):
    physical = archive/'actual-physical-input.json.gz'
    z = json.loads(gzip.decompress(physical.read_bytes()))['zones'][0]
    hs = z['hours'][744:]
    te = np.array([h['temperature_c'] for h in hs])
    own_path=archive/'actual-zones.csv.gz'
    rows=list(csv.DictReader(gzip.decompress(own_path.read_bytes()).decode().splitlines()))
    assert len(rows)==8760 and [int(r['hour_of_year']) for r in rows]==list(range(1,8761))
    def own(k): return np.array([float(r[k]) for r in rows])
    own_control=audit(z,own('air_temperature_c'),own('radiant_temperature_c'),own('power_w'),
                      np.array([h['internal_gains_w'] for h in hs]),te)
    assert abs(own_control['inferred_hve_w_k']-own_control['source_normative_hve_w_k'])<1e-7
    assert own_control['surface_mean_reconstruction_residual_max_k']<1e-9
    wb=load_workbook(dek,read_only=True,data_only=True)
    rs=list(wb['Z1'].values); header=rs[1]; raw=rs[3:]; wb.close()
    assert [r[0] for r in raw]==list(range(1,8761))
    def native(k): return np.array([float(r[header.index(k)]) for r in raw])
    gains=sum(native(k) for k in ['Phi_int_A_t','Phi_int_Oc_t','Phi_int_L_t','Phi_int_W_t'])
    native_control=audit(z,native('theta_int_a_ztc_t (3)'),native('theta_int_r_mn_ztc_t (3)'),
                         native('Phi_HC_ld_un_ztc_t'),gains,te)
    data=dict(scope='Exact I-class massless-node elimination and exported air equation',
              own_positive_control=own_control,deksoft_diagnostic=native_control,
              sources={str(p):sha(p) for p in [physical,own_path,dek,Path(__file__)]},
              calibration_performed=False,normative_acceptance=False,
              no_new_annual_solver_call=True)
    if energie is not None:
        inputs, actual, _ = blocks(energie)
        tai=values(actual,'Internal air temperature [C]')
        top=values(actual,'Internal operative temperature [C]')
        equipment=values(inputs,'Internal gains: appliances [W/m2]')*z['floor_area_m2']
        people=values(inputs,'Internal gains: people [W/m2]')*z['floor_area_m2']
        light=values(actual,'Energy use for lighting (+ appliances) [Wh]')*.8
        data['energie_LT_diagnostic']=audit(z,tai,2*top-tai,
            values(actual,'Energy need for heating [Wh]'),equipment+people+light,
            values(actual,'External air temperature [C]'))
        data['energie_LT_diagnostic']['exported_temperature_precision_k']=.001
        data['energie_LT_diagnostic']['input_altitude_and_internal_warmup_proven']=False
        data['energie_LT_diagnostic']['coefficient_inference_accepted']=False
        data['energie_LT_diagnostic']['reason']='Reconstructed surface mean disagrees beyond exported temperature precision; cannot attribute LT difference to the inferred air coefficient alone.'
        data['sources'][str(energie)]=sha(energie)
    output.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in data.items() if k!='sources'},indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--dek',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--energie',type=Path)
    args=p.parse_args(); run(args.archive,args.dek,args.output,args.energie)
