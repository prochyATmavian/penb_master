"""Changing window link: independent scalar RC component, not building E2E."""
from copy import deepcopy
import inspect
import math
import numpy as np
import pytest
from backend import penb_window_shutters as s,penb_hourly,epb_research,epb_building
from backend import penb_hourly_verifier
from backend.penb_analytical_checks import case_data
from backend.penb_assessment_models import Assessment
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from backend.penb_reference_calculation import build_reference
from penb_examples import candidate
from test_penb_opening_transmittance import BASIS


def control():
    return dict(method='source-hourly-thermal-optical-shutter',source_basis=BASIS,
        additional_resistance_m2k_w=.5,resistance_basis=BASIS,
        closed_to_open_solar_gain_ratio=.2,solar_gain_ratio_basis=BASIS,
        thermal_and_optical_states_coincident=True,closed_hours=[bool(n%2) for n in range(8760)],
        schedule_basis=BASIS,actual_product_geometry_and_application_basis=BASIS)


def component_case():
    raw=case_data('window','free');raw['surfaces'][0]['thermal_shutter']=control()
    for n,h in enumerate(raw['hours']):
        # Independent prepared optical input: a source-valued closed/open ratio,
        # not inferred from the thermal resistance or a yearly average.
        if raw['surfaces'][0]['thermal_shutter']['closed_hours'][(n-744)%8760]:
            h['irradiation_w_m2']['P']*=.2
    return raw


def scalar_component(raw):
    """Eliminate two massless pane nodes into one air-capacitance recurrence."""
    pane,=raw['surfaces'];old=raw['initial_temperature_c'];answer=[]
    cap=raw['floor_area_m2']*raw['air_furniture_capacity_j_m2k']/3600
    for n,h in enumerate(raw['hours']):
        closed=pane['thermal_shutter']['closed_hours'][(n-744)%8760]
        ri=1/pane['hci_w_m2k']  # Single interior surface: radiant exchange cancels.
        re=1/(pane['hce_w_m2k']+pane['hre_w_m2k'])
        resistance=pane['resistance_m2k_w']+(.5 if closed else 0.)
        htr=pane['area_m2']/(ri+resistance+re)
        outdoor=h['temperature_c']-pane['hre_w_m2k']*pane['sky_view']*raw['sky_temperature_difference_k']*re
        ve=h['airflow_m3_h']*raw['air_capacity_wh_m3k']+raw['thermal_bridges_w_k']
        solar=pane['area_m2']*pane['window_solar_transmittance']*h['irradiation_w_m2']['P']
        current=(cap*old+htr*outdoor+ve*h['temperature_c']+h['internal_gains_w']+solar)/(cap+htr+ve)
        inside=current-(current-outdoor)*ri/(ri+resistance+re)
        if n>=744:answer.append((current,inside))
        old=current
    return np.asarray(answer)


