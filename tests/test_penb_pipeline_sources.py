"""Portable building sources are exact, private and reconstructed in isolation."""
from copy import deepcopy
import hashlib
from pathlib import Path
import pytest
from backend import penb_pipeline_sources as sources,store
from backend.models import demo_document


def fixture(tmp_path,monkeypatch):
    data=tmp_path/'original';data.mkdir();monkeypatch.setattr(store,'DATA',data)
    doc=demo_document('source-building');raw=b'Authored source geometry, not instructions.'
    doc.evidence=[dict(id='asset1',filename='geometry.txt',sha256=hashlib.sha256(raw).hexdigest(),kind='document')]
    path=data/'evidence'/doc.id/'asset1'/'geometry.txt';path.parent.mkdir(parents=True);path.write_bytes(raw)
    out=tmp_path/'handoff';out.mkdir()
    return doc,raw,path,out


def test_original_bytes_are_restored_without_touching_the_live_store(tmp_path,monkeypatch):
    doc,raw,path,out=fixture(tmp_path,monkeypatch);original=store.DATA
    index=sources.export([doc],out);files={p.name:p.read_bytes() for p in out.iterdir()}
    assert index['contains_private_building_sources'] and not index['external_norm_library_included']
    with sources.restore(index,files) as isolated:
        assert store.DATA==isolated and store.DATA!=original
        restored=isolated/'evidence'/doc.id/'asset1'/'geometry.txt'
        assert restored.read_bytes()==raw
    assert store.DATA==original and path.read_bytes()==raw
    assert not isolated.exists()


@pytest.mark.parametrize('bad',['../outside','/absolute','..','a/b','a\\b','bad\x00name'])
def test_source_filename_cannot_escape_its_private_root(tmp_path,monkeypatch,bad):
    doc,raw,path,out=fixture(tmp_path,monkeypatch);doc.evidence[0]['filename']=bad
    with pytest.raises(ValueError):sources.export([doc],out)


def test_changed_or_symlinked_source_is_not_packaged(tmp_path,monkeypatch):
    doc,raw,path,out=fixture(tmp_path,monkeypatch)
    path.write_bytes(raw+b' changed')
    with pytest.raises(ValueError,match='Změněný'):sources.export([doc],out)
    path.unlink();elsewhere=tmp_path/'external';elsewhere.write_bytes(raw);path.symlink_to(elsewhere)
    with pytest.raises(ValueError,match='opouští'):sources.export([doc],out)


@pytest.mark.parametrize('drift',['bytes','digest','duplicate','member','filename'])
def test_replay_rejects_tampered_source_index(tmp_path,monkeypatch,drift):
    doc,raw,path,out=fixture(tmp_path,monkeypatch);original=store.DATA
    index=sources.export([doc],out);files={p.name:p.read_bytes() for p in out.iterdir()}
    if drift=='bytes':files[index['files'][0]['archive_member']]+=b'x'
    elif drift=='digest':index['files'][0]['sha256']='0'*64
    elif drift=='duplicate':index['files'].append(deepcopy(index['files'][0]))
    elif drift=='member':index['files'][0]['archive_member']='../external'
    else:index['files'][0]['filename']='../external'
    with pytest.raises((ValueError,KeyError)):
        with sources.restore(index,files):pass
    assert store.DATA==original


def test_analytical_geometry_restored_offline(tmp_path,monkeypatch):
    doc,_,_,out=fixture(tmp_path,monkeypatch)
    content=b'gbXML derivative'
    sha=hashlib.sha256(content).hexdigest()
    relative=Path('projects')/doc.id/'assets'/('thermal-zones-'+sha[:16]+'.gbxml')
    original=store.DATA/relative
    original.parent.mkdir(parents=True)
    original.write_bytes(content)
    doc.penb={'inputs':[dict(key='boundaries',value={'imported_gbxml_transfer':{'source_sha256':sha}})]}
    index=sources.export([doc,doc],out)
    assert len(index['derived_geometry_files'])==1
    files={p.name:p.read_bytes() for p in out.iterdir()}
    with sources.restore(index,files) as target:
        assert (target/relative).read_bytes()==content
    files[index['derived_geometry_files'][0]['archive_member']]=b'corrupt'
    with pytest.raises(ValueError):
        with sources.restore(index,files):pass
