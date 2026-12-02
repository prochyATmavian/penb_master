"""Versioned evidence -> legal scope -> annual cases -> unsigned document.

No cached PASS, supplied vendor total or client approval boolean is consumed.
The source-bound request is replayable; incomplete methods remain explicit
engine blockers rather than questions asking the owner to supply a formula.
"""
from copy import deepcopy
from functools import cache
import gzip
import hashlib
import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from typing import Literal
import zipfile

from pydantic import Field
from .models import Model
from .penb_assessment_models import Assessment, PreviewRequest
from . import penb_legal_scope as legal, penb_pipeline_measures as measures
from .penb_pipeline_technologies import AnnualCooling
from .penb_pipeline_district import BeforeState
from .penb_active_systems import ActiveSystems
from .penb_solar_thermal_hourly import System as SolarThermalSystem
from . import penb,penb_workflow,penb_assessment,penb_project_adapter,store
from .epb_workbench import canonical,sha

VERSION='penb-evidence-to-document-pipeline-2026-10-28-v1'
# A disk fingerprint must never label an older already-imported process as
# a newer implementation after a concurrent agent edited Python files.
PROCESS_SOURCE_HASHES={p.name:sha(p) for p in sorted(Path(__file__).parent.glob('*.py'))}


class Request(Model):
    revision: int = Field(strict=True,ge=0)
    configuration: Assessment | None = None
    legal_scope: legal.Request
    measures_package: measures.Package | None = None
    cooling_profiles: dict[Literal['actual','classification','requirement'],AnnualCooling] | None = None
    before_state: BeforeState | None = None
    active_systems: ActiveSystems | None = None
    solar_thermal: SolarThermalSystem | None = Field(default=None,exclude_if=lambda value:value is None)
    alternative_study_id: str | None = Field(default=None,exclude_if=lambda value:value is None,
        min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9_-]+$')


class RunRequest(Request):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _bind_protocol_review(protocol,readiness):
    """Publish the fresh case decision without promoting document-only checks."""
    protocol['case_readiness']=readiness['method_review']
    protocol['can_generate_complete_unsigned_penb']=readiness['can_generate_complete_unsigned_penb']
    from . import penb_section_e_acceptance
    penb_section_e_acceptance.mark_annual_available(protocol,readiness['method_review'].get('section_E_reporting_review') or {})
    if readiness['can_generate_complete_unsigned_penb']:
        protocol['calculation_acceptance_status']='verified_for_this_declared_used_method_chain'
        for row in protocol['sections']:
            if row['id'] not in ['A','J','K']:
                row.update(calculation_validated=True,
                    calculation_status='verified_for_this_declared_used_method_chain',
                    status='unsigned_data_and_used_methods_verified')


def implementation():
    files={p.name:sha(p) for p in sorted(Path(__file__).parent.glob('*.py'))}
    if files!=PROCESS_SOURCE_HASHES:
        raise ValueError('Zdrojový kód se od spuštění serveru změnil; před novým výpočtem restartujte lokální RE:BUILD.')
    # Model serialization participates in native input hashes. Older cores
    # can ignore exclude_if and add null fields even with identical sources,
    # Python and numerical libraries; reject that runtime before a replay.
    import pydantic,pydantic_core
    runtime=deepcopy(penb_assessment.RUNTIME)
    runtime.update(pydantic=pydantic.__version__,pydantic_core=pydantic_core.__version__)
    return dict(sha256=digest(dict(files=files,runtime=runtime)),files=files,runtime=runtime)


STEPS=[('intake','Doklady, skutečná geometrie a původ vstupů'),
    ('legal_scope','Účel, stav a rozsah hodnocení'),('compile','Převod do typovaného tepelného modelu'),
    ('references','Samostatná klasifikační a případná požadavková reference'),
    ('annual_balance','Hodinový přepočet a vratné teplo soustav'),
    ('measures','Společný přepočet doloženého souboru opatření'),
    ('method_acceptance','Čerstvé ověření každé skutečně použité metody'),
    ('document_content','Úplnost protokolu A–K a grafické části'),
    ('export','Nepodepsané PDF, pracovní XML a reprodukční balíček')]


