"""Freeze a physical ground contract and separate steady/monthly/hourly gates.

Vendor outputs are comparison targets only. Pending native executions are
recorded as missing, never as zero or as a successful three-way comparison.
The static resistor check independently solves the declared five-node chain.
It proves conservation/series resistance, not the unresolved ISO52016 input
interface or a whole Czech PENB.
"""
import argparse, copy, gzip, hashlib, json, math, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_ground, penb_ground_basement

OLD = ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23'
CONTROL = ROOT/'artifacts/penb-sky-cause-2026-10-23'


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()


def static_chain(element, rsi, indoor=20., virtual=10.):
    r=element['nodal_floor_resistance_m2k_w']
    rg=element['half_metre_ground_resistance_m2k_w']
    conduct=[2/rg, 1/(r/4+rg/2), 2/r, 4/r]
    outside=1/element['virtual_layer_resistance_m2k_w']; inside=1/rsi
    matrix=np.zeros((5,5)); rhs=np.zeros(5)
    for i,g in enumerate(conduct):
        matrix[i,i]+=g;matrix[i+1,i+1]+=g
        matrix[i,i+1]-=g;matrix[i+1,i]-=g
    matrix[0,0]+=outside;rhs[0]+=outside*virtual
    matrix[-1,-1]+=inside;rhs[-1]+=inside*indoor
    temperatures=np.linalg.solve(matrix,rhs)
    flows=np.array([outside*(temperatures[0]-virtual),
        *[g*(temperatures[i+1]-temperatures[i]) for i,g in enumerate(conduct)],
        inside*(indoor-temperatures[-1])])
    expected=element['u_ground_w_m2k']*(indoor-virtual)
    error=float(np.max(abs(flows-expected)))
    if error>1e-10:raise ArithmeticError('Steady ground network does not conserve its declared U')
    return dict(temperatures_c=temperatures.tolist(),link_flows_w_m2=flows.tolist(),
        independently_computed_expected_flow_w_m2=expected,maximum_flow_error_w_m2=error,
        series_network_u_w_m2k=1/(rsi+r+rg+1/outside),
        intended_steady_u_w_m2k=element['u_ground_w_m2k'],passed=True)


