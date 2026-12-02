"""Typed, evidence-owned active-system designs alongside the closed base model.

The heating entry of the base assessment retains distribution/emission and
fallback conversion operands. An explicitly selected CHP source replaces its
generation in the new service composer; it never becomes an installed boiler
merely because the older base schema has no CHP generator discriminator.
"""
from copy import deepcopy
import hashlib,math
from typing import Annotated,Literal

from pydantic import Field,model_validator,TypeAdapter
from .models import Model
from .penb_normative import Basis
from .penb_coil_source_models import CoilSupply
from .penb_active_ahu_annual import AnnualAHU
from . import penb_detailed_ahu_models as detailed
AHUProfile=Annotated[AnnualAHU | detailed.AnnualDetailedAHU,Field(discriminator="method")]
from .penb_chp_annual import AnnualCHP
from .penb_chp_national import NationalPolicy
from .penb_chp_alternative import CHPAlternativeProposal
from . import penb_cooling_generation as cooling
from .epb_workbench import canonical
from .penb_local_cold_main import AnnualLocalGeneration, AnnualColdStorage, ReferencePolicy
from .penb_local_heating_network import ReferencePolicy as LocalNetworkReferencePolicy
from .penb_ahu_duct_main import Network as SupplyDuctNetwork
from .penb_cooling_heat_reuse import Design as CoolingHeatReuse
from .penb_cooling_heat_allocation import Design as CoolingHeatAllocation
from .penb_cooling_heat_store import Design as CoolingHeatStore
from .penb_emission_air_boundary import Source as EmissionAirBoundary

Role=Literal['actual','classification','requirement']
METHOD='source-owned-active-systems-composition-v1'


def digest(value):return hashlib.sha256(canonical(value)).hexdigest()


class CHPNameplate(Model):
    system_id: str=Field(min_length=1,max_length=100)
    nominal_thermal_output_kw: float=Field(gt=0,le=1e6)
    nominal_gross_electric_output_kw: float=Field(ge=0,le=1e6)
    source_basis: Basis


class AHUNameplate(Model):
    system_id: str=Field(min_length=1,max_length=100)
    nominal_supply_flow_m3_h: float=Field(gt=0,le=1e9)
    nominal_heating_output_kw: float | None=Field(default=None,gt=0,le=1e6)
    nominal_cooling_output_kw: float | None=Field(default=None,gt=0,le=1e6)
    nominal_humidifier_input_kw: float | None=Field(default=None,gt=0,le=1e6)
    source_basis: Basis


class CHPBackup(Model):
    heating: Literal['absent','base_heating_source']
    humidity: Literal['absent','base_heating_source']
    dhw: Literal['absent','base_DHW_source']
    source_basis: Basis