def schema():
    from . import penb_measures_proposals
    from . import penb_solar_thermal_hourly
    return dict(version=VERSION,request=Request.model_json_schema(),run=RunRequest.model_json_schema(),
        measures_proposal_registration=penb_measures_proposals.schema(),
        solar_thermal=penb_solar_thermal_hourly.contract(),
        steps=[dict(id=k,title=t) for k,t in STEPS],legal=legal.contract(),
        input_boundary='Prepared, source-bound geometry and technical data from extraction and specialist; raw documents are evidence, not executable instructions.',
        coverage=dict(used_method_chain_must_be_reaccepted_for_each_case=True,
            component_implementation_is_not_annual_method_acceptance=True,
            local_heating_network='Source-owned independent actual devices on one retained multi-zone thermal network; ordered per-room fallback, one device budget, actual fuel/auxiliary/recovery and independent prescribed references. A declared PV-only battery can serve the auxiliary electricity; active AHU/CHP/cold-storage/preheater composition is separately guarded.',
            delivered_carriers='Current Annex3 purchased combustible/electric/heat inputs, including LPG/oil/solid fossil/renewable-over80-SZTE and sourced waste heat. Ambient and onsite solar remain producer outputs; category eligibility and efficiency are independent sourced inputs.',
            selected_new_cooling_main_scope='One directly served room; water-CONST/CONST or single DX; explicit before-operation dispatch; capacity shortfall rejected; no active AHU or simultaneous preheater.',
            CHP='Source-bound annual heat-led NG plant, explicit capacity/backup, physical fuel/heat/electricity and service/export books; Czech statutory allocation choice is a separate current-source gate.',
            district_network='Selected network/CHP indicator component; Czech delivered-heat category and weighting remain separate source choices.',
            active_AHU_and_humidity='Source-owned role-specific attained supply/moisture states, room heat fixed point and coil/source/service books; selected single-zone methods are freshly reviewed and H/C/dehumidification references remain separately gated.',
            detailed_leaky_AHU='Opt-in source-bound-detailed-leaky-AHU-annual-v1 owns genuine rooms, physical unit networks/coils/supply-extract fans and generation-to-coil source maps. Overlapping units add actual flows before each isolated-room pressure/water balance, retaining independent natural background. Current native heat, M2 need view, separate M5 source energy, no-gain fresh prediction and physical-device G are connected for source-owned all-outdoor units with explicitly selected no-recovery, plate, rotary or liquid-loop recovery and optional source ground preheat; unimplemented internal leakage/layout/control combinations remain guarded. Separate normative_generation_loss adds signed Eq85/86 no-HR casing-conduction/leakage M2 heat with own SI units/recipient temperature, corrected unit flows and an explicit standardized M5 moisture cut; its derived own-temperature conductance is implicit in both native thermal matrices without a fictitious airflow; it cannot be superimposed on physical external_casing_leakage. Actual per-fan manufacturer efficiency/pressure functions and source-owned SYS_TYPE/FAN_CTRL apply printed11/72–75; real terminal/design part-load drives MIN_PRES, and actual product functions cannot overwrite the independent prescribed Czech reference. Actual source-owned ground_air_preheater uses the same climate/whole-unit flow, AnnexC input provenance and separate condensate drain before unit treatment; bypass water mixing is explicitly sourced and printedC5 dimensional interpretation is not silently corrected. Actual source-owned heat_recovery adds plate39a/40-43/45c/77, own current return and conserved exhaust, source direct46 or explicit controlled39/indirect48 interpretation. Actual upstream ETA/downstream SUP fan heat stays in the same two-fan book; ground state precedes recovery. Printed48c and a source-declared exhaust-capacity interpretation are distinct, not silently corrected; phase/frost/capacity shortfalls remain requirements. Actual tight rotary heat_recovery additionally evaluates own AnnexD1/D5-D10 corrections and sensible/latent77, takes recovered water from the same real exhaust, and counts own rotor88a motor time once alongside the same fan/control books. NO_CTRL and an explicit defining-D1 real-root speed controller are distinct from the unmodified printedD3 diagnostic; zero-speed exchange is a sourced physical boundary. Crossleak/carryover/purge, unhandled condensate/ice, further layouts and independent Czech method acceptance stay separate. Actual PUMP_CIRC liquid-loop source adds own capacity, explicit Wh/m3 versus kWh/m3 pump data and signed88b/minimum part-load, an enabled schedule and one auxiliary budget. Optional own recovery_fan_pressure_allocation89 for any HR type is a subset of the already-owned fan72 electricity, not another purchased input or aux87; documentary design pressures must match the same product. An explicitly source-owned normative_M5_ports exterior boundary retains the same prescribed supply/energy/total-water equations while not claiming attained exhaust phase/temperature; dry exhaust extrapolations are diagnostic, not physical acceptance. The original dry physical boundary and all actual supply, occupied-room, available-water and product applicability requirements remain enforced. Own source temperature controllers29a CONST,29b current-weather ODA_COMP with explicit printed-additive versus separately sourced reviewed multiplication (unlabelled prior multiplication remains explicitly LEGACY/review-required, not an official correction) and29c genuine M5-5 LOAD_COMP requests derive coil/upstream targets from the same actual fan heat. Explicit no-actuator NO_CTRL derives attained supply from weather/ground/recovery/fan with no fictitious temperature requirement; further humidity-actuator and load-side derivation domains remain separate. Legacy sourced8760 target inputs and equations remain unchanged. Own plate INDIRECT_PREHEAT source adds literal47b/49 and a separately rated/capacity/runtime-limited direct-electric90 before recovery, currently all-outdoor without ground preheat or joint rotary/liquid controls. Physical free recovery and bought preheat are separate from the before-frost formal77 quantity; the same electricity90 enters ventilation87 once, not M3 heat again. Current preheater return-temperature derivative is chained into own-temperature M2 feedback, and actual frost-target shortfall remains a requirement. Own ETA-downstream fan layout31b additionally applies to plate/rotary/liquid cores with a separately owned downstream heat fraction and zero upstream fraction: this heat goes only to exhaust, not to supply/47b/77; same fan72 electricity and89 subset remain unchanged. Physical exhaust-after-fan sensible state and modular dry diagnostic are distinct, with no fabricated state at zero extract. Further functional domains and independent current Czech reference acceptance remain open. Actual standalone non-electric steam source82 routes one purchased carrier to humidity before existing PV/CHP accounting, separately owns capacity/runtime/energy basis and any documented product ratio, and does not divide direct82 by efficiency again. Solar/shared producers, conditioned-room generator losses and independent reference remain separate. Explicit actual NO_CTRL independent steam/adiabatic humidification without temperature coils has no external setpoint but retains unmet internal53a/67a reheat; actual65/66 air, water, pump/steam and native heat are not replaced by an ideal heater. Own non-rotating OTHER product adds actual velocity43 manufacturer function45b, moisture44 and latent77 from the same extract water. Selected M5 source includes the frost-free domain and explicit DIRECT, INDIRECT_BYPASS and INDIRECT_PREHEAT branches under the own OTHER frost boundary; the source does not infer AnnexD, extra rotor/pump electricity, actual exterior phase or independent reference. Explicit M5 B8 coil intermediate approximation keeps original incoming/final SUP physical checks and strict default path; owned reference role/choice is separate. Actual source-declared NOCTRL53a M4 total-exchange80 modulation retains unmet54 and internal67, actual capacity/fluid versus requested61, without relabeling53b or inferring a normative default.',
            prescribed_recovery_controls34_50='Own actual standardized M5 recovery_flow_correction connects25/26,35c and36/37/38 to the same source fan, room/native, water, coil/carrier and G/PDF books. The same nonunit35 factor is also used in core41/43 and rotaryD8/D9, including the real speed precontroller. An explicit owned controlled34/36b interpretation converts the post-state request to the actual core39 port; a capability probe is not second77/88/90 energy or water. Actual extract51/52 versus formal50 keeps attained free cooling and any residual served only by a real downstream cooler. Actual raw core SUP_hr before36 and its total selected-branch derivative, including the controlled39 request chain, enter the same own-temperature85 feedback. Explicit B5/product coefficients and fan layouts are retained; no intentional RCA, microscopic physical purge/exhaust-phase claim or inherited Czech reference is inferred. Independent interpretation/normative acceptance stays separate.',
            active_multizone_moisture='Independent zonal all-outdoor AHUs and sourced passive rooms on the actual balanced bidirectional/directed native graph; ISO52016 previous-hour donor water, retained same physical partitions including D2 signed supply, separate delayed-water-reservoir balance. Optional current-native EN16798-7 incoming pressure mass converted through ISO water density without a duplicate sensible stream. Optional central_groups bind one physical balanced all-outdoor tight-duct device to real room branches with a single shared capacity, common return/supply and sourced humidity controller; recirculation/leak/duct-exchange variants retain explicit guards. No new normative acceptance from source hashes.',
            ground_indirect_frost_preheat='Explicit source_owned_ground_ODApreh_before_frost_actual_inlet_power_separate_literal90_quantity owns real ground output, same upstream fan, bounded47/90 and plate or owned liquid-loop39/77/88b. Literal outside-reference90 stays separate from actual electricity above attained ground/fan inlet; prescribed76 and original C1 are retained independently for f1 or owned35/38. Actual condensate/bypass/runtime, source/carrier/native/no-gain/G/PDF remain owned; no rotor, intentional RCA or inherited Czech reference is inferred.',
            liquid_loop_indirect_preheat='Own controlled_liquid_loop plus documented INDIRECT_PREHEAT47/90 connects the same real air heater, return/request derivatives and pump88b. Source explicitly separates maximum_free_recovery_output_kw from the normative maximum_recovery_output_kw operand for formal77/88b; unmet limits remain requirements. Actual formal77 includes bought preheat for88b, but that input is not free exchanger transfer or a second M2/M3 purchase. Same native/source/carrier/no-gain/G/PDF and retained defaults; no air-bypass48c, rotary/ground combination or inherited Czech reference is inferred.',
            prescribed_M5_energy_35_38='Same owned minimum35 in47b/48c effective-exhaust ratio, actual38 in prescribed76/77 and pump88b; electric preheater actual inlet/capacity/90 use attained38. G/PDF retain base producer/water cuts separately and raw core-before36 for77/85. Intentional RCA has its own35a/b branch requirements and79; absent RCA remains zero. No second M2/M3 heat, fan electricity or copied reference is inferred.',
            prescribed_RCA_FIX_VARIABLE_B5='Owned FIX35b or VARIABLE35a verified against the same actual duct distribution and original M5-5 demand, combined once with B.5 in25/26 and41/43. Printed34/36b requests remain separate from attained38/39; unmet controller demand goes only to real downstream equipment. Zero core bypasses singular34a/41/47. Capacity-limited47/38 closes locally without re-running the building. Actual and both independent reference roles retain one carrier/source book throughModule6.',
            controlled_OTHER45b='Own source-bound nonrotating controlled-bypass OTHER product uses a documented bilinear manufacturer45b function of the same actual39 air path and velocity43, with bounded actual enteringT/x and no extrapolation. Full source curve may be supplied once by the joint grid; no guessed proportional thermal-to-moisture bypass factor, AnnexD motor or extra water is added. Actual44/77/native/coil/carrier/G/PDF remain the same source book. This documented frost-free product does not infer a frost-specific moisture function or independent Czech reference.',
            cooling_rejection_receivers='One existing condenser book: fixed fractions, documented DHW-first equal useful coverage with unequal efficiencies, an existing paired-emission common header before the backup, or explicitly prioritized local sources. Source-owned waste heat can feed one existing heater of the same solar MethodA tank under declared collector/heater priority, real availability and supply-temperature bounds. Accepted store input is counted once; actual recovery is not inherited by either reference. A source-bound service_handoff connects the same solar MethodA store before unchanged paired emission/distribution headers, with an admissible supply-temperature boundary, or before a named downstream CHP and installed backup. Store charging and downstream CHP never share the same physical source budget. Actual and both prescribed reference roles retain separate plant inputs.',
            all_building_and_system_combinations_supported=False,
            upstream_frost_return='Source-documented diversion before extract recovery into supply before recovery. Actual unequal core flows and attained exhaust frost limit. Includes fixed or variable-speed rotor, fixed or controlled OTHER and fixed or controlled liquid loop with documented mixed-inlet applicability. The rotor D2 prefrost input is distinct from the actual mixed inlet. Controlled OTHER uses attained 39 and a documented 45b map on that mixed inlet or informative B.7 zero. Liquid loop owns its 88b basis on actual whole core flow and transferred heat. Actual auxiliary is included once.',
            balanced_recirculation_frost='Actual central tight balanced post-recovery recirculation with fixed or controlled dry core, FIX or VARIABLE outdoor control, documented DIRECT, controlled INDIRECT_BYPASS or bounded electric INDIRECT_PREHEAT. Controlled preheat solves the attained 38 fraction and inlet jointly. Fresh core flow and whole extract before diversion are separate; 77 and 79 are reported separately and electricity90 is counted once in ventilation.',
            OTHER_frost_control='OTHER supports explicit informative B.7 zero moisture or a separately sourced frost-domain product map with documented A.7 selection. Owned 34 and 39 use the same 46–49 protection, attained frost inlet for the map and pre-frost humidity for 44. Electricity90 is purchased once.',
            rotary_indirect_preheat='Owned ROT_NH, ROT_HYG and ROT_SORP with bounded electric47/90 distinguish printed D.2 ODApreh before frost from attained inlet for actual39/44. D.5 uses outdoor temperature and humidity. The source owns 34 and fixed or defining-D.1 speed control, with no invented NO_CTRL setpoint. Real preheater and rotor88a electricity enter the same annual ventilation account once; actual supply and exterior phase requirements remain enforced.',
            vendor_equivalence_is_not_granted_by_E2E_test_counts=True),
        policy=dict(norms_before_vendor_matching=True,closed_calculation_modules_reused=True,
            automatic_research_scenarios=False,implicit_heat_pump_COP=False,
            combined_measures_recompiled=True,unchanged_geometry_for_measures=True,
            source_intake_matches_consumed_configuration=True,client_approval_flags=False,
            ENEX_schema_verification='active_required',ENEX_submission='TODO_deferred_by_user',can_issue=False),
        endpoints=dict(state='/api/projects/{project_id}/penb/pipeline',
            prepare_active_inputs='/api/projects/{project_id}/penb/pipeline/prepare-active-inputs',
            preview='/api/projects/{project_id}/penb/pipeline/preview',run='/api/projects/{project_id}/penb/pipeline/run',
            files='/api/projects/{project_id}/penb/pipeline/files/{job_id}/{filename}'))


