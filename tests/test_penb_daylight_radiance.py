"""Actual Radiance processes against analytical hemispherical sky limits.

The numeric budgets below check transport/units, not norm/vendor acceptance.
No output is supplied by a renderer stub, cached fixture or external PENB.
"""
from copy import deepcopy
import pytest
import numpy as np
from backend import penb_daylight_radiance as r

BASIS=dict(title='Synthetic photometric geometry analytic hemisphere',edition='2026-11-01',
    sha256='d'*64,locator='Uniform sky L gives E=pi*L; opaque full upper hemisphere blocks incoming daylight.')


def source_scene(z=-10.,extent=10.):
    return r.Scene(source_basis=BASIS,geometry_source_sha256='a'*64,coordinate_frame='project_model_xyz_m',model_north_deg=0.,
        materials=dict(black=dict(kind='diffuse_opaque',rgb=[0.,0.,0.],source_basis=BASIS,optical_definition='visible_diffuse_reflectance_RGB')),
        faces=[dict(id='opaque',material='black',vertices=[[-extent,-extent,z],[extent,-extent,z],[extent,extent,z],[-extent,extent,z]],
            source_basis=BASIS,source_geometry_ids=['synthetic-analytic-plane'])],opaque_faces_are_net_of_glazing_basis=BASIS)


def sensor():return r.Sensor(id='point',source_basis=BASIS,point_xyz_m=[0.,0.,0.],normal='horizontal_workplane_up')
def accuracy():return r.Accuracy(source_basis=BASIS,ambient_bounces=3,ambient_divisions=4096,ambient_supersamples=1024,per_process_timeout_seconds=30)


@pytest.mark.parametrize('illuminance',[0.,179.,500.,10000.])
def test_actual_binary_open_hemisphere_has_exact_piL_photometric_conversion(illuminance):
    scene=source_scene();before=scene.model_dump_json()
    with r.Tracer(scene,[sensor()],accuracy()) as t:
        observed=t.raw(r.uniform_diffuse_sky(illuminance))[0]
        workspace=t.root
    assert abs(observed-illuminance)<max(.02,illuminance*1e-5)
    assert not workspace.exists()
    assert scene.model_dump_json()==before


def test_actual_opaque_canopy_blocks_sky_without_invented_daylight_percentage():
    with r.Tracer(source_scene(z=1.,extent=10000.),[sensor()],accuracy()) as t:
        observed=t.raw(r.uniform_diffuse_sky(500.))[0]
    assert observed<.01


@pytest.mark.parametrize('bad',['command_id','unknown_material','nonplanar','crossing','wrong_optics'])
def test_scene_rejects_invalid_geometry_materials_and_any_command_surface(bad):
    raw=source_scene().model_dump(mode='json')
    if bad=='command_id':raw['faces'][0]['id']='!cat secret'
    elif bad=='unknown_material':raw['faces'][0]['material']='missing'
    elif bad=='nonplanar':raw['faces'][0]['vertices'][0][2]+=1.
    elif bad=='crossing':raw['faces'][0]['vertices'][1:3]=reversed(raw['faces'][0]['vertices'][1:3])
    else:raw['materials']['black']['optical_definition']='Radiance_glass_visible_internal_transmissivity_RGB'
    with pytest.raises(ValueError):r.Scene.model_validate(raw)


def test_sky_solar_frame_changes_only_by_explicit_model_north_rotation():
    sky=r.perez_sky(altitude_deg=45.,azimuth_north_clockwise_deg=180.,model_north_deg=0.,
        beam_horizontal_w_m2=300.,diffuse_horizontal_w_m2=100.,ground_reflectivity=.2)
    assert b'4 -0.000000 -0.707107 0.707107' in sky.data # south, above horizon
    rotated=r.perez_sky(altitude_deg=45.,azimuth_north_clockwise_deg=180.,model_north_deg=90.,
        beam_horizontal_w_m2=300.,diffuse_horizontal_w_m2=100.,ground_reflectivity=.2)
    assert b'0.707107' in rotated.data and rotated!=sky
    with r.Tracer(source_scene(),[sensor()],accuracy()) as t:
        assert t.raw(sky)[0]>0


