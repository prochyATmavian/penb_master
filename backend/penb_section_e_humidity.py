"""Physical, signed sensible effects of local humidity treatment in section E."""
import hashlib
import math

import numpy as np

from . import epb_building
from .penb_signed_room_heat import sources,strip


METHOD='actual-M2-humidity-sensible-by-operating-mode'
MODES=('heating','cooling','free')
FIELDS=('convective_kwh','radiant_kwh','added_kwh','removed_kwh','net_kwh')


class ReplayUnavailable(ValueError):
    """The sourced humidity calculation cannot follow the reporting variant."""


def replay_for(actual, configuration, services):
    from . import penb_fitout_humidity as humidity, penb_fitout_humidity_coupling as coupled

    evidence = actual['systems']['fitout_humidity_coupling']
    selected = evidence['applied_heat_ports']
    design = humidity.feedback_zones(configuration)
    if any(zone.active_ahu_supply for zone in actual['physical_input'].zones):
        raise ReplayUnavailable('Souběh místní úpravy vlhkosti a aktivní VZT vyžaduje vlastní společný přepočet.')
    if not selected or set(selected)!=set(design) or any(
            row['recipe_sha256']!=coupled._recipe(zid,design[zid]) for zid,row in selected.items()):
        raise ReplayUnavailable('Úprava vlhkosti nemá shodné doložené zdrojové zóny pro roční přepočet.')
    role_services = dict(services,fitout_humidity_feedback_role='actual')

    def solve(case, *, include_hourly=False, **cuts):
        from .penb_section_e_outdoor_air import _cut_receipt, _sha

        raw = case.model_dump(mode='json')
        for zone in raw['zones']:
            if choice := selected.get(zone['id']):
                strip(zone,choice['recipe_sha256'])
        base = epb_building.Building.model_validate(raw)
        applied = {zid:np.zeros((2,8760)) for zid in selected}
        previous_error = math.inf
        relaxation = 1.
        for _ in range(coupled.MAX_ITERATIONS):
            current,_ = coupled._with_ports(base,design,'actual',applied)
            thermal = epb_building.calculate(current,include_hourly=True,**cuts)
            try:
                moisture = humidity.calculate(configuration,thermal,role_services,reference=False)
            except ValueError as error:
                raise ReplayUnavailable(str(error)) from error
            rooms = moisture['audit']
            fresh = {zid:np.asarray([rooms[zid]['room_effects'][name] for name in ('convective_w','radiant_w')])
                for zid in applied}
            error = max(float(np.max(abs(fresh[zid]-values)))/1000 for zid,values in applied.items())
            if error<coupled.TOLERANCE_KWH:
                if (any(rooms[zid]['room_effects']['supersaturated_hours_without_condensation_model'] for zid in selected)
                        or any(any(row.get('air_network',{}).get('supersaturated_hours_by_zone',{}).values())
                            for row in rooms.values())):
                    raise ReplayUnavailable('Varianta části E vyžaduje doložený model kondenzace nebo odvlhčení.')
                thermal['humidity_counterfactual_witness'] = dict(requested_sha256=_sha(case),
                    applied_sha256=_sha(current),cut_sha256=_cut_receipt(case,cuts),
                    maximum_hourly_room_heat_difference_kwh=error,
                    room_ports={zone.id:sources(zone.signed_room_system_heat) for zone in current.zones})
                if not include_hourly:
                    thermal.update(hourly=None,partition_hourly=None)
                return thermal
            if error>=.9*previous_error:
                relaxation = max(.125,relaxation/2.)
            previous_error = error
            applied = {zid:values+relaxation*(fresh[zid]-values) for zid,values in applied.items()}
        raise ReplayUnavailable('Varianta části E nedosáhla ustáleného tepelného toku úpravy vlhkosti.')
    return solve


def replay_input(result,requested_sha,cut_sha):
    from . import penb_boundary_intervention

    witness = result.get('humidity_counterfactual_witness')
    if witness is None:
        return penb_boundary_intervention.input_identity(requested_sha,cut_sha)
    if (witness['requested_sha256']!=requested_sha or witness['cut_sha256']!=cut_sha
            or not 0.<=witness['maximum_hourly_room_heat_difference_kwh']<1e-6):
        raise ValueError('Tepelný přepočet nepoužil doložený ustálený tok úpravy vlhkosti této varianty.')
    return penb_boundary_intervention.input_identity(witness['applied_sha256'],cut_sha)


def _row(values):
    convective=math.fsum(v[0] for v in values)/1000
    radiant=math.fsum(v[1] for v in values)/1000
    added=math.fsum(max(0.,x) for pair in values for x in pair)/1000
    removed=math.fsum(max(0.,-x) for pair in values for x in pair)/1000
    return dict(hours=len(values),convective_kwh=convective,radiant_kwh=radiant,
        added_kwh=added,removed_kwh=removed,net_kwh=convective+radiant)


def _combine(rows):
    return dict(zone_hours=sum(row['hours'] for row in rows),**{
        key:math.fsum(row[key] for row in rows) for key in FIELDS})


