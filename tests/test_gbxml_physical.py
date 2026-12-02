"""The visible shell must travel with the analytical model, without changing it."""
import hashlib,json
import numpy as np
import pytest
from lxml import etree as E
from backend import gbxml_physical as physical, store
from backend.models import Document,Room
from backend.penb_exchange import geometry_exchange,NS
from backend import gbxml_properties


def document(tmp_path,monkeypatch):
    d=Document(id='physical-export-test',name='Physical export',rooms=[Room(id='room',name='Z01 · room',polygon=[(0,0),(4,0),(4,3),(0,3)])])
    xml=geometry_exchange(d)['xml'].encode();root=E.fromstring(xml)
    sid=root.find('.//{'+NS+'}Space').get('id');root.find('.//{'+NS+'}Space/{'+NS+'}Name').text='Z01 · room'
    xml=E.tostring(root)
    part=dict(id='real-roof',name='Roof',kind='roof',room_ids=['room'],vertices=[[0,0,3],[4,0,3],[0,3,4]],faces=[[0,1,2]],color='#666666',details=dict(gbxml_reference_exterior=True))
    d.thermal_zones=d.rooms;d.building={'geometry_hash':'source-physical-shape'};d.site_context={'registration':{'rotation_deg':30}}
    d.zoning={'kind':'gbxml-room-reconciliation-1','gbxml_geometry':dict(reference_building_sha256='source-physical-shape',rotation_back_deg=30,export_file='thermal.gbxml',export_sha256=hashlib.sha256(xml).hexdigest(),space_codes={'room':'Z01'},display_parts=[],exterior_parts=[part],surfaces=[])}
    monkeypatch.setattr(store,'DATA',tmp_path);folder=tmp_path/'projects'/d.id/'assets';folder.mkdir(parents=True);(folder/'thermal.gbxml').write_bytes(xml)
    return d,xml


def test_lossless_physical_extension_does_not_replace_thermal_surfaces(tmp_path,monkeypatch):
    d,raw=document(tmp_path,monkeypatch);before=d.model_dump_json();xml=physical.export(d)
    assert d.model_dump_json()==before
    root=E.fromstring(xml);node=root.find('.//{'+physical.PHYSICAL_NS+'}PhysicalModel');p=json.loads(node.text)
    assert hashlib.sha256(node.text.encode()).hexdigest()==node.get('sha256')
    assert p['thermal_role']=='display-only' and p['coordinate_system']=='east-north-up'
    assert p['parts'][0]['faces']==[[0,1,2]]
    assert np.asarray(p['parts'][0]['vertices'])[1]==pytest.approx([4*np.cos(np.pi/6),2,3])
    for tag in ('Surface','Space','Construction','Material'):
        assert [E.tostring(n,method='c14n') for n in root.findall('.//{'+NS+'}'+tag)]==[E.tostring(n,method='c14n') for n in E.fromstring(raw).findall('.//{'+NS+'}'+tag)]


def test_stale_analytical_source_is_rejected(tmp_path,monkeypatch):
    d,_=document(tmp_path,monkeypatch);d.zoning['gbxml_geometry']['export_sha256']='0'*64
    with pytest.raises(ValueError,match='otisk'):physical.export(d)


def test_property_refresh_transfers_only_selected_current_source_values_as_estimates():
    d=Document(id='properties',name='Properties')
    d.zoning={'gbxml_geometry':{'export_sha256':'a'*64}}
    d.penb={'inputs':[dict(key='opaque',status='derived',source_note='Current source '+'a'*64,uncertainty='Unknown layers',value={'constructions':[{'id':'partition','u_w_m2k':2,'method':'working estimate'}]}),
        dict(key='openings',status='derived',source_note='Current source '+'a'*64,uncertainty='Working optics',value={'types':[{'id':'window','u_w_m2k':1.5,'g_value':0.6}]})]}
    root=E.fromstring(f'<gbXML xmlns="{NS}"><Construction id="construction_partition"><Name>Unknown partition</Name></Construction><WindowType id="window"/><Construction id="construction_window"/></gbXML>')
    before=d.model_dump_json();report=gbxml_properties.refresh(d,root)
    assert d.model_dump_json()==before
    assert root.find(f'{{{NS}}}Construction/{{{NS}}}U-value').text=='2'
    assert root.find(f'{{{NS}}}WindowType/{{{NS}}}SolarHeatGainCoeff').text=='0.6'
    assert report['construction_partition']['U-value']['basis']=='estimated'
    assert '[REBUILD:estimated]' in root.find(f'{{{NS}}}Construction/{{{NS}}}Description').text
    assert not root.findall(f'{{{NS}}}Construction/{{{NS}}}SolarHeatGainCoeff')
    assert not root.findall(f'.//{{{NS}}}Conductivity')  # U never invents layer lambda.