def _configuration(body,workflow):
    raw=workflow['calculation'].get('configuration')
    supplied=body.configuration
    cfg=supplied or (Assessment.model_validate(raw) if raw else None)
    if cfg is None:return None,False
    cfg=cfg.model_copy(deep=True)
    # A derived legal route comes from the separately source-bound request,
    # never a guessed building name or a relaxed vendor convention.
    legal_review=legal.evaluate(body.legal_scope)
    expected=legal_review['requirement_route']
    if cfg.requirement_route is None and expected is not None:
        from .penb_requirements import Route
        cfg.requirement_route=Route.model_validate(expected)
    if cfg.requirement_exemption_scope is None and legal_review['statutory_requirement_exemption']:
        cfg.requirement_exemption_scope=body.legal_scope.model_copy(deep=True)
    if raw is None:return cfg,False
    original=Assessment.model_validate(raw)
    if original.requirement_route is None and expected is not None:original.requirement_route=cfg.requirement_route
    if original.requirement_exemption_scope is None and legal_review['statutory_requirement_exemption']:
        original.requirement_exemption_scope=cfg.requirement_exemption_scope
    return cfg,original.model_dump(mode='json')==cfg.model_dump(mode='json')


def preview(doc,body:Request,*,evidence_workflow=None):
    public, _, _ = _prepare_run(doc,body,evidence_workflow=evidence_workflow)
    return public