def _load_effect(physical,thermal,selected):
    raw=physical.model_dump(mode='json')
    for zone in raw['zones']:
        if zone['id'] in selected:
            strip(zone,selected[zone['id']]['recipe_sha256'])
    baseline=epb_building.calculate(epb_building.Building.model_validate(raw))
    if (baseline['engine'],baseline['implementation_sha256'])!=(thermal['engine'],thermal['implementation_sha256']):
        raise ValueError('Hodnocená budova a varianta bez citelných toků používají jinou verzi tepelného modelu.')
    actual_zones=thermal['monthly_zone_balance']['zones']
    baseline_zones=baseline['monthly_zone_balance']['zones']
    keys=('heating_kwh','cooling_kwh')
    by_zone={}
    for zid,months in baseline_zones.items():
        changes=[]
        for actual_month,baseline_month in zip(actual_zones[zid],months,strict=True):
            if actual_month['month']!=baseline_month['month']:
                raise ValueError(f'{zid}: měsíce varianty bez citelného tepla nesouhlasí.')
            changes.append(dict(month=actual_month['month'],**{
                key:actual_month[key]-baseline_month[key] for key in keys}))
        by_zone[zid]=changes
    annual={key:math.fsum(row[key] for rows in by_zone.values() for row in rows) for key in keys}
    for key in keys:
        result_key='annual_'+key.removesuffix('_kwh')+'_need_kwh'
        a,b=thermal[result_key],baseline[result_key]
        tolerance=1e-8+8*8760*math.ulp(1.)*max(1.,abs(a),abs(b))
        if not math.isclose(annual[key],a-b,abs_tol=tolerance,rel_tol=0.):
            raise ValueError('Změna potřeby v části E nesouhlasí s ročními tepelnými bilancemi.')
    return dict(method='fixed-operands-without-humidity-sensible-room-ports',
        baseline_input_sha256=baseline['input_sha256'],annual=annual,monthly_by_zone=by_zone)


def calculate(actual,*,include_load_effect=False):
    coupling=actual['systems'].get('fitout_humidity_coupling')
    if coupling is None:
        return None
    if coupling['role']!='actual' or not 0.<=coupling['maximum_hourly_room_heat_difference_kwh']<1e-6:
        raise ValueError('Část E vyžaduje ustálené hodnocené tepelné toky úpravy vlhkosti.')
    physical=actual['physical_input']
    if not isinstance(physical,epb_building.Building):
        physical=epb_building.Building.model_validate(physical)
    thermal=actual['thermal']
    input_sha=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
    if thermal['input_sha256']!=input_sha or len(thermal['hourly'])!=8760:
        raise ValueError('Bilance části E vyžaduje úplný hodinový výsledek odpovídající fyzickému vstupu.')
    selected=coupling['applied_heat_ports']
    zones={z.id:z for z in physical.zones}
    if not selected or not set(selected)<=set(zones):
        raise ValueError('Část E vyžaduje skutečné zóny s tepelnými toky úpravy vlhkosti.')
    report={}
    for zid,selection in selected.items():
        zone=zones[zid]
        ports=sources(zone.signed_room_system_heat)
        matched=[port for port in ports if port.source_recipe_sha256==selection['recipe_sha256']
                 and port.source_result_sha256==selection['result_sha256']]
        if len(matched)!=1 or matched[0].role!='actual':
            raise ValueError(f'{zid}: část E vyžaduje přesně jeden hodnocený tok úpravy vlhkosti.')
        port=matched[0]
        by_mode={mode:[] for mode in MODES}
        by_month={month:{mode:[] for mode in MODES} for month in range(1,13)}
        for index,(hour,result) in enumerate(zip(zone.hours[744:],thermal['hourly'],strict=True)):
            power=result['zones'][zid]['power_w']
            if not math.isfinite(power):
                raise ValueError(f'{zid}: chybí konečný hodinový výkon pro bilanci části E.')
            mode='heating' if power>1e-7 else 'cooling' if power< -1e-7 else 'free'
            by_mode[mode].append((port.convective_w[index],port.radiant_w[index]))
            all_heat=math.fsum(p.convective_w[index]+p.radiant_w[index] for p in ports)
            by_month[hour.month][mode].append(all_heat/1000)
        native=thermal['monthly_zone_balance']['zones'][zid]
        if [row['month'] for row in native]!=list(range(1,13)):
            raise ValueError(f'{zid}: chybí 12 měsíců bilance tepelného modelu.')
        max_residual=0.
        for month in native:
            for mode,values in by_month[month['month']].items():
                source=month['modes'][mode]
                residual=abs(source['signed_room_system_heat_kwh']-math.fsum(values))
                bound=1e-8+8*len(values)*math.ulp(1.)*max(1.,math.fsum(abs(v) for v in values))
                if source['hours']!=len(values) or not math.isfinite(residual) or residual>bound:
                    raise ValueError(f'{zid}: režimové členy části E neodpovídají měsíční tepelné bilanci.')
                max_residual=max(max_residual,residual)
        total=_row(list(zip(port.convective_w,port.radiant_w,strict=True)))
        if any(not math.isclose(total[key],selection[key],abs_tol=1e-8,rel_tol=0.)
               for key in ('convective_kwh','radiant_kwh')):
            raise ValueError(f'{zid}: roční toky části E neodpovídají použitým tokům soustavy.')
        report[zid]=dict(by_mode={mode:_row(values) for mode,values in by_mode.items()},annual=total,
            maximum_monthly_reconciliation_error_kwh=max_residual,source_basis=port.source_basis.model_dump(mode='json'),
            source_result_sha256=port.source_result_sha256)
    result=dict(method=METHOD,input_sha256=input_sha,zones=report,
        by_mode={mode:_combine([row['by_mode'][mode] for row in report.values()]) for mode in MODES},
        annual=_combine([row['annual'] for row in report.values()]),counts_as_utilizable_gain=False)
    if include_load_effect:
        result['load_effect']=_load_effect(physical,thermal,selected)
    return result