def test_property_refresh_rejects_old_case_and_limits_material_annotations_to_constructions():
    d=Document(id='properties',name='Properties');d.zoning={'gbxml_geometry':{'export_sha256':'a'*64}}
    d.penb={'inputs':[dict(key='opaque',status='derived',source_note='Old source '+'b'*64,value={'constructions':[{'id':'wall','u_w_m2k':99}]})]}
    d.reconstruction={'drawing_workspace':{'features':[{'properties':{'material':'brick','additional':{'gbxml_construction_id':'room'}}}]}}
    root=E.fromstring(f'<gbXML xmlns="{NS}"><Construction id="construction_wall"/><Space id="room"><Name>Original room</Name></Space></gbXML>')
    assert gbxml_properties.refresh(d,root)=={}
    assert root.find(f'{{{NS}}}Space/{{{NS}}}Name').text=='Original room'
    assert not root.findall(f'.//{{{NS}}}U-value')


def test_catalog_layer_projection_replaces_stale_links_and_preserves_unknowns():
    root=E.fromstring(f'<gbXML xmlns="{NS}"><Construction id="wall"><Name>Old brick</Name><LayerId layerIdRef="old"/></Construction><Layer id="old"><MaterialId materialIdRef="old-material"/></Layer><Material id="old-material"><Thickness unit="Meters">0.3</Thickness></Material></gbXML>')
    c=dict(note='Current selected wall; heat capacity remains unknown.',layers=[dict(name='Current block',thickness_m=.4,lambda_w_mk=None,rho_kg_m3=None,c_j_kgk=None)])
    target=root.find(f'{{{NS}}}Construction')
    gbxml_properties.catalog_layers(root,target,'wall',c)
    link=target.find(f'{{{NS}}}LayerId');assert link.get('layerIdRef')!='old'
    mat=root.findall(f'{{{NS}}}Material')[-1]
    assert mat.findtext(f'{{{NS}}}Thickness')=='0.4'
    assert mat.find(f'{{{NS}}}Density') is None
    assert mat.find(f'{{{NS}}}Conductivity') is None
    assert root.find(f'{{{NS}}}Material[@id="old-material"]') is not None
    c['layers'][0].update(lambda_w_mk=.1,rho_kg_m3=1000,c_j_kgk=900)
    gbxml_properties.catalog_layers(root,target,'wall',c)
    assert len(target.findall(f'{{{NS}}}LayerId'))==1
    mat=root.findall(f'{{{NS}}}Material')[-1]
    assert mat.findtext(f'{{{NS}}}Density')=='1000'
    assert mat.find(f'{{{NS}}}SpecificHeat').get('unit')=='JPerKgK'


def test_massless_opening_requires_explicit_current_zero_capacity(monkeypatch):
    d=Document(id='zero-mass',name='Zero mass')
    d.zoning={'gbxml_geometry':{'export_sha256':'a'*64}}
    d.penb={'inputs':[dict(key='openings',status='derived',source_note='a'*64,value=dict(
        types=[dict(id='gate',u_w_m2k=1.8)],calculation=dict(constructions={'gate':dict(capacity_j_m2k=0)})))]}
    c=dict(name='Insulated metal gate',kind='door',u_w_m2k=1.8,u_basis='estimated',layers=None,
           nominal_thickness_m=None,note='Whole U selected; actual skins and insulation unknown.')
    d.construction_inputs={'types':{'construction_gate':c}}
    monkeypatch.setattr(gbxml_properties.construction_inputs,'assess',lambda doc:dict(issues=[]))
    def root():return E.fromstring(f'<gbXML xmlns="{NS}"><Construction id="construction_gate"><Name>Gate</Name><LayerId layerIdRef="source-layer"/></Construction><Layer id="source-layer"><MaterialId materialIdRef="unknown-metal"/></Layer><Material id="unknown-metal"><Name>Unknown steel</Name></Material></gbXML>')
    r=root();before=d.model_dump_json();gbxml_properties.refresh(d,r)
    assert d.model_dump_json()==before
    resistances=r.findall(f'{{{NS}}}Material/{{{NS}}}R-value')
    assert len(resistances)==1 and float(resistances[0].text)==pytest.approx(1/1.8-.17)
    assert not r.findall(f'.//{{{NS}}}Density')
    assert r.find(f'{{{NS}}}Material[@id="unknown-metal"]') is not None
    gbxml_properties.refresh(d,r)
    assert len(r.findall(f'{{{NS}}}Material/{{{NS}}}R-value'))==1
    d.penb['inputs'][0]['source_note']='b'*64
    r=root();gbxml_properties.refresh(d,r)
    assert not r.findall(f'.//{{{NS}}}R-value')