def run(output):
    output.mkdir(parents=True,exist_ok=True)
    base=OLD/'explicit-heat-recovery-v1/previous_hour_air-input.json.gz'
    raw=json.loads(gzip.decompress(base.read_bytes()))
    previous=raw['zones'][0]['ground']
    c=penb_ground_basement.Basement.model_validate({**previous,
        'interior_surface_resistance_m2k_w':.17,'wall_interior_surface_resistance_m2k_w':.13,
        'thickness_internal_resistance_m2k_w':None,
        'hourly_interior_surface_resistance_m2k_w':1/5.83,
        'hourly_wall_interior_surface_resistance_m2k_w':1/7.63,
        'floor_u_exterior_surface_resistance_m2k_w':0,
        'wall_u_exterior_surface_resistance_m2k_w':0})
    contract=dict(case='Heated basement ground component, public-house geometry',
        classification='synthetic controlled interpretation, not evidence of real basement survey',
        parameters=c.model_dump(mode='json'),
        previous_input_films=dict(floor_steady_rsi=previous['interior_surface_resistance_m2k_w'],
            wall_steady_rsi=previous['wall_interior_surface_resistance_m2k_w']),
        film_basis='ISO13370 §6.4.3 requires ISO6946 steady films; hourly hci+hri remains a separate ISO52016 input; declared U excludes ground-side film in the native construction form',
        zero_gain_hourly_control=dict(internal_gains_w=0,transmitted_solar_w=0,
            absorbed_solar_w=0,sky_radiation_w=0,natural_ventilation_m3h=0,
            mechanical_ventilation_m3h=0,thermal_bridges_w_k=0,
            controlled_temperature_c=20,temperature_basis='operative; explicitly compare air and radiant temperatures too',
            adjacent_above_ground_surfaces='adiabatic, retained area/capacity and hci/hri',
            weather='same 8760 MPO values in all programs; source hash and each timestamp must match'),
        required_native_exports=['all physical inputs including layer/ground resistances and surface coefficients',
            'whole-basement steady H and individual floor/wall U',
            '12 monthly ground flows and virtual boundary temperatures',
            '8760 air/radiant temperatures and power, with separate no-gain scenario'],
        unresolved_input_interface='Physical Rf/Rw plus explicit F.1 virtual layer versus effective resistance in ISO52016 equation48',
        acceptance='Agreement with current clauses and independent balances; vendor agreement alone is insufficient')
    (output/'canonical-inputs.json').write_text(json.dumps(contract,ensure_ascii=False,indent=2)+'\n')
    cases=[]
    for name, wall_r, target, native_pdf, identifier in [
        ('baseline',c.wall_resistance_m2k_w,13.68,
         OLD/'run-1007186/protokol-uem-1007186.txt','1007186'),
        ('wall_u_0_010',99.87,7.14,
         CONTROL/'native-1007446/protokol-uem-1007446.txt','1007446')]:
        candidate=c.model_copy(update=dict(wall_resistance_m2k_w=wall_r))
        result=penb_ground_basement.calculate(candidate)
        chain={}
        for role in ['floor','wall']:
            rsi=penb_ground_basement.interior_resistance(candidate,role,hourly=True)
            e=penb_ground_basement.element(candidate,role)
            chain[role]=dict(element=e,independent_static_network=static_chain(e,rsi))
        if not native_pdf.is_file():raise FileNotFoundError(native_pdf)
        text=native_pdf.read_text()
        if not text.strip():raise ValueError('Empty original native Uem extraction')
        own=result['steady_coefficient_w_k']
        cases.append(dict(case=name,input=candidate.model_dump(mode='json'),own=result,
            elements=chain,deksoft=dict(calculation_id=identifier,reported_steady_coefficient_w_k=target,
                publication_resolution_w_k=.01,difference_w_k=own-target,
                equal_at_reported_precision=round(own,2)==target,
                evidence=str(native_pdf.relative_to(ROOT)),evidence_sha256=sha(native_pdf),
                target_origin='Previously inspected native Uem ground row; not an independently observed hourly boundary',
                full_physical_input_equivalence_proven=False),
            energie=dict(status='pending_native_execution',value=None,
                prepared_local_copy='BG26.ehx',physical_inputs_entered_and_read_back=False,
                reason='Windows11 paused repeatedly; no matched new ground result obtained'),
            current_hourly_method_accepted=False))
    # Original F.2 contains barred ANNUAL temperatures in its edge term.
    # The initially proposed monthly subtraction was rejected by the existing
    # source-based test and visual inspection; never turn that into a fix.
    slab_raw=c.model_dump(mode='json')
    slab_raw={k:v for k,v in slab_raw.items() if k in epb_ground.ISOSlab.model_fields}
    slab_raw['method']='ISO-13370:2017-slab-no-edge-insulation'
    slab_raw.pop('floor_u_exterior_surface_resistance_m2k_w',None)
    slab_raw.pop('hourly_interior_surface_resistance_m2k_w',None)
    scenarios=[]
    for psi in [0,.05,.15]:
        s=epb_ground.ISOSlab.model_validate({**slab_raw,'perimeter_bridge_w_mk':psi})
        scenarios.append(epb_ground.calculate(s))
    maximum_error=0
    for psi,result in zip([0,.05,.15],scenarios):
        for row in result['monthly']:
            independent=row['internal_temperature_c']-(row['heat_flow_w']-
                c.exposed_perimeter_m*psi*(c.internal_mean_c-c.external_mean_c))/(
                c.area_m2*result['u_ground_w_m2k'])
            maximum_error=max(maximum_error,abs(independent-row['virtual_temperature_c']))
    if maximum_error>1e-10:raise ArithmeticError('Literal current F.2 did not match')
    report=dict(schema='penb-basement-isolation-1',cases=cases,
        F2_bridge_review=dict(source='Current ČSN EN ISO13370:2019, catalogue508211, C.4/F.2, p35/p42 read2026-10-23',
            initial_monthly_bridge_subtraction_hypothesis_rejected=True,
            visually_verified_barred_temperatures_in_F2_are_annual=True,
            maximum_literal_F2_error_k=maximum_error,production_F2_formula_unchanged=True,
            baseline_365kwh_case_has_psi_zero=True),
        three_way_hourly_equivalence_proven=False,whole_penb_verified=False,can_issue=False,
        code_sha256={str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__),ROOT/'backend/epb_ground.py',
                    ROOT/'backend/penb_ground_basement.py',ROOT/'backend/epb_building.py']})
    (output/'isolation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(steady_native_comparisons=len(cases),steady_matches=sum(x['deksoft']['equal_at_reported_precision'] for x in cases),
        independent_static_networks=2*len(cases),F2_literal_error_k=maximum_error,
        three_way_complete=False,can_issue=False)))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.output.resolve())