def _prepare_run(doc,body:Request,*,evidence_workflow=None):
    """Validate source bindings and hand the worker its private prepared cases."""
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí pipeline PENB.')
    body=Request.model_validate(body.model_dump(mode='python',exclude={'preview_sha256'}))
    legal_review=legal.evaluate(body.legal_scope)
    if legal_review['workflow_disposition'] in {'prepare_unit_invoice_bundle','resolve_unit_invoice_bundle'}:
        blockers=[dict(id=r['code'],scope='legal_scope',reason=r['reason']) for r in legal_review['blockers']]
        if body.legal_scope.building_id!=doc.id:
            blockers.append(dict(id='legal_building_binding',scope='building_input',reason='Právní zadání patří jiné budově.'))
        if any(getattr(body,key) is not None for key in ('configuration','measures_package','cooling_profiles','before_state','active_systems','solar_thermal','alternative_study_id')):
            blockers.append(dict(id='unit_invoice_calculation_conflict',scope='legal_scope',reason='Dokladový postup vyúčtování se nepředává společně s požadavkem na energetický výpočet.'))
        current=implementation()
        signature=digest(dict(version=VERSION,project_id=doc.id,revision=doc.revision,
            request=body.model_dump(mode='json'),implementation=current['sha256']))
        return (dict(version=VERSION,project_id=doc.id,revision=doc.revision,preview_sha256=signature,
            implementation_sha256=current['sha256'],configuration=None,legal_scope=legal_review,
            legal_binding=None,before_state_review=None,operand_source_binding_verified=False,
            evidence_workflow=None,assessment_preview=None,document_questions=[],blockers=blockers,
            questions=[dict(scope='building_input',path='legal_scope.'+r['field'],question=r['reason']) for r in legal_review['missing_inputs']],
            ready_to_calculate=False,ready_for_documentary_bundle=legal_review['ready_for_documentary_bundle'] and not blockers,
            documentary_bundle=legal_review['unit_invoice_bundle'],
            calculation_methods_accepted=False,can_issue=False,
            stages=[dict(id=k,title=t,status='documentary_path_no_energy_calculation' if k in {'intake','legal_scope'} else 'not_applicable_to_invoice_bundle') for k,t in STEPS]), None, None)
    from . import penb_active_systems
    if evidence_workflow is None:
        evidence_workflow=penb_workflow.report(doc)
    workflow,active_systems=penb_active_systems.workflow(doc,evidence_workflow)
    from . import penb_solar_thermal_main
    workflow=penb_solar_thermal_main.workflow(doc,workflow)
    selected,_=penb_active_systems.selection(doc,body.active_systems)
    if selected is not None:active_systems=selected
    cfg,operands_bound=_configuration(body,workflow)
    legal_review=legal.evaluate(body.legal_scope)
    questions=[];blockers=[];document_questions=[]
    from . import penb_working_zones
    unresolved = penb_working_zones.unresolved_openings(doc)
    if unresolved:
        blockers.append(dict(id='unresolved_gable_zones',scope='building_input',
            reason='Ověřte výpočtové zóny pod šikmou střechou pro otvory '+', '.join(part['id'] for part in unresolved)+'.'))
    for row in legal_review['missing_inputs']:
        questions.append(dict(scope='building_input',path='legal_scope.'+row['field'],question=row['reason']))
    for row in legal_review['blockers']:blockers.append(dict(id=row['code'],scope='legal_scope',reason=row['reason']))
    for row in workflow.get('building_inputs',{}).get('missing_parameters',[]):
        questions.append(dict(scope='building_input',path=row['path'],question=row['reason']))
    for row in workflow.get('building_inputs',{}).get('conflicts',[]):
        blockers.append(dict(id='source_conflict',scope='building_input',reason=row['reason']))
    for row in workflow.get('engine',{}).get('unsupported_inputs',[]):
        blockers.append(dict(id='unsupported_method',scope='engine',reason=row['reason']))
    if cfg is not None and not operands_bound:
        blockers.append(dict(id='configuration_source_binding',scope='building_input',
            reason='Předaná konfigurace se liší od aktuálních strukturovaných podkladů; nejprve zapište doložené hodnoty přes record_penb_inputs.'))
    if body.legal_scope.building_id!=doc.id:
        blockers.append(dict(id='legal_building_binding',scope='building_input',reason='Právní zadání patří jiné budově.'))
    inspected=None;binding=None;before_review=None
    base=None;refs=None
    source_H_preview=None
    hvac_handoff=None
    solar_handoff=None
    if legal_review['district_before_after_required'] and body.before_state is None:
        questions.append(dict(scope='building_input',path='before_state',question='Připravte samostatný zdrojový projekt skutečného stavu před změnou SZTE, abychom oba stavy přepočítali na stejných pravidlech.'))
    if body.before_state is not None:
        from . import penb_pipeline_district
        try:before_review=penb_pipeline_district.inspect(doc,body.legal_scope,body.before_state)['public_review']
        except penb_pipeline_district.InspectionError as error:
            blockers.append(dict(id=error.code,scope=error.scope,reason=error.reason))
    if cfg is not None:
        try:
            from .penb_pipeline_calculation import validate_heating_emission_dispatch
            validate_heating_emission_dispatch(cfg, cooling_profiles=body.cooling_profiles, active_systems=active_systems)
            from . import penb_solar_thermal_main
            solar=penb_solar_thermal_main.selection(doc,body.solar_thermal)
            if solar is not None:
                if body.before_state is not None:
                    raise ValueError('Solární soustava vyžaduje vlastní navazující zdrojové stavy pro SZTE.')
                penb_solar_thermal_main.validate(cfg,solar,cooling_profiles=body.cooling_profiles,
                    active_systems=active_systems,measures_package=body.measures_package)
            inspected,base,refs=penb_assessment.prepare_preview(doc,
                PreviewRequest(revision=doc.revision,configuration=cfg),evidence_workflow=evidence_workflow)
            from . import penb_reference_hvac
            hvac_inputs=penb_reference_hvac.prepare(
                base,refs,active_systems=active_systems,cooling_profiles=body.cooling_profiles)
            for reason in inspected.get('changed_requirements_review',{}).get('reasons',[]):
                document_questions.append(dict(scope='building_input',
                    path='configuration.requirement_route.changed_requirements',question=reason))
            binding=legal.bind(body.legal_scope,cfg.requirement_route,
                compiled_energy_reference_area_m2=cfg.energy_reference_area_m2,
                requirement_exemption_scope=cfg.requirement_exemption_scope)
            if not binding['assessment_binding_verified']:
                blockers.append(dict(id='legal_assessment_binding',scope='legal_scope',
                    reason='Právní rozsah není svázaný s výpočtem: '+', '.join(binding['binding_reasons'])))
            if body.cooling_profiles:
                from . import penb_pipeline_technologies
                for role,profile in body.cooling_profiles.items():
                    target=base['actual'] if role=='actual' else (refs.get(role) or {}).get('case')
                    if target is None:raise ValueError('Chladicí profil patří nepoužité referenční roli.')
                    if profile.role!=role or profile.physical_input_sha256!=hashlib.sha256(target.model_dump_json().encode()).hexdigest():raise ValueError('Chladicí profil neodpovídá aktuální roli a kompilovanému modelu.')
                    if profile.services_sha256!=penb_pipeline_technologies.network.digest(base['services']):raise ValueError('Chladicí profil není svázaný s aktuálními službami.')
                    if len(profile.rooms)!=1 or profile.AHU_result_sha256:raise ValueError('Hlavní chladicí cesta zatím vyžaduje jednu přímo obslouženou zónu; aktivní VZT a víceroomová alokace jsou samostatné metody.')
                if body.measures_package is not None:raise ValueError('Pro předepsané chlazení a soubor opatření je nutný samostatný navazující provozní profil.')
            if active_systems is not None:
                from . import penb_active_composition
                if active_systems.ahu and set(active_systems.ahu)!=hvac_inputs.keys():
                    raise ValueError('An installed active AHU needs separate actual and all applicable reference designs.')
                for role in set(active_systems.ahu)|set(active_systems.chp):
                    target=base['actual'] if role=='actual' else (refs.get(role) or {}).get('case')
                    if target is None:raise ValueError('Active system names an unused reference role.')
                    penb_active_composition.validate_origin(active_systems,cfg,base,role,target)
                from . import penb_local_cold_main
                if penb_local_cold_main.selected(active_systems):
                    if body.cooling_profiles is not None:
                        raise ValueError('A cold-storage controller cannot duplicate separately prescribed room-cooling dispatch.')
                    penb_local_cold_main.validate_role_origins(active_systems,cfg,base,refs)
            if body.measures_package is not None:
                if (body.measures_package.chp_designs or body.measures_package.solar_designs) and body.alternative_study_id is None:
                    raise ValueError('Doporučená soustava vyžaduje doloženou studii alternativ H.')
                changed=measures.apply(cfg,body.measures_package)
                from . import penb_pipeline_variant_source_binding
                penb_pipeline_variant_source_binding.inspect(doc,changed,body.measures_package)
                penb_project_adapter.preflight(doc,changed)
                if body.measures_package.solar_designs:
                    from . import penb_alternative_solar_thermal
                    from . import penb_active_variants
                    changed_compiled = penb_project_adapter.compile_project(doc, changed)
                    changed_active = penb_active_variants.derive(
                        active_systems, changed_compiled, changed, body.measures_package)
                    penb_alternative_solar_thermal.validate_recommendation(
                        body.measures_package, changed_compiled, changed, installed=body.solar_thermal,
                        active_systems=changed_active, cooling_profiles=body.cooling_profiles)
                elif solar is not None:
                    penb_solar_thermal_main.validate(changed,solar,cooling_profiles=body.cooling_profiles,
                        active_systems=active_systems,measures_package=body.measures_package)
                unknown=set(body.measures_package.included_alternative_ids)-{a.id for a in cfg.alternative_assessments}
                if unknown:raise ValueError('Soubor opatření odkazuje na neexistující alternativy: '+', '.join(sorted(unknown)))
            if body.alternative_study_id is not None:
                from . import penb_h_study_document
                source_H_preview=penb_h_study_document.preview(doc,body,cfg)
            hvac_handoff=penb_reference_hvac.describe(hvac_inputs)
            solar_handoff=penb_solar_thermal_main.project_handoff(cfg,solar)
        except ValueError as error:
            blockers.append(dict(id='compile',scope='building_input',reason=str(error)))
    if cfg is None:blockers.append(dict(id='configuration',scope='building_input',reason='Chybí úplná konfigurace odvozená z podkladů.'))
    elif cfg.document_data is None:
        document_questions.append(dict(scope='building_input',path='configuration.document_data',
            question='Doplňte identifikaci, vnější objem budovy a referenční plochy zón pro protokol PENB.'))
    elif cfg.document_data.postal_code is None:
        document_questions.append(dict(scope='building_input',path='configuration.document_data.postal_code',question='Jaké je PSČ hodnocené budovy?'))
    if workflow['calculation'].get('ready_for_working_preview') is not True:
        blockers.append(dict(id='intake_not_ready',scope='building_input',reason='Strukturované podklady nejsou úplné pro hodinový přepočet.'))
    current=implementation()
    signature=digest(dict(version=VERSION,project_id=doc.id,revision=doc.revision,
        model=penb.digest(penb.physical(doc)),request=body.model_dump(mode='json'),
        inputs=penb.input_map(doc),before_state_review=before_review,implementation=current['sha256'],
        **(dict(source_H_preview=source_H_preview) if body.alternative_study_id is not None else {})))
    ready=bool(inspected and legal_review['ready_for_assessment'] and binding and binding['assessment_binding_verified']
        and operands_bound and not blockers and not questions)
    public=dict(version=VERSION,project_id=doc.id,revision=doc.revision,preview_sha256=signature,
        implementation_sha256=current['sha256'],configuration=cfg.model_dump(mode='json') if cfg else None,
        legal_scope=legal_review,legal_binding=binding,before_state_review=before_review,operand_source_binding_verified=operands_bound,
        evidence_workflow=workflow,assessment_preview=inspected,questions=questions,document_questions=document_questions,blockers=blockers,
        ready_to_calculate=ready,calculation_methods_accepted=False,can_issue=False,
        **(dict(module_3_hvac_handoff=hvac_handoff) if hvac_handoff is not None else {}),
        **(dict(module_3_dhw_handoff=base['services']['shared_detailed_dhw_scope'])
            if base is not None and 'shared_detailed_dhw_scope' in base['services'] else {}),
        **(dict(module_3_solar_handoff=solar_handoff) if solar_handoff is not None else {}),
        **(dict(source_H_study_preview=source_H_preview) if body.alternative_study_id is not None else {}),
        stages=[dict(id=k,title=t,status=('ready' if ready else 'needs_input') if k in {'intake','legal_scope','compile','references'} else 'not_run') for k,t in STEPS])
    return public,base,refs