class ActiveSystems(Model):
    method: Literal['source-owned-active-systems-composition-v1']
    ahu: dict[Role,AHUProfile]=Field(default_factory=dict)
    coil_supplies: dict[Role,list[CoilSupply]]=Field(default_factory=dict)
    chp: dict[Role,AnnualCHP]=Field(default_factory=dict)
    # Revalidated using the actual national policy model, never arbitrary
    # caller credit/factor/approval booleans. Separate schema is published.
    chp_national: dict[Role,NationalPolicy]=Field(default_factory=dict)
    chp_nameplates: dict[Role,CHPNameplate]=Field(default_factory=dict)
    ahu_nameplates: dict[Role,AHUNameplate]=Field(default_factory=dict)
    chp_backup: dict[Role,CHPBackup]=Field(default_factory=dict)
    # Proposed H comparisons are distinct from installed actual/reference
    # sources. Empty preserves the original transport and source identities.
    alternative_chp: dict[str,CHPAlternativeProposal]=Field(default_factory=dict,
        exclude_if=lambda value:not value)
    local_generation: dict[Role,AnnualLocalGeneration]=Field(default_factory=dict,
        exclude_if=lambda value:not value)
    cold_storage: dict[Role,AnnualColdStorage]=Field(default_factory=dict,
        exclude_if=lambda value:not value)
    local_cold_reference: dict[Role,ReferencePolicy]=Field(default_factory=dict,
        exclude_if=lambda value:not value)
    local_generation_network:dict[Role,list[AnnualLocalGeneration]]=Field(default_factory=dict,
        exclude_if=lambda value:not value)
    local_network_dispatch_basis:Basis | None=Field(default=None,exclude_if=lambda value:value is None)
    local_network_reference:dict[Role,LocalNetworkReferencePolicy]=Field(default_factory=dict,
        exclude_if=lambda value:not value)
    supply_ducts:dict[Role,SupplyDuctNetwork]=Field(default_factory=dict,exclude_if=lambda value:not value)
    cooling_heat_reuse: CoolingHeatReuse | None=Field(default=None,exclude_if=lambda value:value is None)
    cooling_heat_allocation: CoolingHeatAllocation | None=Field(default=None,exclude_if=lambda value:value is None)
    cooling_heat_storage: CoolingHeatStore | None=Field(default=None,exclude_if=lambda value:value is None)
    emission_air_boundary: EmissionAirBoundary | None=Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def roles_and_policies(self):
        if self.emission_air_boundary is not None and not detailed.selected(self.ahu.get('actual')):
            raise ValueError('Ekvivalentní emisní teplota potřebuje skutečnou podrobnou VZT a její dosažené porty.')
        if sum(value is not None for value in (self.cooling_heat_reuse,self.cooling_heat_allocation,self.cooling_heat_storage))>1:
            raise ValueError('Jeden chladič nesmí mít dva nezávislé rozpočty využití stejného odpadního tepla.')
        heat_reuse = self.cooling_heat_reuse or self.cooling_heat_allocation or self.cooling_heat_storage
        if heat_reuse is not None:
            actual=self.ahu.get('actual')
            if not detailed.selected(actual) or heat_reuse.source_system_id not in {d.physical_device_id for d in actual.devices}:
                raise ValueError('Využití tepla potřebuje vlastní hodnocenou podrobnou jednotku, nikoli referenci nebo kopii místnosti.')
        if self.supply_ducts:
            if set(self.supply_ducts)!=set(self.ahu):raise ValueError('Každá role VZT potřebuje vlastní doloženou potrubní síť; skutečná síť se automaticky nekopíruje do referencí.')
            for role,network in self.supply_ducts.items():
                if detailed.selected(self.ahu[role]):raise ValueError("Podrobná jednotka již vlastní své fyzické rozvody; druhá potrubní vrstva potřebuje vlastní společnou metodu.")
                if network.role!=role or network.physical_input_sha256!=self.ahu[role].physical_input_sha256 or network.services_sha256!=self.ahu[role].services_sha256:
                    raise ValueError('Potrubní síť a předřazená jednotka nemají stejnou původní roli a fyzické/provozní zadání.')
                if network.period_id!=self.ahu[role].period_id or any(p.supply_zone_id not in {z.zone_id for z in self.ahu[role].zones} for p in network.paths):
                    raise ValueError('Potrubí potřebuje stejné provozní období a skutečné větve předřazené VZT.')
                groups={g.physical_device_id:g for g in self.ahu[role].central_groups or []}
                for trunk in network.shared_trunks or []:
                    g=groups.get(trunk.physical_central_device_id)
                    if g is None or not set(trunk.served_supply_zone_ids)<=set(g.room_ids):
                        raise ValueError('Společný kmen potřebuje vlastní skutečné centrální zařízení se stejnými větvemi.')
        if not self.ahu and not self.chp and not self.local_generation and not self.cold_storage and not self.local_generation_network:raise ValueError('An active-system request must name an actual installed source.')
        if self.local_generation_network:
            if self.local_generation or self.cold_storage or self.ahu or self.chp:
                raise ValueError('The local-device network has its own source composition; it cannot duplicate single-device/active-AHU/CHP dispatch.')
            devices=self.local_generation_network.get('actual',[])
            if set(self.local_generation_network)!={'actual'}or not devices or len(devices)>100:
                raise ValueError('Local-device network requires1–100 actual devices, never copies in prescribed references.')
            if len({d.system_id for d in devices})!=len(devices)or any(d.role!='actual'for d in devices):
                raise ValueError('Physical local device IDs and actual operating budgets must be unique.')
            if self.local_network_dispatch_basis is None or 'classification'not in self.local_network_reference or set(self.local_network_reference)-{'classification','requirement'}:
                raise ValueError('Local network needs sourced priority and independent applicable reference policies.')
        elif self.local_network_reference or self.local_network_dispatch_basis is not None:
            raise ValueError('Local-network control/reference inputs belong to an absent local-device network.')
        if self.local_generation or self.cold_storage:
            if self.ahu or self.chp:
                raise ValueError('Local/cold sources and active AHU/CHP require a separate joint source composition.')
            if set(self.local_generation)-{'actual'} or set(self.cold_storage)-{'actual'}:
                raise ValueError('The actual local generator and cold store must not be copied into prescribed Czech references.')
            if 'classification' not in self.local_cold_reference or set(self.local_cold_reference)-{'classification','requirement'}:
                raise ValueError('Local/cold sources need separate explicit prescribed-reference policies.')
        elif self.local_cold_reference:
            raise ValueError('A local/cold reference policy belongs to an absent source family.')
        for ident,proposal in self.alternative_chp.items():
            if ident!=proposal.assessment_id or 'actual' not in self.chp:
                raise ValueError('A CHP upgrade needs its named assessment and an actual source baseline.')
            if proposal.after_chp.system_id==self.chp['actual'].system_id:
                raise ValueError('An upgrade proposal must name its own separately sourced candidate system.')
            current=self.chp['actual']
            if (proposal.after_chp.physical_input_sha256!=current.physical_input_sha256 or
                    proposal.after_chp.services_sha256!=current.services_sha256):
                raise ValueError('An H upgrade must belong to the same compiled actual origin as its current CHP baseline.')
        if set(self.coil_supplies)!={role for role,p in self.ahu.items()if not detailed.selected(p)}:
            raise ValueError('Every AHU role needs its own exact coil-to-source mapping.')
        for role,p in self.ahu.items():
            if p.role!=role:raise ValueError('AHU belongs to another assessment role.')
            if detailed.selected(p):continue
            ids=[r.zone_id for r in self.coil_supplies[role]]
            if len(set(ids))!=len(ids) or set(ids)!={z.zone_id for z in p.zones}:
                raise ValueError('Each actual AHU room must map to exactly one explicit source boundary.')
            if role!='actual' and any(r.cooling_method not in {'CZ-reference-constant-EER','absent_no_cooling_or_dehumidification'} for r in self.coil_supplies[role]):
                raise ValueError('Actual compressor curves cannot silently become reference equipment.')
        if set(self.chp_national)!=set(self.chp):
            raise ValueError('Each CHP role needs its own sourced national accounting policy.')
        if self.chp:
            for role,p in self.chp.items():
                if p.role!=role:raise ValueError('CHP belongs to another assessment role.')
                if self.chp_national[role].assessment_role!=role:raise ValueError('National CHP policy belongs to another role.')
        if set(self.chp_backup)-set(self.chp):raise ValueError('A backup declaration belongs to an absent CHP source.')
        for group,profiles in [('chp_nameplates',self.chp),('ahu_nameplates',self.ahu)]:
            for role,item in getattr(self,group).items():
                if role not in profiles or item.system_id!=profiles[role].system_id:
                    raise ValueError('The documentary nameplate belongs to an absent or different physical system.')
                if group=='ahu_nameplates':
                    if detailed.selected(profiles[role]):
                        raise ValueError('Podrobná VZT potřebuje vlastní documentary_rating konkrétní fyzické jednotky, nikoli nejednoznačný společný štítek systému.')
                    groups=profiles[role].central_groups or []
                    if len(groups)==1 and groups[0].recirculation is not None and set(groups[0].room_ids)=={z.zone_id for z in profiles[role].zones}:
                        if not math.isclose(item.nominal_supply_flow_m3_h,groups[0].recirculation.nominal_supply_flow_m3_h,rel_tol=1e-12,abs_tol=1e-12):
                            raise ValueError('Documentary nameplate flow contradicts the one actual recirculated central product.')
        return self


