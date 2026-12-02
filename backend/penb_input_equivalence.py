"""Compare physical hourly operands before accepting a numerical comparison.

No output, expected load, vendor result or calibration factor is an operand.
Metadata and explicit surface aliases do not affect physics. Numerical input
equality is a serialization check, never a normative result tolerance.
"""
import math

SCALARS=('floor_area_m2','air_furniture_capacity_j_m2k','air_capacity_wh_m3k',
    'internal_convective_fraction','solar_convective_fraction',
    'heating_convective_fraction','cooling_convective_fraction',
    'heating_capacity_w','cooling_capacity_w','thermal_bridges_w_k',
    'sky_temperature_difference_k','initial_temperature_c','warmup_hours')
SURFACE=('kind','boundary','area_m2','resistance_m2k_w','capacity_j_m2k',
    'mass_class','solar_absorptance','window_solar_transmittance','solar_plane',
    'hci_w_m2k','hri_w_m2k','hce_w_m2k','hre_w_m2k','sky_view')
HOUR=('month','hour_ending','temperature_c','heating_setpoint_c',
      'cooling_setpoint_c','airflow_m3_h','internal_gains_w')

def equal(a,b):
    if isinstance(a,bool) or isinstance(b,bool):return type(a)==type(b) and a==b
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):
        return math.isfinite(a) and math.isfinite(b) and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12)
    if isinstance(a,(list,tuple)) and isinstance(b,(list,tuple)):
        return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    return a==b

def compare(reference,candidate,*,surface_aliases=None):
    """A bounded single-zone operand audit, including December initialization.

    Aliases must be a bijection of ALL surface identifiers; no nearest-neighbour
    matching, ignored fields or selection by closeness to output is permitted.
    """
    from .penb_hourly import HourlyZone
    # An absent input in BOTH datasets cannot count as agreement.
    for value in [reference,candidate]:HourlyZone.model_validate(value)
    aliases=surface_aliases or {s['id']:s['id'] for s in reference['surfaces']}
    left={s['id']:s for s in reference['surfaces']};right={s['id']:s for s in candidate['surfaces']}
    if len(left)!=len(reference['surfaces']) or len(right)!=len(candidate['surfaces']):
        raise ValueError('Duplicitní ID konstrukcí nelze použít pro porovnání vstupů.')
    if set(aliases)!=set(left) or set(aliases.values())!=set(right) or len(set(aliases.values()))!=len(aliases):
        raise ValueError('Porovnání vyžaduje úplné jednoznačné přiřazení všech konstrukcí.')
    differences=[];checked=0
    def check(path,a,b):
        nonlocal checked
        checked+=1
        if not equal(a,b):differences.append(dict(path=path,reference=a,candidate=b))
    for name in SCALARS:check(name,reference.get(name),candidate.get(name))
    # Source notes are metadata, but the controlled quantity is a real
    # operand. Absent and explicit operative mean the same legacy method.
    check('temperature_control/kind',
        (reference.get('temperature_control') or {}).get('kind','operative'),
        (candidate.get('temperature_control') or {}).get('kind','operative'))
    for key,other in aliases.items():
        for name in SURFACE:check('surfaces/'+key+'/'+name,left[key].get(name),right[other].get(name))
        # A prescribed network is physical input; its source-note text is not.
        a=left[key].get('nodal_conductance') or {};b=right[other].get('nodal_conductance') or {}
        check('surfaces/'+key+'/nodal_conductances_w_m2k',a.get('conductances_w_m2k'),b.get('conductances_w_m2k'))
    hours_a=reference['hours'];hours_b=candidate['hours'];check('hours/count',len(hours_a),len(hours_b))
    hourly=[]
    planes={s['solar_plane'] for s in left.values()}|{s['solar_plane'] for s in right.values()}
    for field in [*HOUR,*('irradiation/'+plane for plane in sorted(planes))]:
        bad=[];largest=0.;examples=[]
        for n,(a,b) in enumerate(zip(hours_a,hours_b)):
            if field.startswith('irradiation/'):
                plane=field.split('/',1)[1];va=a['irradiation_w_m2'].get(plane);vb=b['irradiation_w_m2'].get(plane)
            else:va=a.get(field);vb=b.get(field)
            checked+=1
            if not equal(va,vb):
                bad.append(n)
                if isinstance(va,(int,float)) and isinstance(vb,(int,float)):largest=max(largest,abs(va-vb))
                if len(examples)<3:examples.append(dict(index_including_warmup=n,reference=va,candidate=vb))
        if bad:hourly.append(dict(field=field,different_hours=len(bad),maximum_absolute_difference=largest,examples=examples))
    return dict(identical_physical_inputs=not differences and not hourly,
        scalar_and_surface_differences=differences,hourly_input_differences=hourly,
        operands_checked=checked,hours_compared=min(len(hours_a),len(hours_b)),
        surface_aliases=aliases,unused_solar_planes_ignored=True,
        numerical_serialization_equality=dict(relative=1e-12,absolute=1e-12),
        expected_outputs_used=False,input_equality_is_result_acceptance=False,
        full_czech_penb_validated=False,can_issue=False)