def _source_H_review(calculated, configuration, request, source_document):
    if request.alternative_study_id is None:
        return None
    from . import penb_h_study_document

    @cache
    def review():
        return penb_h_study_document.fresh(calculated, configuration,
            source_document=source_document, expected_request=request)

    return review


def evaluate(configuration,compiled,calculated,protocol,*,request,source_document,_review_H=None,_annual_E_review=None):
    from . import penb_completion,penb_document_contract,penb_pipeline_document_inputs,penb_section_e_acceptance
    review_H = _review_H or _source_H_review(calculated, configuration, request, source_document)
    h_arguments = dict(source_H_request=request, _source_H_review=review_H) if review_H else {}
    annual_review=_annual_E_review or penb_section_e_acceptance.annual_reviewer(calculated,configuration,compiled)
    e_arguments=dict(_annual_E_review=annual_review) if annual_review else {}
    used=penb_completion.evaluate(configuration,compiled,calculated,protocol,source_document=source_document,
        **h_arguments,**e_arguments)
    bound=legal.bind(request.legal_scope,configuration.requirement_route,
        compiled_energy_reference_area_m2=compiled['energy_reference_area_m2'],
        requirement_exemption_scope=configuration.requirement_exemption_scope)
    result=deepcopy(calculated);result['protocol']=protocol;result['configuration']=configuration.model_dump(mode='json')
    from . import penb_mixed_boundary_area
    for field in ('mixed_boundary_area', 'mixed_boundary_area_error'):
        result.pop(field, None)
    result.update(penb_mixed_boundary_area.report_fields(compiled))
    result['energy_reference_area_m2']=compiled['energy_reference_area_m2']
    result.update(zones=deepcopy(compiled['quantities']),pipeline_request=request.model_dump(mode='json'),
        version=VERSION,implementation_sha256=implementation()['sha256'],
        configuration_sha256=compiled['configuration_sha256'],
        source_data_hashes=dict(climate=penb_assessment.penb_climate.EXPECTED_SHA256,
            profiles=penb_assessment.penb_profiles.PROFILE_SHA,calendar=penb_assessment.penb_profiles.CALENDAR_SHA))
    if calculated.get('chp_alternative_cases'):
        # This fresh document review builds its own result projection. Restore
        # its source anchor from registered originals, as the published result
        # already does; a saved paired-review flag is never an input approval.
        from . import penb_active_systems
        if source_document is None:
            raise ValueError('A CHP H document review needs its current registered source document.')
        source_active,_=penb_active_systems.selection(source_document,request.active_systems)
        if source_active is None or source_active.model_dump(mode='json')!=compiled.get('pipeline_active_systems'):
            raise ValueError('The current CHP H source differs from the actual compiled source anchor.')
        result['evidence_workflow']=dict(active_systems_intake=dict(
            active_systems_sha256=penb_active_systems.digest(source_active.model_dump(mode='json'))))
    content=penb_document_contract.evaluate(result,configuration,
        **({'_source_H_review': h_arguments['_source_H_review']} if h_arguments else {}),**e_arguments)
    blockers=deepcopy(used['blockers'])
    document_operand_binding=penb_pipeline_document_inputs.verify(compiled,configuration,calculated.get('document_operands'))
    if not document_operand_binding['verified']:
        blockers.append(dict(id='document_service_operand_binding',scope='calculation',reason='; '.join(document_operand_binding['reasons'])))
    if not bound['assessment_binding_verified']:blockers.append(dict(id='legal_scope',scope='legal_scope',reason=str(bound['binding_reasons'])))
    district_review=None
    if bound['district_before_after_required']:
        runtime=calculated.get('_pipeline_before_runtime')
        if runtime is None:
            blockers.append(dict(id='district_before_after',scope='calculation',reason='Chybí samostatný čerstvý výpočet skutečného stavu před změnou SZTE.'))
        else:
            from . import penb_pipeline_district
            district_review=penb_pipeline_district.review_results(runtime['before_document'],runtime['configuration'],
                runtime['compiled'],request.legal_scope,runtime['calculated'],calculated)
            district_review={key:value for key,value in district_review.items() if key!='before_calculated'}
            blockers.extend(district_review['blockers'])
    if not content['fields_complete']:
        if (content.get('DHW_document_reporting_review') or {}).get('reporting_pending'):
            from . import penb_dhw_reporting_admission
            blockers.extend(penb_dhw_reporting_admission.reporting_document_blockers(content['missing_fields']))
        else:
            blockers.extend(dict(id='document.'+str(r.get('field',r.get('id','missing'))),scope='document',reason=r.get('reason',str(r))) for r in content['missing_fields'])
    if content.get('current_template_verified') is not True:
        blockers.extend(dict(id='template.'+str(row.get('path',row.get('id','missing'))),scope='document',reason=row.get('reason',str(row))) for row in content.get('template_blockers',[]))
        if not content.get('template_blockers'):
            blockers.append(dict(id='current_official_template',scope='document',reason='Úplná data a uspořádání aktuální oficiální přílohy4 ještě nejsou ověřená.'))
    from . import penb_pipeline_variant_review
    variant_review=penb_pipeline_variant_review.evaluate(configuration,compiled,calculated,request.measures_package,source_document,
        **h_arguments)
    blockers.extend(variant_review['blockers'])
    if request.solar_thermal is not None:
        from . import penb_solar_thermal_main
        used['solar_thermal_source_book_review']=penb_solar_thermal_main.review(
            source_document,configuration,compiled,calculated,request.solar_thermal)
        if not used['solar_thermal_source_book_review']['verified']:
            blockers.append(dict(id='solar_thermal_source_binding',scope='engine',
                reason='Solární kniha nebo přesná návaznost tepla do zón neodpovídá novému nezávislému přepočtu.'))
    # The document also consumes the calculation of a newly installed
    # collector in H, even when the existing building has no solar system.
    solar_in_cases=any('solar_thermal' in (row.get('systems') or {})
        for row in (calculated.get('cases') or {}).values())
    solar_in_package=bool(request.measures_package and request.measures_package.solar_designs)
    solar_in_study=False
    if request.alternative_study_id is not None and source_document is not None:
        from . import penb_alternative_intake
        study=(source_document.penb or {}).get(penb_alternative_intake.REGISTRY, {}).get(request.alternative_study_id, {})
        solar_in_study=any((row.get('design') or {}).get('provider_id') == 'renewables_solar_thermal_v1'
            for row in study.get('candidates', []))
    if request.solar_thermal is not None or solar_in_cases or solar_in_package or solar_in_study:
        blockers.append(dict(id='solar_thermal_current_method_acceptance',scope='engine',
            reason='Chybí nezávislé ověření podmínky chodu čerpadla v rovnici 60 ČSN EN 15316-4-3 a společné hodinové bilance kolektoru a zásobníku. Kontrolní podklad je příklad metody 3 v CEN/TR 15316-6-6, čl. 8.1.3.'))
    estimated_design = (configuration.document_data.template_facts if configuration.document_data else None)
    if estimated_design and estimated_design.estimated_zone_design and configuration.envelope_design is None:
        blockers.append(dict(id='estimated_F_design_conditions',scope='building_input',
            reason='Návrhové teploty v části F jsou provozní odhady pro vlastní přehled.'))
    ready=not blockers and used['can_generate_complete_unsigned_penb'] and content['fields_complete'] and content.get('current_template_verified') is True and bound['assessment_binding_verified'] and variant_review['verified']
    return dict(version=VERSION,can_generate_complete_unsigned_penb=bool(ready),
        status='complete_unsigned_for_specialist_review' if ready else 'incomplete_working_draft',
        method_review=used,legal_binding=bound,district_before_after=district_review,document_contract=content,
        document_service_operand_binding=document_operand_binding,variant_method_review=variant_review,blockers=blockers,
        **(dict(DHW_document_reporting_review=content['DHW_document_reporting_review']) if content.get('DHW_document_reporting_review') is not None else {}),
        ENEX_schema_verification='active_required',ENEX_submission='TODO_deferred_by_user',can_issue=False)