@pytest.mark.parametrize('route',['iso','epb','physical','previous_surface','reduced_oracle'])
def test_all_used_kernels_change_the_link_even_when_ventilation_is_unchanged(route):
    raw=component_case();expected=scalar_component(raw)
    if route=='iso':
        result=penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(raw),trace_hours=[0,1,24])
        assert all(x['maximum_node_balance_error_w']<1e-8 for x in result['nodal_trace'])
    elif route=='reduced_oracle':result=penb_hourly_verifier.solve(raw)
    else:
        raw.update(method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass')
        if route=='epb':result=epb_research.calculate(epb_research.Zone.model_validate(raw),include_hourly=True)
        else:
            raw['id']='room'
            building=epb_building.Building(name='Scalar window test, no building E2E',
                method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',
                source_basis=BASIS,zones=[raw],
                partition_coupling='annex_d_previous_surface' if route=='previous_surface' else 'simultaneous_research')
            result=epb_building.calculate(building,include_hourly=True)
            result['hourly']=[x['zones']['room'] for x in result['hourly']]
    observed=np.asarray([(h['air_temperature_c'],h['radiant_temperature_c']) for h in result['hourly']])
    assert observed.shape==(8760,2)
    assert np.max(abs(observed-expected))<1e-9


def test_matrix_link_preserves_symmetry_positive_conductance_and_row_sums():
    raw=component_case();surface=penb_hourly.HourlySurface.model_validate(raw['surfaces'][0])
    conductance=surface.area_m2/surface.resistance_m2k_w
    matrix=np.asarray([[conductance,-conductance],[-conductance,conductance]])
    assert s.matrix_deltas([(surface,0,1)],744)==()
    changes=s.matrix_deltas([(surface,0,1)],745);s.apply(matrix,changes)
    expected=surface.area_m2/(surface.resistance_m2k_w+.5)
    assert np.array_equal(matrix,matrix.T)
    assert matrix[0,0]==pytest.approx(expected) and matrix[0,1]==pytest.approx(-expected)
    assert np.max(abs(matrix.sum(axis=0)))<1e-14


@pytest.mark.parametrize('mutation',[
    lambda x:x['closed_hours'].pop(),lambda x:x['closed_hours'].__setitem__(0,1),
    lambda x:x.update(additional_resistance_m2k_w=-.1),lambda x:x.pop('solar_gain_ratio_basis'),
    lambda x:x.update(closed_to_open_solar_gain_ratio=1.1),
    lambda x:x.update(thermal_and_optical_states_coincident=False),
])
def test_missing_or_ambiguous_hourly_conditions_are_not_replaced_with_defaults(mutation):
    x=control();mutation(x)
    with pytest.raises(ValueError):s.ShutterControl.model_validate(x)


def test_clock_repeats_final_december_and_rejects_other_time_axes():
    raw=control();raw['closed_hours']=[n>=8016 for n in range(8760)]
    c=s.ShutterControl.model_validate(raw)
    assert s.closed(c,0) and s.closed(c,743) and not s.closed(c,744)
    assert s.closed(c,9503)
    for n in [-1,9504,True]:
        with pytest.raises(ValueError):s.closed(c,n)


def test_compiler_preserves_original_solar_plane_and_reference_drops_actual_shutter():
    doc=demo_document('SYNTHETIC shutter schema/geometry test');cfg=candidate(doc)
    original=compile_project(doc,cfg)
    raw=cfg.model_dump(mode='json');raw['constructions']['window'].update(kind='window',thermal_shutter=control())
    cfg=Assessment.model_validate(raw);compiled=compile_project(doc,cfg)
    audit=compiled['actual_window_shutter_audit'];assert audit
    for row in audit:
        actual=next(z for z in compiled['actual'].zones if z.id==row['zone_id'])
        for n in [0,1,744,745,9503]:
            h=actual.hours[n]
            ratio=.2 if control()['closed_hours'][(n-744)%8760] else 1.
            assert h.irradiation_w_m2[row['controlled_solar_plane']]==pytest.approx(
                h.irradiation_w_m2[row['original_solar_plane']]*ratio)
    reference=build_reference(compiled,cfg,purpose='classification')['case']
    assert all(surface.thermal_shutter is None for z in reference.zones for surface in z.surfaces)
    assert all('__actual_shutter_' not in surface.solar_plane for z in reference.zones for surface in z.surfaces)
    assert not any('thermal_shutter' in surface.model_dump(mode='json') for z in original['actual'].zones for surface in z.surfaces)


def test_constructor_rejects_shutter_on_opaque_or_unrelated_boundary():
    raw=component_case()['surfaces'][0];raw['kind']='opaque';raw['window_solar_transmittance']=0
    with pytest.raises(ValueError,match='okenice'):penb_hourly.HourlySurface.model_validate(raw)


def test_neutral_control_keeps_legacy_physical_output_exactly():
    raw=case_data('window','free');baseline=penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(raw))
    c=control();c.update(additional_resistance_m2k_w=0.,closed_to_open_solar_gain_ratio=1.)
    raw['surfaces'][0]['thermal_shutter']=c
    actual=penb_hourly.calculate(penb_hourly.HourlyZone.model_validate(raw))
    assert actual['hourly']==baseline['hourly']
    assert actual['annual_balance']==baseline['annual_balance']


