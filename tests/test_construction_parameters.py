import json
import pytest
import jsonschema
from pydantic import ValidationError
from backend.models import Settings,Variant,demo_document
from backend.energy import epjson,binary


def resistance(p,name,film):
    return film+sum(p['Material'][layer]['thickness']/p['Material'][layer]['conductivity'] for layer in p['Construction'][name].values())


def test_missing_assemblies_keep_previous_baseline_and_nullable_replacements():
    d=demo_document('manual');p,_=epjson(d)
    assert d.settings.parameter_basis=='assumed'
    for name,film in [('wall',.17),('roof',.14),('floor',.21),('door',.17)]:
        assert 1/resistance(p,name,film)==pytest.approx(getattr(d.settings,name+'_u'))
    unchanged,_=epjson(d,Variant(id='no-change',name='No change',wall_insulation_mm=0))
    assert unchanged==p


def test_existing_and_added_insulation_are_distinct_series_layers():
    d=demo_document('layers');d.settings=Settings(wall_insulation_mm=100,roof_insulation_mm=200,floor_insulation_mm=80,insulation_lambda=.04,wall_thickness_m=.4,parameter_basis='user')
    base,_=epjson(d);v=Variant(id='added',name='Added',wall_insulation_mm=50,roof_insulation_mm=80,floor_insulation_mm=40,insulation_lambda=.032)
    changed,_=epjson(d,v)
    for name,film in [('wall',.17),('roof',.14),('floor',.21)]:
        expected=1/getattr(d.settings,name+'_u')+getattr(d.settings,name+'_insulation_mm')/1000/.04
        assert resistance(base,name,film)==pytest.approx(expected)
        assert resistance(changed,name,film)==pytest.approx(expected+getattr(v,name+'_insulation_mm')/1000/.032)
        assert changed['Construction'][name]['layer_3']==name
    assert changed['Material']['wall']['thickness']==.4
    for section in ['Zone','BuildingSurface:Detailed','FenestrationSurface:Detailed']:
        assert changed[section]==base[section]
    schema=binary().parent/'Energy+.schema.epJSON'
    if schema.exists():jsonschema.Draft7Validator(json.loads(schema.read_text())).validate(changed)


def test_door_and_solar_replacements_affect_only_requested_properties():
    d=demo_document('openings');before,_=epjson(d)
    changed,_=epjson(d,Variant(id='doors',name='Doors',wall_insulation_mm=0,door_u=.9,shgc=.35))
    assert 1/resistance(changed,'door',.17)==pytest.approx(.9)
    assert changed['WindowMaterial:SimpleGlazingSystem']['glass']=={'u_factor':d.settings.window_u,'solar_heat_gain_coefficient':.35}
    assert changed['Construction']==before['Construction']
    assert changed['BuildingSurface:Detailed']==before['BuildingSurface:Detailed']


@pytest.mark.parametrize('patch',[{'insulation_lambda':0},{'floor_insulation_mm':-1},{'wall_thickness_m':0},{'parameter_basis':'measured-by-photo'}])
def test_invalid_manual_properties_are_rejected(patch):
    with pytest.raises(ValidationError):Settings(**patch)