def test_runtime_records_actual_binary_and_calculation_library_versions():
    result=r.runtime()
    assert result['wrapper_version']=='1.3.0'
    assert result['radiance_version'].startswith('RADIANCE ')
    assert len(result['binaries_sha256']['rtrace'])==64
    assert 'perezlum.cal' in result['library_files_sha256']


def test_opaque_front_back_colors_follow_actual_source_normal_not_triangle_orientation(tmp_path):
    scene=source_scene(z=0.,extent=10000.)
    scene.materials['white']=r.Material(kind='diffuse_opaque',rgb=[1.,1.,1.],source_basis=BASIS,
        optical_definition='visible_diffuse_reflectance_RGB')
    scene.faces[0].material='white';scene.faces[0].back_material='black'
    sky=r.uniform_diffuse_sky(100.,1.)
    octree=tmp_path/'two-sided.oct'
    octree.write_bytes(r._run('oconv',['-f','-'],data=r.scene_bytes(scene)+sky.data))
    # Surface normal+z: incident above sees the declared white front. The
    # same polygon below sees the black back, under equal two-sided L=1.
    values=np.fromstring(r._run('rtrace',['-h','-ab','1','-ad','4096','-as','1024','-aa','0','-u-',str(octree)],
        data=b'0 0 1 0 0 -1\n0 0 -1 0 0 1\n').decode(),sep=' ').reshape(2,3)
    assert values[0]==pytest.approx([1.,1.,1.],abs=1e-5)
    assert values[1]==pytest.approx([0.,0.,0.],abs=1e-8)


def test_source_series_retains_twilight_and_applies_actual_hourly_opaque_state():
    hours=[dict(hour_of_year=i,altitude_deg=alt,azimuth_north_clockwise_deg=180.,
        beam_horizontal_w_m2=beam,diffuse_horizontal_w_m2=diffuse,horizontal_illuminance_lx=e,ground_reflectivity=0.)
        for i,alt,beam,diffuse,e in [(1,0.,0.,0.,0.),(2,0.,0.,1.,129.),(3,45.,300.,100.,50000.)]]
    result=r.calculate_series({'open':source_scene(),'covered':source_scene(z=1.,extent=10000.)},[sensor()],hours,
        ['open','open','covered'],accuracy())
    assert result['hourly'][0]['control_point_illuminance_lx']['point']==0.
    assert result['hourly'][1]['control_point_illuminance_lx']['point']==pytest.approx(129.,abs=.02)
    assert result['hourly'][2]['control_point_illuminance_lx']['point']<.1
    assert result['traced_daylight_hours']==2
    assert result['sky_method_counts']['declared_uniform_diffuse_twilight_normalized_to_source_illuminance']==1
    assert result['hourly'][2]['sky_audit']['normalized_horizontal_illuminance_lx']==pytest.approx(50000.,abs=1e-8)
    assert not result['can_issue']


def test_common_climate_complete_solar_clock_and_all14_diffuse_twilight_hours_are_preserved():
    from backend import penb_climate
    hours,audit=r.mpo_sky_hours(.2);weather=penb_climate.hourly()
    assert len(hours)==8760 and [h.hour_of_year for h in hours]==list(range(1,8761))
    assert [h.horizontal_illuminance_lx for h in hours]==[w['illuminance_lx'] for w in weather]
    assert [h.beam_horizontal_w_m2 for h in hours]==[w['beam_horizontal_w_m2'] for w in weather]
    assert audit['diffuse_twilight_hours']==14
    assert audit['climate_sha256']==penb_climate.EXPECTED_SHA256
    assert not audit['climate_or_normative_profile_changed']


def test_an_all_dark_series_still_requires_actual_points_and_source_states():
    hour=dict(hour_of_year=1,altitude_deg=0.,azimuth_north_clockwise_deg=0.,beam_horizontal_w_m2=0.,
        diffuse_horizontal_w_m2=0.,horizontal_illuminance_lx=0.,ground_reflectivity=0.)
    with pytest.raises(ValueError,match='control points'):
        r.calculate_series({'open':source_scene()},[],[hour],['open'],accuracy())
    with pytest.raises(ValueError,match='state must be defined'):
        r.calculate_series({'open':source_scene()},[sensor()],[hour],['undefined'],accuracy())
    with pytest.raises(ValueError,match='ordered/unique'):
        r.calculate_series({'open':source_scene()},[sensor()],[hour,hour],['open','open'],accuracy())
