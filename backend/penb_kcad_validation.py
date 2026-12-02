"""Current Energie documentation parameters, not proprietary engine outputs."""
import hashlib
import json
from pathlib import Path
from . import penb_glazing_inclination as glazing,penb_systems
from .penb_assessment_models import ZoneUse,Photovoltaic

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'validation/penb/kcad-current-2026-10-21'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def run():
    fixture=json.loads((BASE/'current-parameters.json').read_text())
    registry=json.loads((BASE/'source-registry.json').read_text())
    for item in registry['files']:
        if sha(BASE/item['file'])!=item['sha256']:raise ValueError('Otisk podkladu Energie neodpovídá: '+item['file'])
    if sha(BASE/fixture['source_file'])!=fixture['source_sha256']:
        raise ValueError('Zadané parametry nepatří k původní nápovědě Energie.')
    basis=dict(title='Public Energie2026.11 bundled help',edition='Current methods reviewed2026-10-21',
        sha256=fixture['source_sha256'],locator='HelpIndex1010,1019–1021,1024; explicit method parameters, not annual targets')
    checks=[]
    def append(metric,value,target,locator):
        checks.append(dict(metric=metric,calculated=value,expected=target,source_locator=locator,
            status='pass' if abs(value-target)<=1e-12 else 'fail',reference_kind='published_method_parameter',
            tolerance_origin='Numerical parameter agreement only; no normative annual acceptance tolerance'))
    for row in fixture['correction_anchors']:
        case=glazing.WindowU(declared_u_w_m2k=1,declaration=row['declaration'],tilt_deg=row['tilt_deg'],source_basis=basis)
        result=glazing.calculate(case)
        append(row['id']+'.delta_u_w_m2k',result['delta_u_w_m2k'],row['expected_delta_u_w_m2k'],row['source_locator'])
    use=ZoneUse(profile_id='Obyt2')
    append('heating_convective_fraction',use.heating_convective_fraction,fixture['hvac_default_fractions']['heating'],'HelpIndex1020; ISO52016 B.11')
    append('cooling_convective_fraction',use.cooling_convective_fraction,fixture['hvac_default_fractions']['cooling'],'HelpIndex1021; ISO52016 B.11')
    p=Photovoltaic(capacity_kwp=2,performance_ratio=1,inverter_kw=2,immersion_kw=2,
        preheat_capacity_kwh=4,preheat_standing_loss_kw=1,preheat_operation='draw_within_24h')
    no_draw=penb_systems.photovoltaic_dispatch([0]*96,[0]*96,[0]*96,[1000]*96,p)
    behavior=[dict(metric='no_draw_no_pv_preheat_kwh',calculated=no_draw['totals']['immersion_kwh'],expected=0,
        status='pass' if no_draw['totals']['immersion_kwh']==0 else 'fail',reference_kind='independent_control_from_documented_rule',source_locator='HelpIndex1024; no draw in future24h')]
    from . import penb_energie_live
    live=penb_energie_live.read()
    limitations=[]
    for item in registry['limitations']:
        if item['id']=='historic-registration-heading':continue
        if item['id']=='vendor-annual-output':
            item=dict(item,reason='Máme dokončený vlastní běh oficiálního Demo LT2026, ale náš celý roční výpočet ještě nemá prokázané shodné zadání a přijaté výsledky.',
                proposed_resolution='Použít uložené vstupy a hodinové výsledky zvlášť pro skutečnou a referenční budovu a dokončit konkrétní vazby zeminy, půdy, kapacit, infiltrace a soustav uvedené v živém auditu.')
        limitations.append(item)
    return dict(method='energie2026-current-documentation-review-2',assessed_on='2026-10-21',
        status='pass_with_unvalidated_scope' if all(c['status']=='pass' for c in checks+behavior) and live['status']=='partial_validation' else 'fail',
        checks=checks,behavior_controls=behavior,summary=dict(documented_parameters=len(checks),matching_parameters=sum(c['status']=='pass' for c in checks),
            behavior_controls=len(behavior),matching_behavior_controls=sum(c['status']=='pass' for c in behavior)),
        legacy_help_rows_excluded=len(fixture['excluded_legacy_help_ids']),historical_suites_executed=False,
        sources=registry['sources'],limitations=limitations,live_evidence=live,native_vendor_runs_completed=live['completed_native_runs'],
        proprietary_engine_executed=True,proprietary_engine_executed_by_this_validation_call=False,independent_vendor_annual_output_cases=0,
        can_issue=False,full_czech_penb_validated=False,
        warning='Agreement with current documented parameters and independent controls is not agreement with a complete Energie calculation; a preserved native LT run and six construction comparisons are available separately, while whole-building and ISO acceptance gaps remain open.')