def test_inactive_m2_shutters_preserve_every_hour_and_factorization():
    # Isolate the shutter delta. Keep today's ventilation and other optional
    # operands in both branches so a difference can only come from the shutter.
    source = inspect.getsource(epb_building.calculate)
    inverse = (
        ("    previous_shutter=None\n", ""),
        ("            shutter_changes=penb_window_shutters.matrix_deltas(shutter_bindings,n)\n", ""),
        (" or shutter_changes!=previous_shutter", ""),
        ("                penb_window_shutters.apply(matrix,shutter_changes)\n", ""),
        ("                previous_shutter=shutter_changes\n", ""),
    )
    legacy_source = source
    for new, old in inverse:
        assert legacy_source.count(new) == 1
        legacy_source = legacy_source.replace(new, old, 1)

    def run(calculate_source, building):
        factorizations = []

        def track(matrix):
            factorizations.append(matrix.toarray())
            return epb_building.splu(matrix)

        namespace = dict(vars(epb_building), splu=track)
        exec(compile(calculate_source, "<M2 shutter delta witness>", "exec"), namespace)
        result = namespace['calculate'](building, include_hourly=True)
        return result, factorizations

    raw = case_data('window', 'free')
    raw.update(id='room', method='EPB-Center-3.00-research',
               scope='single_zone_sensible_with_slab_and_internal_mass')
    # Include both repeated matrices and actual changes in warm-up and in the
    # reported year. The alternating neutral shutter must add no rebuild.
    airflow = [10. if step < 744 or 900 <= step < 3000 else 20.
               for step in range(9504)]
    for hour, flow in zip(raw['hours'], airflow, strict=True):
        hour['airflow_m3_h'] = flow
    absent = epb_building.Building(name='Inactive M2 shutter witness',
        method='EPB-Center-3.00-coupled-research', scope='coupled_zones_shared_partitions',
        source_basis=BASIS, zones=[raw], partition_coupling='simultaneous_research')
    neutral_raw = deepcopy(raw)
    neutral_raw['surfaces'][0]['thermal_shutter'] = dict(
        control(), additional_resistance_m2k_w=0., closed_to_open_solar_gain_ratio=1.)
    neutral = epb_building.Building.model_validate(
        dict(absent.model_dump(mode='json'), zones=[neutral_raw]))

    expected, expected_matrices = run(legacy_source, absent)
    assert len(expected['hourly']) == 8760
    assert len(expected_matrices) == 1 + sum(a != b for a, b in zip(airflow, airflow[1:]))
    for building in (absent, neutral):
        observed, matrices = run(source, building)
        for key in ('hourly', 'annual_balance', 'monthly', 'zones'):
            assert observed[key] == expected[key]
        assert len(matrices) == len(expected_matrices)
        assert all(np.array_equal(a, b) for a, b in zip(matrices, expected_matrices, strict=True))


def test_component_arithmetic_cannot_promote_used_whole_PENB_acceptance():
    from backend.penb_explicit_operand_review import gaps
    doc=demo_document('SYNTHETIC no method-acceptance inheritance');cfg=candidate(doc)
    assert gaps(cfg)==[]
    raw=cfg.model_dump(mode='json');raw['constructions']['window'].update(kind='window',thermal_shutter=control())
    rows=gaps(Assessment.model_validate(raw))
    assert [r['id'] for r in rows]==['hourly_shutter_used_chain']
    assert rows[0]['scope']=='calculation' and not rows[0]['accounting_contract_is_method_acceptance']