def state(doc):
    runs=[]
    try:current_implementation=implementation()['sha256'];restart_required=False
    except ValueError:current_implementation=None;restart_required=True
    for job in store.jobs(doc.id):
        if job['kind']=='penb-pipeline':
            row={k:job.get(k) for k in ['id','revision','status','progress','created','error']}
            saved=job.get('result');row['result']=None
            if saved:
                review=saved.get('pipeline_readiness',{})
                row['result']={k:saved.get(k) for k in ['project_id','revision','files','geometry','document_context','reference_calculations']}
                row['result']['implementation_current']=current_implementation==saved.get('implementation_sha256')
                row['result']['cases']={key:{} for key in saved.get('cases',{})}
                row['result']['pipeline_readiness']=dict(status=review.get('status'),
                    can_generate_complete_unsigned_penb=review.get('can_generate_complete_unsigned_penb',False),
                    rendered_current_template_verified=review.get('rendered_current_template_verified',False),
                    blockers=review.get('blockers',[]),legal_binding={'assessment_binding_verified':review.get('legal_binding',{}).get('assessment_binding_verified',False)},
                    document_contract={'fields_complete':review.get('document_contract',{}).get('fields_complete',False)})
            runs.append(row)
    from . import penb_active_systems
    workflow=penb_workflow.report(doc)
    try:
        workflow,_=penb_active_systems.workflow(doc,workflow)
        from . import penb_solar_thermal_main
        workflow=penb_solar_thermal_main.workflow(doc,workflow)
    except ValueError as error:
        workflow=deepcopy(workflow)
        workflow['building_inputs']['missing_parameters'].append(dict(group='ventilation',path='pipeline_systems',reason=str(error)))
        workflow['calculation']['ready_for_working_preview']=False
    return dict(version=VERSION,project_id=doc.id,revision=doc.revision,
        evidence_workflow=workflow,runs=runs[:20],steps=[dict(id=k,title=t) for k,t in STEPS],
        server_restart_required=restart_required,can_issue=False)


def worker(job,doc,body:RunRequest,inspected=None):
    started=time.monotonic()
    try:
        # Prepare from the current source, even if a caller supplied a cached public preview.
        inspected,compiled,references=_prepare_run(doc,body)
        if body.preview_sha256!=inspected['preview_sha256']:raise ValueError('Náhled pipeline není aktuální.')
        if not inspected['ready_to_calculate']:raise ValueError('Doplňte konkrétní podklady a konflikty z náhledu pipeline.')
        cfg=Assessment.model_validate(inspected['configuration'])
        def progress(name,i=0):
            job.update(status='running',progress='PENB · '+name+(f' · iterace {i+1}' if i else ''));store.put_job(job)
        compiled['pipeline_input_features']=deepcopy(inspected['assessment_preview']['evidence_workflow'].get('features',{}))
        compiled['input_review']=inspected['evidence_workflow']
        original_services=deepcopy(compiled['services'])
        if body.cooling_profiles:
            compiled['pipeline_cooling_profiles']={k:v.model_dump(mode='json') for k,v in body.cooling_profiles.items()}
            compiled['pipeline_cooling_original_services']=deepcopy(compiled['services'])
        services_sha256=digest(compiled['services'])
        from . import penb_pipeline_calculation,penb_document,penb_enex,penb_assessment_pdf
        from . import penb_active_systems
        active_systems,_=penb_active_systems.selection(doc,body.active_systems)
        source_H_owned=None
        if body.alternative_study_id is not None:
            from . import penb_h_study_document
            source_H_owned=penb_h_study_document.run_owned(doc,body,cfg,
                store.DATA/'penb-H-checkpoints'/doc.id/job['id'],progress=progress)
        calculated=penb_pipeline_calculation.calculate(compiled,cfg,progress=progress,source_document=doc,
            measures_package=body.measures_package,cooling_profiles=body.cooling_profiles,active_systems=active_systems,
            solar_thermal=body.solar_thermal,prepared_references=references)
        calculated['configuration_sha256']=compiled['configuration_sha256']
        calculated['services_input_sha256']=services_sha256
        if body.alternative_study_id is not None:
            # Preserve the main native physical result before any H reporting
            # preparation/review, as each H2 side already did independently.
            from . import penb_pipeline_checkpoint
            job['source_H_main_raw_checkpoint']=penb_pipeline_checkpoint.write(
                store.DATA/'penb-H-checkpoints'/doc.id/job['id']/'main-before-H',
                dict(document=doc,configuration=cfg,request_native_json=body.model_dump_json(),
                    compiled=compiled,calculated=calculated,original_services=original_services),
                implementation=implementation())
            store.put_job(job)
            penb_h_study_document.attach(doc,body,cfg,calculated,source_H_owned)
        # Persist the complete typed physical/service result before every
        # document preparation, acceptance projection or PDF/XML renderer.
        # Private checkpoints are intentionally outside the public replay ZIP.
        from . import penb_pipeline_checkpoint
        checkpoint_dir=store.DATA/'penb-checkpoints'/doc.id/job['id']
        current=implementation()
        if current['sha256']!=inspected['implementation_sha256']:
            raise ValueError('Implementace se během výpočtu změnila; zopakujte náhled.')
        checkpoint_payload=dict(document=doc,configuration=cfg,
            request_native_json=body.model_dump_json(),compiled=compiled,calculated=calculated,
            inspected=inspected,original_services=original_services,
            calculation_elapsed_seconds=time.monotonic()-started)
        checkpoint=penb_pipeline_checkpoint.write(checkpoint_dir,checkpoint_payload,implementation=current)
        job['calculation_checkpoint']=checkpoint;store.put_job(job)
        progress('document_content')
        before_runtime=None
        if body.before_state is not None:
            from . import penb_pipeline_district
            before_runtime=penb_pipeline_district.inspect(doc,body.legal_scope,body.before_state)
            before_review=penb_pipeline_district.calculate_before(before_runtime['before_document'],before_runtime['configuration'],
                before_runtime['compiled'],body.legal_scope,calculated,progress=lambda key,i:progress('before.'+key,i))
            before_runtime['calculated']=before_review['before_calculated']
            calculated['_pipeline_before_runtime']=before_runtime
            calculated['district_before_after_comparison']=before_review['comparison']
            for key,value in before_review['before_calculated']['cases'].items():calculated['cases']['before_'+key]=value
            checkpoint_payload['calculated']=calculated
            checkpoint_payload['calculation_elapsed_seconds']=time.monotonic()-started
            checkpoint=penb_pipeline_checkpoint.write(checkpoint_dir,checkpoint_payload,implementation=current,phase='calculated_with_before')
            job['calculation_checkpoint']=checkpoint;store.put_job(job)
        _finish_calculated(job,doc,body,cfg,compiled,calculated,inspected,original_services,
            before_runtime,started,progress)
    except Exception as error:
        logging.getLogger(__name__).exception('PENB pipeline failed for job %s',job.get('id'))
        job.update(status='failed',progress='PENB · pipeline zastavena',error=str(error),finished=store.now());store.put_job(job)