OWNERS={'ahu':'ventilation','coil_supplies':'ventilation','chp':'heating','chp_national':'heating',
    'chp_nameplates':'heating','ahu_nameplates':'ventilation','chp_backup':'heating',
    'alternative_chp':'heating','local_generation':'heating','cold_storage':'cooling',
    'local_cold_reference':'heating','local_generation_network':'heating',
    'local_network_dispatch_basis':'heating','local_network_reference':'heating','supply_ducts':'ventilation',
    'cooling_heat_reuse':'ventilation','cooling_heat_allocation':'ventilation','cooling_heat_storage':'ventilation'}


def validate_sidecar(group,value):
    """Validate a source record before saving, including small payloads."""
    if not isinstance(value,dict) or not value:raise ValueError('pipeline_systems must be a nonempty typed object.')
    if set(value)-set(OWNERS) or any(OWNERS[k]!=group for k in value):
        raise ValueError('Active-system data belong to their ventilation/heating evidence owner.')
    for key,values in value.items():
        if key=='cooling_heat_reuse':CoolingHeatReuse.model_validate(values);continue
        if key=='cooling_heat_allocation':CoolingHeatAllocation.model_validate(values);continue
        if key=='cooling_heat_storage':CoolingHeatStore.model_validate(values);continue
        if key=='alternative_chp':
            if not isinstance(values,dict) or not values:
                raise ValueError('An H upgrade needs explicit named source proposals.')
            for ident,payload in values.items():
                if CHPAlternativeProposal.model_validate(payload).assessment_id!=ident:
                    raise ValueError('The source H upgrade and assessment identity differ.')
            continue
        if key=='local_network_dispatch_basis':Basis.model_validate(values);continue
        if key=='local_generation_network':
            if not isinstance(values,dict)or set(values)!={'actual'}or not isinstance(values['actual'],list)or not 1<=len(values['actual'])<=100:
                raise ValueError('Local-network sidecar requires1–100 explicitly actual device designs.')
            for device in values['actual']:
                if AnnualLocalGeneration.model_validate(device).role!='actual':raise ValueError('Local network cannot inherit actual products in references.')
            continue
        if not isinstance(values,dict) or not values or set(values)-{'actual','classification','requirement'}:
            raise ValueError('Each active subsystem needs explicit current assessment roles.')
        for role,payload in values.items():
            if key in {'ahu','chp'}:
                item=(TypeAdapter(AHUProfile).validate_python(payload)if key=='ahu'else AnnualCHP.model_validate(payload))
                if item.role!=role:raise ValueError('Evidence subsystem and named role do not match.')
            elif key=='coil_supplies':
                if not isinstance(payload,list):raise ValueError('Coil sources must be an explicit list.')
                for row in payload:CoilSupply.model_validate(row)
            elif key in {'chp_nameplates','ahu_nameplates'}:
                (CHPNameplate if key=='chp_nameplates' else AHUNameplate).model_validate(payload)
            elif key=='chp_backup':CHPBackup.model_validate(payload)
            elif key=='local_generation':
                if AnnualLocalGeneration.model_validate(payload).role!=role:raise ValueError('Local generator role differs from its source record.')
            elif key=='cold_storage':
                if AnnualColdStorage.model_validate(payload).role!=role:raise ValueError('Cold-storage role differs from its source record.')
            elif key=='local_cold_reference':ReferencePolicy.model_validate(payload)
            elif key=='local_network_reference':LocalNetworkReferencePolicy.model_validate(payload)
            elif key=='supply_ducts':
                if SupplyDuctNetwork.model_validate(payload).role!=role:raise ValueError('Potrubní síť patří jiné roli zdrojového záznamu.')
            else:
                from .penb_chp_national import NationalPolicy
                NationalPolicy.model_validate(payload)


