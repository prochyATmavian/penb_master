"""Fresh composition proof for the selected current homogeneous preheater.

Source/store, parent PV and upstream HVAC are separate responsibilities.
No caller's source fact or saved PASS accepts a current result here.
"""
from copy import deepcopy
import hashlib,math
from pathlib import Path
from . import penb_thermal_store15316 as core,penb_thermal_store_project as project
from . import penb_battery_project,penb_pv_accounting

REVIEWED_CORE='7e3b12da8a4aead91565e42bfb4f18fbfaaa0e1a97d43fab7bbc97d8cd5dc58a'


def signed_gain_fraction(base_w,base_fraction,recovery_w,zone_fraction):
    """Map a signed source to the existing nonnegative mixed gain port.

The existing compatible source split remains40% convective. A case which
cannot be represented by this port is rejected rather than clipped or
silently represented as room heating. No thermal kernel is changed.
"""
    fraction=zone_fraction if base_fraction is None else base_fraction
    total=base_w+recovery_w;convective=base_w*fraction+.4*recovery_w
    if total<0 or convective<0 or convective>total:
        raise ValueError('Znaménkový tok zásobníku nelze vyjádřit stávajícím nezáporným smíšeným portem zisků; je potřeba samostatný tepelný sink port, nikoli oříznutí toku.')
    return convective/total if total else fraction


def context(configuration,compiled,system_cases):
    from . import penb_systems
    wanted,trace=project.calculate_main(system_cases['actual']['thermal'],compiled['services'],
        configuration,penb_systems.calculate,with_context=True)
    return wanted,trace


def upstream_view(configuration,compiled,system_cases=None,*,trace=None):
    """Residual generator operands, with ORIGINAL HVAC records kept visible."""
    without=configuration.model_copy(deep=True)
    without.pv=type(configuration.pv)()
    mapped=dict(compiled,configuration_sha256=project.digest(without.model_dump(mode='json')))
    if system_cases is None:return without,mapped,None
    from . import penb_systems
    if trace is None:_,trace=context(configuration,compiled,system_cases)
    mapped['services']=trace['residual_services']
    cases={k:dict(row,services=compiled['services']) for k,row in system_cases.items()}
    fresh=penb_systems.calculate(cases['actual']['thermal'],trace['residual_services'],without)
    fields=penb_battery_project.DOWNSTREAM_BOOK_FIELDS|{'photovoltaic_thermal_store'}
    original=cases['actual']['systems']
    projected={k:v for k,v in original.items() if k not in fields}
    projected.update({k:v for k,v in fresh.items() if k in fields})
    # The norm store has its own room feedback; it is excluded from this
    # source-only counterfactual, never accepted by the gas/PV proof alone.
    projected['recoverable_zone_kwh']=fresh['recoverable_zone_kwh']
    cases['actual']=dict(cases['actual'],systems=projected,services=trace['residual_services'])
    return without,mapped,cases


def _room_check(configuration,compiled,cases):
    actual=cases['actual'];applied=actual.get('applied_recoveries_kwh')
    if applied is None:return False
    current=actual['systems']['recoverable_zone_kwh']
    if set(applied)!=set(current):raise ValueError('Chybí současné přiřazení vratných toků do zón.')
    for zone,values in current.items():
        if len(values)!=8760 or len(applied[zone])!=8760:raise ValueError('Vratný tok nemá úplnou hodinovou osu.')
        if any(abs(a-b)>1e-6 for a,b in zip(values,applied[zone])):
            raise ValueError('Zásobník a aktuálně aplikovaný tok v tepelné iteraci nesouhlasí.')
    physical=actual['physical_input']
    if actual['thermal'].get('input_sha256')!=hashlib.sha256(physical.model_dump_json().encode()).hexdigest():
        raise ValueError('Tepelný výsledek není svázaný s aktuální fyzickou hranicí.')
    original={z.id:z for z in compiled['actual'].zones}
    own=original.get(configuration.pv.thermal_preheater.zone_id)
    if own is None or own.unconditioned:
        raise ValueError('Deklarované umístění zásobníku není současnou vytápěnou zónou.')
    from .penb_internal_gains import with_recoverable
    for zone in physical.zones:
        for n,h in enumerate(zone.hours):
            before=original[zone.id].hours[n];recovery=applied[zone.id][(n-744)%8760]*1000
            expected=before.internal_gains_w+recovery
            if not math.isclose(h.internal_gains_w,expected,rel_tol=1e-12,abs_tol=1e-9):
                raise ValueError('Znaménkový tok zásobníku není součástí skutečného tepelného vstupu.')
            fraction=(signed_gain_fraction(before.internal_gains_w,before.internal_convective_fraction,recovery,
                original[zone.id].internal_convective_fraction) if recovery<0 else
                with_recoverable(before.internal_gains_w,before.internal_convective_fraction,recovery))
            if h.internal_convective_fraction!=fraction:
                raise ValueError('Znaménkový tok nemá doložené původní konvektivní/radiační rozdělení.')
    return True