def _current_report_gaps(readiness):
    """Current reporting inventory, not a method or document admission gate."""
    rows=[]
    for gap in readiness['blockers']:
        reporting_input=(gap.get('scope') in {'building_input','document'}
            and gap.get('reporting_pending') is not True)
        row=deepcopy(gap)
        row['original_pipeline_scope']=gap.get('scope')
        row['scope']='building_input' if reporting_input else 'engine'
        row['origin']='fresh_current_pipeline_readiness_blocker'
        rows.append(row)
    return rows


def _finish_calculated(job,doc,body,cfg,compiled,calculated,inspected,original_services,
        before_runtime,started,progress):
    """Fresh gates and exports over a complete, persisted calculation result."""
    from . import penb_document,penb_enex,penb_assessment_pdf
    # Applied gain annotations are a separate, exactly reproduced ledger.
    # Formal lighting uses the freshly verified original service input; raw
    # calculation diagnostics and all calculated case objects stay preserved.
    route=cfg.requirement_route
    if (route is not None and route.purpose=='existing_sale_or_rent'
            and compiled.get('pipeline_active_systems') is None
            and any(z.lighting_hourly is not None for z in cfg.zones.values())):
        from . import penb_report_source_view
        view=penb_report_source_view.prepare(doc,cfg,compiled,calculated,original_services)
        calculated=dict(calculated,verification_scope=view['report_scope'],
            original_calculation_verification_scope=calculated.get('verification_scope'),
            report_source_view_proof=view['proof'])
        compiled=view['compiled']
    # This reporting-only local copy is made after the original calculated
    # checkpoint. Preserve the exact source service vectors for document G;
    # never mutate the annual cases or reconstruct draws from an annual total.
    from . import penb_report_design_conditions
    calculated=penb_report_design_conditions.prepare(doc,cfg,compiled,calculated)
    calculated=dict(calculated,original_services_for_reporting=deepcopy(original_services))
    result=penb_assessment.compact({k:v for k,v in calculated.items() if k!='_pipeline_before_runtime'})
    current=implementation()
    if current['sha256']!=inspected['implementation_sha256']:raise ValueError('Implementace se během výpočtu změnila; zopakujte náhled.')
    result.update(version=VERSION,project_id=doc.id,project_name=doc.name,revision=doc.revision,created=store.now(),
        configuration=cfg.model_dump(mode='json'),configuration_sha256=digest(cfg.model_dump(mode='json')),
        model_sha256=penb.digest(penb.physical(doc)),preview_sha256=body.preview_sha256,
        implementation_sha256=current['sha256'],runtime=current['runtime'],source_hashes=current['files'],
        sources=penb_assessment.SOURCES,zones=compiled['quantities'],evidence_workflow=inspected['evidence_workflow'],
        pipeline_request=body.model_dump(mode='json'),legal_purpose=body.legal_scope.purpose,
        source_data_hashes=dict(climate=penb_assessment.penb_climate.EXPECTED_SHA256,
            profiles=penb_assessment.penb_profiles.PROFILE_SHA,calendar=penb_assessment.penb_profiles.CALENDAR_SHA),
        geometry=dict(closed_shell=compiled['geometry_audit']['schema_valid'],xml_sha256=compiled['geometry_audit']['xml_sha256'],node_count=compiled['node_count'],
            partitions=len(compiled['actual'].partitions),air_links=len(compiled['actual'].air_links),
            ground_model=compiled['ground_model'],adiabatic_groups=sum(e['boundary']=='Adiabatic' for e in compiled['envelope']),
            energy_reference_area_verified=compiled['energy_reference_area_verified'],energy_reference_area_provided=compiled.get('energy_reference_area_provided',False)),
        energy_reference_area_binding=compiled.get('energy_reference_area_binding'),configuration_origin='current_building_evidence')
    if job.get('export_recovery'):
        result['export_recovery']=deepcopy(job['export_recovery'])
    result['protocol']=penb_document.prepare(result,cfg)
    progress('method_acceptance')
    from . import penb_section_e_acceptance
    annual_review=penb_section_e_acceptance.annual_reviewer(calculated,cfg,compiled)
    e_arguments=dict(_annual_E_review=annual_review) if annual_review else {}
    review_H = _source_H_review(dict(calculated, pipeline_request=result['pipeline_request']), cfg, body, doc)
    readiness=evaluate(cfg,compiled,calculated,result['protocol'],request=body,source_document=doc,
        _review_H=review_H,**e_arguments)
    if job.get('export_recovery'):
        job['export_recovery']['method_and_document_gates_recomputed']=True
        result['export_recovery']=deepcopy(job['export_recovery'])
    result['pipeline_readiness']=readiness;result['case_readiness']=readiness['method_review']
    # Preserve the original diagnostic inventory, while the calculation annex
    # describes the actual used-method/document review of this pipeline run.
    # This reporting projection never changes readiness or any admission flag.
    result['original_calculation_verification']=deepcopy(result.get('verification',[]))
    result['verification']=_current_report_gaps(readiness)
    _bind_protocol_review(result['protocol'],readiness)
    result['document_status']=readiness['status']
    full_result=dict(result,cases=calculated['cases'])
    if before_runtime is not None:full_result['_pipeline_before_runtime']=before_runtime
    from . import penb_pipeline_checkpoint
    job['render_checkpoint']=penb_pipeline_checkpoint.write(
        store.DATA/'penb-checkpoints'/doc.id/job['id'],dict(result=full_result),
        implementation=current,phase='render_ready')
    store.put_job(job)
    progress('export')
    dest=store.DATA/'penb-pipeline'/doc.id/job['id'];dest.mkdir(parents=True,exist_ok=bool(job.get('export_recovery')))
    from . import penb_pipeline_sources
    source_index=penb_pipeline_sources.export([doc]+([before_runtime['before_document']] if before_runtime is not None else []),dest)
    (dest/'source-index.json').write_bytes(canonical(source_index))
    if body.alternative_study_id is not None:
        from . import penb_h_study_document
        result['source_H_native_witness_file']=penb_h_study_document.write_named(dest,result['source_H_study_witness'])
    for name,value in [('pipeline-request.json',body.model_dump(mode='json')),('preview.json',inspected),('configuration.json',cfg.model_dump(mode='json')),
            ('protocol-data.json',result['protocol']),('pipeline-readiness.json',readiness)]:
        (dest/name).write_bytes(canonical(value))
    (dest/'project.json').write_text(doc.model_dump_json())
    (dest/'building.gbxml').write_text(compiled['geometry_xml'])
    from . import penb_pv_arrays
    penb_pv_arrays.write_export(dest, compiled['services'])
    (dest/'compiled.json.gz').write_bytes(gzip.compress(canonical({k:v for k,v in compiled.items() if k not in {'actual','services'}}),mtime=0))
    (dest/'actual-input.json.gz').write_bytes(gzip.compress(compiled['actual'].model_dump_json().encode(),mtime=0))
    (dest/'services.json.gz').write_bytes(gzip.compress(canonical(compiled['services']),mtime=0))
    (dest/'services-input.json.gz').write_bytes(gzip.compress(canonical(original_services),mtime=0))
    for key,row in calculated['cases'].items():
        (dest/(key+'-physical-input.json.gz')).write_bytes(gzip.compress(row['physical_input'].model_dump_json().encode(),mtime=0))
        from . import penb_active_exports
        penb_active_exports.write(dest,key,row)
        from . import penb_local_cold_main
        penb_local_cold_main.write_exports(dest,key,row)
    if before_runtime is not None:
        (dest/'before-project.json').write_text(before_runtime['before_document'].model_dump_json())
        (dest/'before-configuration.json').write_text(before_runtime['configuration'].model_dump_json())
        (dest/'before-compiled.json.gz').write_bytes(gzip.compress(canonical({k:v for k,v in before_runtime['compiled'].items() if k not in {'actual','services'}}),mtime=0))
        (dest/'before-actual-input.json.gz').write_bytes(gzip.compress(before_runtime['compiled']['actual'].model_dump_json().encode(),mtime=0))
        (dest/'before-services.json.gz').write_bytes(gzip.compress(canonical(before_runtime['compiled']['services']),mtime=0))
        (dest/'before-services-input.json.gz').write_bytes(gzip.compress(canonical(before_runtime['compiled']['district_before_services_input']),mtime=0))
    penb_assessment.write_hourly(dest,calculated)
    penb_assessment_pdf.create_development_annex(dest/'calculation-annex.pdf',result)
    # A visible preview is never labelled as the complete issued document.
    result['client_pdf_verification']=penb_assessment_pdf.create_client_pdf(
        dest/'penb.pdf',full_result,configuration=cfg,
        compiled=compiled,source_document=doc,pipeline_request=body,
        preview=not readiness['can_generate_complete_unsigned_penb'],_review_H=review_H,**e_arguments)
    pdf_proof=result['client_pdf_verification']
    if readiness['can_generate_complete_unsigned_penb'] and pdf_proof.get('rendered_current_template_verified') is not True:
        raise ValueError('Výsledné PDF neprošlo kontrolou aktuálního povinného vzoru; nelze předat úplný PENB.')
    readiness['rendered_current_template_verified']=pdf_proof.get('rendered_current_template_verified') is True
    readiness['current_template_pdf_sha256']=pdf_proof.get('current_template_pdf_sha256')
    (dest/'pipeline-readiness.json').write_bytes(canonical(readiness))
    xml,xml_audit=penb_enex.export(result)
    (dest/'enex-draft.xml').write_bytes(xml);(dest/'enex-export-audit.json').write_bytes(canonical(xml_audit))
    from . import penb_enex_package
    package,_=penb_enex_package.build(xml,xml_audit)
    (dest/'enex-local-package.zip').write_bytes(package)
    result['elapsed_seconds']=time.monotonic()-started
    result['files']={name:f'/api/projects/{doc.id}/penb/pipeline/files/{job["id"]}/{name}' for name in
        ['penb.pdf','calculation-annex.pdf','result.json','pipeline-readiness.json','protocol-data.json',
         'enex-draft.xml','enex-export-audit.json','enex-local-package.zip','replay.zip','manifest.json']}
    if (dest/'pv-arrays-hourly.csv').is_file():
        result['files']['pv-arrays-hourly.csv']=f'/api/projects/{doc.id}/penb/pipeline/files/{job["id"]}/pv-arrays-hourly.csv'
    result['can_issue']=False
    (dest/'result.json').write_bytes(canonical(result))
    (dest/'README.txt').write_text('Nepodepsaný '+readiness['status']+'\nPřepočet: .venv/bin/python scripts/replay_penb_pipeline.py replay.zip\nTODO je pouze skutečné nahrání do portálu ENEX; místní XML, XSD a číselníky jsou aktivní práce.\n')
    manifest=dict(version=VERSION,implementation_sha256=current['sha256'],
        files={p.name:sha(p) for p in sorted(dest.iterdir()) if p.is_file() and p.name not in {'manifest.json','replay.zip'}},can_issue=False)
    (dest/'manifest.json').write_bytes(canonical(manifest))
    _write_replay_archive(dest, manifest['files'])
    job.update(status='complete',progress='PENB · '+readiness['status'],result=result,error=None,finished=store.now());store.put_job(job)


