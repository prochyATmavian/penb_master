"""Register a complete source-owned proposal, without accepting any method.

Registration only exposes the full typed Package as an ordinary source-data
target. A separate current documented/use/whole_building Fact and reviewed
source pages are still required by the independent variant factory.
"""
from copy import deepcopy
import hashlib
import json

from pydantic import Field

from .models import Model
from .penb_pipeline_measures import Package
from . import source_data,store

VERSION='typed-penb-measures-proposal-registration-v1'
REGISTRY='measures_source_packages'
ENDPOINT='/api/projects/{project_id}/penb/measures-proposals'


class Request(Model):
    revision: int = Field(strict=True,ge=0)
    package: Package


def target(package_id):
    return '/penb/'+REGISTRY+'/'+package_id.replace('~','~0').replace('/','~1')


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def schema():
    return dict(version=VERSION,request=Request.model_json_schema(),endpoint=ENDPOINT,
        source_boundary='Package.source_basis.sha256 must identify fresh original registered asset bytes. Registration does not certify source meaning, nested normative citations, feasibility or energy results.',
        idempotence='Same ID and full typed body at the current expected revision returns the existing registration without a new revision; stale revisions always reject.',
        history='An existing ID cannot be overwritten with another body. Register a new ID; normal project revisions retain history.',
        next_step='Separately record a current documented/use/whole_building source Fact with exactly the returned registry_target and full package value, actual source_refs and reviewed source pages.',
        creates_source_fact=False,accepts_method=False,activates_calculation_case=False)


def _original_sources(document,source_sha256):
    candidates=[asset for asset in source_data.assets(document).values()
        if asset.get('sha256')==source_sha256 and asset.get('kind')!='penb_artifact']
    if not candidates:
        raise ValueError('Proposal source_basis.sha256 does not identify an original registered source asset.')
    evidence_root=(store.DATA/'evidence').resolve()
    project_root=(evidence_root/document.id).resolve()
    if not project_root.is_relative_to(evidence_root):
        raise ValueError('Proposal source project path escapes the evidence store.')
    observed=[]
    for asset in sorted(candidates,key=lambda row:row['id']):
        base=(project_root/asset['id']).resolve()
        path=(base/asset['filename']).resolve()
        if not base.is_relative_to(project_root) or not path.is_relative_to(base):
            raise ValueError('Proposal source asset path escapes its original evidence directory.')
        hasher=hashlib.sha256();size=0
        try:
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):
                    size+=len(block);hasher.update(block)
        except OSError as exc:
            raise ValueError('Proposal original source bytes are unavailable: '+asset['id']) from exc
        actual=hasher.hexdigest()
        if actual!=source_sha256:
            raise ValueError('Proposal original source bytes differ from the current registered asset hash: '+asset['id'])
        observed.append(dict(asset_id=asset['id'],filename=asset['filename'],sha256=actual,bytes_read=size))
    return observed


def record(project_id,request:Request):
    document=store.get(project_id)
    if document.revision!=request.revision:
        raise ValueError('Konflikt revizí: načtěte aktuální projekt před registrací návrhu opatření.')
    package=Package.model_validate(request.package.model_dump(mode='python'))
    value=package.model_dump(mode='json')
    observed=_original_sources(document,package.source_basis.sha256)
    penb=deepcopy(document.penb or {})
    registry=penb.get(REGISTRY,{})
    if not isinstance(registry,dict):
        raise ValueError('The measures proposal registry is not an object; retain and review its existing history.')
    existed=package.id in registry
    if existed and canonical(registry[package.id])!=canonical(value):
        raise ValueError('This measures proposal ID already has a different full body. Preserve it and use a new ID.')
    if not existed:
        registry=deepcopy(registry);registry[package.id]=value;penb[REGISTRY]=registry
        draft=document.model_copy(deep=True);draft.penb=penb
        document=store.save(draft,expected=request.revision,actor='penb-measures-proposal',
            description='PENB · registrace úplného zdrojového návrhu opatření '+package.id+' · bez výpočtu a přejímky metody')
    else:
        # A repeated read performs no save, but still rejects an intervening
        # edit and always rechecks the original source bytes above.
        current=store.get(project_id)
        if current.revision!=request.revision:
            raise ValueError('Konflikt revizí: projekt se během kontroly registrace změnil.')
        document=current
    return dict(version=VERSION,project_id=document.id,revision=document.revision,
        package_id=package.id,registry_target=target(package.id),package=value,
        package_sha256=hashlib.sha256(canonical(value)).hexdigest(),original_source_assets=observed,
        idempotent=existed,source_fact_created=False,method_acceptance_granted=False,
        calculation_case_activated=False,
        instruction='Use source_data.record separately: one current documented/use/whole_building Fact with targets exactly [registry_target] and value exactly the FULL returned package. Supply its genuine original source_refs and extracted PageReview containing the fact ID. Registration alone does not satisfy the variant source factory or activate measures_package.')
