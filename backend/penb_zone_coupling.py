"""Audited uncoupled and simultaneous research zone-coupling branches.

The uncoupled ISO 52016-1 6.4.7 / 6.5.6.3.6–7 branch cuts partitions at their
mid-plane without duplicating capacity. The legacy ``annex_d_iterated`` input
selects a simultaneous physical system, not D.2's delayed surface boundary.
"""
import hashlib


def prepare(case):
    if case.partition_coupling=='annex_d_iterated':
        if case.air_links:raise ValueError('D.2 vyžaduje prostory s obousměrným prouděním nejprve sloučit do jedné zóny.')
        return case,dict(method='annex_d_iterated',annex_d_implemented=False,
            implementation='simultaneous_physical_wall_block_newton',
            legacy_input_enum='annex_d_iterated',
            annex_d_previous_hour_boundary_implemented=False,
            previous_hour_surface_used_as_initial_guess=True,
            simultaneous_physical_equations_closed=True,
            source_locator='ISO52016-1:2017 D.2 p175, current Czech508210 reviewed2026-10-25; method difference, not adoption',
            source_url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210',
            initial_boundary='Previous-hour physical surface temperatures used only as numerical initial guess',
            algorithm='Exact wall-interior elimination, previous-surface initialization, block Newton acceleration with damped fallback to numerical residual',
            normative_difference='D.2 prescribes the adjacent solid-partition surface temperature from the previous hour; this solver closes the current-hour simultaneous equations instead.',
            warning='Název vstupu annex_d_iterated je zachovaný kvůli kompatibilitě; větev řeší současnou fyzikální soustavu a nepředstavuje předepsanou zpožděnou hranici pevných příček podle D.2.',
            physical_capacity_duplicated=False,partitions_counted_once=True,normative_zoning_verified=False,
            national_method_selection_verified=False,relaxation=.5,solver_residual_w=1e-7,
            solver_accuracy_is_normative_acceptance_tolerance=False)
    if case.partition_coupling!='uncoupled_iso52016':
        return case,dict(method=case.partition_coupling,annex_d_implemented=False,
            normative_zoning_verified=False,partitions_counted_once=True)
    if case.air_links:
        raise ValueError('Tepelně nepropojené zóny nepřipouštějí proudění mezi zónami; podle přílohy D.2 nejdříve slučte prostory s obousměrným prouděním do jedné tepelné zóny, jednosměrné proudění vyžaduje jinou metodu.')
    if case.thermal_links:
        raise ValueError('Nepropojená větev nepřipouští současný přenos tepla přes mezizónové tepelné vazby.')
    raw=case.model_dump(mode='json');zones={z['id']:z for z in raw['zones']};audit=[]
    for p in raw['partitions']:
        # Node order a -> b. I mass is at b, E mass at a. A centred mass
        # is split equally at the two adiabatic cut nodes (class E).
        fractions,classes={
            'I':((0.,1.),('I','I')), 'E':((1.,0.),('I','I')),
            'IE':((.5,.5),('I','I')), 'D':((.5,.5),('D','D')),
            'M':((.5,.5),('E','E'))}[p['mass_class']]
        halves=[]
        for side,share,cls in zip(['a','b'],fractions,classes):
            id_='cut_'+hashlib.sha256((p['id']+'_'+side).encode()).hexdigest()[:24]
            half=dict(id=id_,kind=p['kind'],boundary='adiabatic',area_m2=p['area_m2'],
                resistance_m2k_w=p['resistance_m2k_w']/2,capacity_j_m2k=p['capacity_j_m2k']*share,
                mass_class=cls,hci_w_m2k=p['hci_'+side+'_w_m2k'],hri_w_m2k=p['hri_'+side+'_w_m2k'],
                hce_w_m2k=0.,hre_w_m2k=0.,solar_absorptance=0.,window_solar_transmittance=0.,
                sky_view=0.,solar_plane=next(iter(zones[p['zone_'+side]]['hours'][0]['irradiation_w_m2'])))
            zones[p['zone_'+side]]['surfaces'].append(half)
            halves.append(dict(surface_id=id_,zone_id=p['zone_'+side],capacity_share=share,
                resistance_m2k_w=half['resistance_m2k_w'],mass_class=cls))
        audit.append(dict(partition_id=p['id'],physical_capacity_j_k=p['area_m2']*p['capacity_j_m2k'],halves=halves))
    raw['partitions']=[]
    result=type(case).model_validate(raw)
    return result,dict(method='uncoupled_iso52016',source_locator='ČSN EN ISO 52016-1:2019 §6.4.7, §6.5.6.3.6–7, B.7; str. 65, 80 a 154',
        partition_cuts=audit,interzone_heat_transfer_w=0.,physical_capacity_duplicated=False,
        annex_d_implemented=False,normative_zoning_verified=False,
        warning='Volba nepropojených zón nenahrazuje ověření jejich vymezení, národních voleb a celé metody podle §7.2–7.3.')