def evaluate(configuration,compiled,*,system_cases=None):
    r=dict(status='input_context_missing',phase='inputs',scope='current_MethodB_PV_immersion_residual_source_DHW_and_signed_room_port',
        results_checked=False,accepted_scope_sha256=None,required_reference_purposes=[],reasons=[],
        room_feedback_verified=False,upstream_service_methods_accepted=False,whole_PENB_accepted=False,can_issue=False)
    try:
        if project.digest(configuration.model_dump(mode='json'))!=compiled.get('configuration_sha256'):
            raise ValueError('Zásobník není svázaný s aktuálním zadáním.')
        if hashlib.sha256(Path(core.__file__).read_bytes()).hexdigest()!=REVIEWED_CORE:
            raise ValueError('Současný normový operátor zásobníku potřebuje nezávislou přejímku.')
        if system_cases is None:return r
        expected,trace=context(configuration,compiled,system_cases)
        actual=system_cases['actual']['systems']
        if project.digest(actual)!=project.digest(expected):
            raise ValueError('Současný zdroj, normové porty zásobníku, energetická kniha nebo vykazovaná metadata se liší od čerstvého přepočtu.')
        parent=trace['configuration_without_preheater']
        parent_compiled=dict(compiled,services=trace['residual_services'],
            configuration_sha256=project.digest(parent.model_dump(mode='json')))
        parent_cases={k:dict(row) for k,row in system_cases.items()}
        parent_cases['actual']=dict(parent_cases['actual'],systems=trace['residual_parent_systems'])
        if parent.pv.battery_subsystem is not None:
            pv=penb_battery_project.evaluate(parent,parent_compiled,system_cases=parent_cases)
        else:pv=penb_pv_accounting.evaluate(parent,parent_compiled,system_cases=parent_cases)
        if pv['status']!='verified_component_for_declared_scope':
            raise ValueError('Navazující výroba a bateriová/vlastní spotřeba nemají vlastní přejímku: '+str(pv.get('reasons')))
        for role in ['reference','reference_requirement']:
            if role in system_cases and 'photovoltaic_thermal_store' in system_cases[role]['systems']:
                raise ValueError('Reference zdědila skutečný předehřívací zásobník.')
        room=_room_check(configuration,compiled,system_cases)
        r.update(status='verified_component_for_declared_scope',phase='results',results_checked=True,
            required_reference_purposes=pv['required_reference_purposes'],room_feedback_verified=room,
            accepted_scope_sha256=project.digest(dict(configuration=configuration.model_dump(mode='json'),systems=actual,
                parent_PV_scope=pv['accepted_scope_sha256'],room_feedback_verified=room)),
            uncredited_physical_method_review=pv,source_review=core.SOURCE,
            annual_heater_ac_kwh=actual['photovoltaic_thermal_store']['totals']['heater_ac_kwh'],
            ambient_heat_is_internal_transfer_not_PV=True)
    except (ValueError,KeyError,TypeError,ArithmeticError) as error:
        r.update(status='method_evidence_missing',reasons=[dict(code='current_thermal_preheater_not_verified',detail=str(error))])
    return r