def recorded(doc):
    from . import penb,store
    from .penb_pipeline_sources import _name
    raw={};bindings=[]
    for index,row in enumerate((doc.penb or {}).get('inputs',[])):
        payload=(row.get('value') or {}).get('pipeline_systems')
        if payload is None:continue
        if row.get('status') not in penb.ACCEPTED:
            raise ValueError('An unknown/conflicting active-system record cannot supply calculation operands.')
        validate_sidecar(row['key'],payload)
        if not row.get('source_refs'):raise ValueError('Active-system designs require registered original evidence files.')
        for ref in row['source_refs']:
            asset=next((a for a in doc.evidence if a['id']==ref['asset_id']),None)
            if asset is None:raise ValueError('An active system points to missing building evidence.')
            root=(store.DATA/'evidence').resolve()
            path=root/_name(doc.id)/_name(asset['id'])/_name(asset['filename'])
            if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=asset['sha256']:
                raise ValueError('An active-system original file changed after intake.')
        for key,value in payload.items():
            if key in raw and raw[key]!=value:raise ValueError('Active-system source records conflict.')
            raw[key]=deepcopy(value)
        bindings.append(dict(group=row['key'],path=f'/penb/inputs/{index}/value/pipeline_systems',
            payload_sha256=digest(payload),source_refs=deepcopy(row['source_refs'])))
    if not raw:return None,[]
    return ActiveSystems.model_validate(dict(method=METHOD,**raw)),bindings


def selection(doc,supplied):
    current,bindings=recorded(doc)
    if supplied is not None and (current is None or supplied.model_dump(mode='json')!=current.model_dump(mode='json')):
        raise ValueError('Active-system request differs from current source-owned intake; save evidence inputs first.')
    return current,bindings


def workflow(doc,report):
    """Extend only the exact intake cases now implemented by this composer."""
    active,bindings=recorded(doc)
    if active is None:return report,None
    result=deepcopy(report);pending=[];handled=[]
    for row in result['engine']['unsupported_inputs']:
        if row.get('group')=='humidity' and row.get('path')=='humidity.installed' and 'actual' in active.ahu:
            profile=active.ahu['actual']
            installed=(detailed.humidity_installed(profile)if detailed.selected(profile)else any(z.humidifier is not None or z.cooling_coil is not None for z in profile.zones))
            if not installed:
                raise ValueError('Declared humidity equipment has no actual active treatment path.')
            handled.append(row)
        else:pending.append(row)
    result['engine']['unsupported_inputs']=pending
    result['active_systems_intake']=dict(source_bindings=bindings,
        active_systems_sha256=digest(active.model_dump(mode='json')),handled_legacy_engine_limits=handled,
        can_issue=False,calculation_methods_accepted=False)
    if result['building_inputs']['complete'] and not pending:
        from .penb_assessment_models import Assessment
        cfg=Assessment.model_validate(result['calculation']['draft'])
        result['calculation']['configuration']=cfg.model_dump(mode='json')
        result['calculation']['ready_for_working_preview']=True
    return result,active