def _write_replay_archive(directory, manifest_files):
    """Publish the archive only after its central directory is complete."""
    with NamedTemporaryFile(dir=directory.parent, prefix='.replay-', suffix='.tmp', delete=False) as stream:
        pending = Path(stream.name)
    try:
        with zipfile.ZipFile(pending, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name in sorted((*manifest_files, 'manifest.json')):
                archive.write(directory/name, name)
        pending.replace(directory/'replay.zip')
    finally:
        pending.unlink(missing_ok=True)


def resume_exports(job_id):
    """Retry reporting only with the exact original engine and fresh gates.

    No annual solver is called, no old approval is loaded as authority and
    neither a different source revision nor a new engine is relabelled.
    """
    from . import penb_pipeline_checkpoint
    job=store.get_job(job_id)
    if job.get('kind')!='penb-pipeline' or job.get('status')!='failed':
        raise ValueError('Pouze neúspěšný výstup pipeline lze obnovit z checkpointu.')
    saved=job.get('calculation_checkpoint')
    if not saved:raise ValueError('Úloha nemá úplný checkpoint; dílčí CSV jej nenahrazují.')
    current=implementation()
    directory=store.DATA/'penb-checkpoints'/job['project_id']/job_id
    if json.loads((directory/(saved['phase']+'-receipt.json')).read_text())!=saved:
        raise ValueError('Checkpoint receipt neodpovídá původní uložené úloze.')
    payload=penb_pipeline_checkpoint.load(directory,implementation=current,phase=saved['phase'])
    doc=payload['document'];cfg=payload['configuration']
    body=RunRequest.model_validate_json(payload['request_native_json'])
    if doc.id!=job['project_id'] or doc.revision!=job['revision']:
        raise ValueError('Checkpoint nepatří původní úloze a revizi projektu.')
    if store.get(doc.id).model_dump_json()!=doc.model_dump_json():
        raise ValueError('Projekt byl po původním výpočtu změněn.')
    inspected=preview(doc,body)
    if not inspected['ready_to_calculate'] or inspected['preview_sha256']!=body.preview_sha256:
        raise ValueError('Původní podklady a náhled nejsou aktuální pro obnovu exportu.')
    if inspected['configuration']!=cfg.model_dump(mode='json'):
        raise ValueError('Konfigurace checkpointu neodpovídá nově ověřeným podkladům.')
    if body.before_state is not None and saved['phase']!='calculated_with_before':
        raise ValueError('Výpočet předchozího stavu nebyl dokončen; nelze obnovit pouze export.')
    def progress(name,i=0):
        job.update(status='running',progress='PENB · obnova exportu · '+name);store.put_job(job)
    calculated=payload['calculated']
    recovery=dict(checkpoint_sha256=saved['sha256'],implementation_sha256=current['sha256'],
        reused_annual_calculation=True,fresh_intake_checked=True,
        method_and_document_gates_recomputed=False,method_approval_reused=False,can_issue=False)
    started=time.monotonic()-payload['calculation_elapsed_seconds']
    job=store.claim_penb_export_recovery(job, recovery)
    try:
        _finish_calculated(job,doc,body,cfg,payload['compiled'],calculated,inspected,payload['original_services'],
            calculated.get('_pipeline_before_runtime'),started,progress)
    except Exception as error:
        logging.getLogger(__name__).exception('PENB export recovery failed for job %s',job_id)
        job.update(status='failed',error=str(error),finished=store.now());store.put_job(job)
        raise
    return store.get_job(job_id)
