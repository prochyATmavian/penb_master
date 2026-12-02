"""Independent thermal recalculation of a public, genuinely issued PENB.

The source's calculated energy totals are NEVER solver inputs. Missing physical
parameters are explicit research assumptions and block a final valid PENB.
The source's March2025 proposed state is kept distinct from later equipment.
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building,penb_climate,penb_profiles,penb_solar,penb_czech
from backend.penb_ground_basement import Basement
from scripts.validate_public_penb_native import lighting_component


ELEMENTS=[
    ('STN-6','SV Fasáda','wall','outdoors',5.6,.137,45,90),
    ('STN-7','SZ Fasáda','wall','outdoors',46.9,.137,315,90),
    ('STN-8','JV Fasáda','wall','outdoors',38.9,.137,135,90),
    ('STN-9','JZ Fasáda','wall','outdoors',77.8,.137,225,90),
    ('STR-13','Pojezdová plocha nad1.PP','roof','outdoors',15.6,.119,0,0),
    ('STR-14','Terasa2.NP','roof','outdoors',8.1,.136,0,0),
    ('STR-15','Plochá střecha','roof','outdoors',70.7,.128,0,0),
    ('PDL-12','Podlaha nad exteriérem','floor','outdoors',17.9,.115,0,180),
    ('STN(z)-10','Fasáda pod terénem','wall','ground',48.2,.176,0,90),
    ('PDL(z)-11','Podlaha na terénu','floor','ground',75.8,.111,0,180),
    ('VYP-1','SZ Okna','window','outdoors',26.9,.7,315,90),
    ('VYP-2','JV Okna','window','outdoors',10.5,.7,135,90),
    ('VYP-3','SZ Dveře','door','outdoors',2.4,.9,315,90),
    ('VYP-4','JV Dveře','door','outdoors',2.6,.9,135,90),
    ('VYP-5','JZ Dveře','door','outdoors',1.9,.9,225,90),
]


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def prepare(source,out):
    if out.exists():raise ValueError('Use a fresh calculation destination.')
    out.mkdir(parents=True)
    actual_source=source/'published-penb-A.pdf'
    if not actual_source.is_file():raise FileNotFoundError(actual_source)
    basis=dict(title='RD Hlušičkova A, declared envelope and systems of issued PENB704343.0',
        edition='PENB17.03.2025, proposed state; not verified as-built',sha256=sha(actual_source),
        locator='PDF3: geometry; PDF8:15physical envelope rows; PDF9: declared system parameters')
    assumptions=[
        dict(id='net_area',value=163.64,unit='m2',status='estimated',reason='Plocha osvětlení163,64m² je použita jako pracovní čistá plocha, protože čistá plocha celé tepelné zóny není jednoznačně zveřejněná.',resolution='Doložit výkaz čistých ploch z původního zadání a vyjasnit rozdíl proti marketingovým150,70m².'),
        dict(id='air_volume',value=163.64*2.7,unit='m3',status='estimated',reason='Vnitřní vzduchový objem je odhadnut z čisté plochy a světlé výšky2,7m, protože679,4m³ v PENB je vnější objem.',resolution='Doplnit řezy nebo původní čistý vzduchový objem.'),
        dict(id='ground_exposed_perimeter',value=30.,unit='m',status='estimated',reason='Exponovaný obvod suterénu je pracovní30m a průměrná hloubka je48,2/30m, protože plochy zemních konstrukcí neurčují jejich obvod.',resolution='Doplnit kótovaný půdorys, průběh terénu a oddělení společné stěny se sousedem.'),
        dict(id='soil',value={'conductivity_w_mk':1.5,'capacity_j_m3k':1800000},unit='declared',status='estimated',reason='Vlastnosti zeminy nejsou ve veřejných podkladech doložené a jsou výslovným pracovním scénářem.',resolution='Doplnit geologický podklad nebo schválenou normovou volbu pro danou zeminu.'),
        dict(id='capacities',value=175000.,unit='J/(m2K)',status='estimated',reason='Neprůsvitné prvky používají výslovně zvolenou těžkou tříduB.14 a vnitřní rozloženíI, protože přesné hmotné vrstvy nejsou zveřejněné.',resolution='Doplnit skladby a doložit třídu nebo kapacitu každého prvku; střechy nepovažovat automaticky za shodné.'),
        dict(id='glazing',value={'g_normal':.7,'Fw':.9,'glass_fraction':.75},unit='ratio',status='estimated',reason='Optika používá obecný trojsklový výchozí scénářB.21/B.22, protože skutečné g a podíl rámů nejsou uvedené.',resolution='Doplnit tabulku výplní nebo prohlášení výrobce pro g a skutečné rozměry rámů.'),
        dict(id='shading',value=.75,unit='ratio',status='estimated',reason='Paušální pevné stínění0,75 nezachycuje nezveřejněnou geometrii sousedů, přesahů a chod aktivních žaluzií.',resolution='Doložit horizont a vlastní stínicí prvky a zvolit normové řízení žaluzií.'),
        dict(id='mechanical_schedule',value={'average_operating_m3_h':134.,'start':7,'end':19,'when_off':'MPO Ob‌yt2 fresh-air requirement supplied naturally, no recovery'},unit='hours_start',status='estimated',reason='Zveřejněný 50% provoz VZT je pracovně rozložen do 07–19 h a po vypnutí zůstává hygienické větrání podle profilu MPO, protože vypnutí ventilátoru neprokazuje nulový přívod čerstvého vzduchu.',resolution='Získat původní kalendář VZT a způsob plnění hygienického větrání mimo její provoz.'),
        dict(id='lighting_calendar',value={'profile_peak_lux':150.,'actual_specific_power_w_m2_lx':.027,'maintenance_factor':.8,'daylight_factor':1.,'room_index':1.25,'direct_indirect':'90/10','occupancy':'FO from hourly absence and FOc=.95'},unit='declared_and_assumed',status='partly_documented',reason='Hodinová osvětlenost je MPO lux krát využití plochy; průměrných100 lx se nesmí znovu použít ke změně amplitudy a činitelFOc není konstantní hodinovýFO; p=.027, index místnosti a rozdělení toku jsou výslovné pracovní volby srovnávacího scénáře.',resolution='Doplnit skutečné členění osvětlení a ověřit pracovní index místnosti, měrný příkon a udržovací činitel proti původnímu zadání.'),
        dict(id='reference_ventilation_fans',value={'fan_count':2,'rated_flow_m3_h':325.,'sfp_max_ws_m3_per_fan':1500.},unit='declared_and_assumed',status='partly_documented',reason='Rovnotlaké větrání předpokládá dva referenční ventilátory a jejich hodinový příkon vychází z průtokového polynomu přílohy 1, nikoli z měsíčního činitele 0,7.',resolution='Ověřit skutečný počet a zapojení ventilátorů proti původnímu zadání.'),
        dict(id='infiltration',value=.05,unit='1/h',status='estimated',reason='Přídavná infiltrace0,05h⁻¹ je výslovný scénář, protože n50 ani původní infiltrační model nejsou zveřejněné.',resolution='Doložit n50 a expozici nebo původní normový model infiltrace.'),
        dict(id='reference_capacity',value={'area_capacity':165000.,'mass':'I'},unit='J/(m2K)',status='unverified_interpretation',reason='Převod české referenční kapacity na hodinové uzly není uzavřený a tato reference zachovává výslovnou variantuI.',resolution='Uzavřít českou konvenci a porovnat identický referenční model v obou programech.'),
        dict(id='dhw',value={'volume_m3_y':58.,'hot_c':60.,'cold_c':10.,'distribution':.766},unit='declared',status='partly_documented',reason='Roční objem a účinnost jsou z PENB, ale teploty60/10°C a význam samostatných zásobníkových ztrát nebyly doložené.',resolution='Doplnit teploty TV, zásobník a rozvody a ověřit hranici zveřejněné účinnosti.'),
        dict(id='auxiliary',value=0.,unit='W',status='missing',reason='Neuvedené pomocné příkony vytápění a TV se nesmějí vydávat za nulové; jejich energie proto zůstává v tomto částečném účetnictví mimo výsledek.',resolution='Doplnit příkony a provozní doby čerpadel, regulace a zásobníku před sestavením konečné dodané energie.'),
    ]
    climate=penb_climate.hourly();profile=penb_profiles.expand('Obyt2')
    planes={'HOR':dict(azimuth_deg=0.,tilt_deg=0.)}
    for _,_,_,b,_,_,az,tilt in ELEMENTS:
        if b=='outdoors' and tilt!=180:planes[f'a{az}t{tilt}']=dict(azimuth_deg=az,tilt_deg=tilt)
    solar=penb_solar.mpo_perez(climate,planes)
    net=163.64;volume=net*2.7
    month_mean=[math.fsum(h['temperature_c'] for h in climate if h['month']==m)/sum(h['month']==m for h in climate) for m in range(1,13)]
    soil_args=dict(method='ISO-13370:2017-basement',source_basis=basis,area_m2=75.8,
        exposed_perimeter_m=30.,wall_thickness_m=.3,ground_conductivity_w_mk=1.5,
        ground_volumetric_capacity_j_m3k=1800000.,interior_surface_resistance_m2k_w=1/5.83,
        exterior_surface_resistance_m2k_w=.04,wall_interior_surface_resistance_m2k_w=1/7.63,
        wall_exterior_surface_resistance_m2k_w=.04,basement_depth_m=48.2/30.,operation='heated',
        internal_mean_c=20.,internal_amplitude_k=0.,external_mean_c=math.fsum(h['temperature_c'] for h in climate)/8760,
        external_amplitude_k=(max(month_mean)-min(month_mean))/2,minimum_temperature_month=month_mean.index(min(month_mean))+1,
        internal_lead_months=0.,external_lag_months=1.,perimeter_bridge_w_mk=0.)
    facade=sum(e[4] for e in ELEMENTS if e[3]=='outdoors' and e[7]==90)
    window_ratio=sum(e[4] for e in ELEMENTS if e[2]=='window')/facade
    inputs={};results={};environment=[]
    for mode in ['actual','reference']:
        lighting=lighting_component(profile,basis,net,reference=mode=='reference')
        surfaces=[]
        ground_floor_u=.111 if mode=='actual' else .7*.45
        ground_wall_u=.176 if mode=='actual' else .7*.45
        ground=Basement(**soil_args,floor_resistance_m2k_w=1/ground_floor_u-1/5.83-.04,
            wall_resistance_m2k_w=1/ground_wall_u-1/7.63-.04)
        for id_,name,kind,boundary,a,u,az,tilt in ELEMENTS:
            if mode=='reference':
                un=.45 if boundary=='ground' else .3 if kind=='wall' else 1.5 if kind=='window' else 1.7 if kind=='door' else .24
                u=min(.7*un,.7*(1.5+.4-window_ratio))
            hci=.7 if tilt==180 else 5. if tilt==0 else 2.5
            rsi=.13 if kind in ['window','door'] else 1/(hci+5.13)
            rse=.04 if kind in ['window','door'] else 1/24.14
            if boundary=='ground':rse=.04
            r=1/u-rsi-rse
            if boundary=='ground':r=ground.floor_resistance_m2k_w if kind=='floor' else ground.wall_resistance_m2k_w
            transparent=kind=='window'
            s=dict(id=id_,kind='window' if kind in ['window','door'] else 'opaque',boundary=boundary,
                area_m2=a,resistance_m2k_w=r,capacity_j_m2k=0. if kind in ['window','door'] else 175000.,
                mass_class='I',solar_absorptance=.6 if boundary=='outdoors' and kind not in ['window','door'] and tilt!=180 else 0.,
                window_solar_transmittance=((.7*.9 if mode=='actual' else .5)*.75*.75 if transparent else 0.),
                solar_plane=f'a{az}t{tilt}' if boundary=='outdoors' and tilt!=180 else 'HOR',
                hci_w_m2k=hci,hri_w_m2k=5.13,hce_w_m2k=20.,hre_w_m2k=4.14,
                sky_view=(1. if tilt==0 else .5) if boundary=='outdoors' and tilt!=180 else 0.,
                **(dict(ground_role='floor' if kind=='floor' else 'wall') if boundary=='ground' else {}))
            surfaces.append(s)
            if mode=='actual':environment.append(dict(id=id_,name=name,kind=kind,boundary=boundary,area_m2=a,u_w_m2k=u,azimuth_deg=az,tilt_deg=tilt,source_page=8))
        hours=[];lights=[];fan=[]
        for w,p in zip(climate,profile['hours']):
            n=len(hours);on=7<=n%24<19
            q=134. if on else 0.
            eff=(.9 if mode=='actual' else 0.)
            # A stopped fan is not evidence that hygienic fresh-air demand
            # disappears. The earlier calculation is retained separately.
            natural=0. if on else (p['air_changes_h'] or 0.)*volume
            flow=q*(1-eff)+natural+.05*volume
            # The equivalent hourly lux already contains the area/usage
            # fraction; FO is calculated from hourly absence, not replaced
            # by the control parameter FOc or a published annual mean lux.
            light=lighting['hourly'][n]['total_wh']/1000
            person_gain=net*(p['people_sensible_w_m2'] or 0)
            equipment=net*(p['equipment_w_m2'] or 0)
            hours.append(dict(month=w['month'],hour_ending=w['hour_end'],temperature_c=w['temperature_c'],
                irradiation_w_m2={plane:values[n] for plane,values in solar['planes'].items()},
                heating_setpoint_c=20.,cooling_setpoint_c=80.,airflow_m3_h=flow,
                internal_gains_w=person_gain+equipment+light*800,
                heating_enabled=True,cooling_enabled=False))
            lights.append(light)
            fan.append(q*1662./3600*.7/1000 if mode=='actual' else
                2*penb_czech.fan_reference_sfp(q,325.)['electrical_power_w']/1000)
        zone=dict(id='Z1',name='Rodinný dům, stav dle PENB17.03.2025',method='EPB-Center-3.00-research',
            scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=basis,
            solar_data_policy='nonnegative',floor_area_m2=net,air_furniture_capacity_j_m2k=10000. if mode=='actual' else 165000.,
            air_capacity_wh_m3k=.3364511111111111,internal_convective_fraction=.4,solar_convective_fraction=.1,
            heating_convective_fraction=.4,cooling_convective_fraction=.4,
            heating_capacity_w=10000000.,cooling_capacity_w=0.,thermal_bridges_w_k=(.02 if mode=='actual' else .014)*sum(e[4] for e in ELEMENTS),
            sky_temperature_difference_k=11.,initial_temperature_c=20.,warmup_hours=744,
            surfaces=surfaces,hours=hours[-744:]+hours,ground=ground.model_dump(mode='json'))
        building=epb_building.Building(name='RD Hlušičkova A / '+mode,method='EPB-Center-3.00-coupled-research',
            scope='coupled_zones_shared_partitions',source_basis=basis,zones=[zone],partition_coupling='uncoupled_iso52016')
        thermal=epb_building.calculate(building,include_hourly=True)
        # A separately labelled annual declared-performance calculation; no
        # invented time budget for HP/bivalent dispatch and no fitted loads.
        need=thermal['annual_heating_need_kwh']
        demand=need/(.92*.83) if mode=='actual' else need/(.9*.88)
        hp_e=demand*.94/4.2 if mode=='actual' else 0.
        resistance_e=demand*.06/.95 if mode=='actual' else 0.
        ambient=demand*.94-hp_e if mode=='actual' else 0.
        useful_dhw=58000*4.18*50/3600
        dhw_gen=useful_dhw/.766 if mode=='actual' else useful_dhw/.85
        dhw_e=dhw_gen*(.94/2.9+.06/.95) if mode=='actual' else 0.
        dhw_ambient=dhw_gen*.94*(1-1/2.9) if mode=='actual' else 0.
        electricity=hp_e+resistance_e+dhw_e+sum(lights)+sum(fan)
        gas=demand/.92+dhw_gen/.88 if mode=='reference' else 0.
        delivered=electricity+gas+ambient+dhw_ambient
        primary=2.1*electricity+gas
        results[mode]=dict(thermal=thermal,annual_systems=dict(
            method='declared_annual_performance_and_coverage_research',
            heating_generator_output_kwh=demand,heating_hp_electricity_kwh=hp_e,
            heating_resistance_electricity_kwh=resistance_e,heating_ambient_kwh=ambient,
            dhw_useful_kwh=useful_dhw,dhw_generator_output_kwh=dhw_gen,
            dhw_electricity_kwh=dhw_e,dhw_ambient_kwh=dhw_ambient,
            lighting_kwh=math.fsum(lights),ventilation_fans_kwh=math.fsum(fan),
            electricity_excluding_unknown_auxiliary_kwh=electricity,gas_kwh=gas,
            delivered_excluding_unknown_auxiliary_kwh=delivered,
            nonrenewable_primary_excluding_unknown_auxiliary_kwh=primary,
            final_delivered_energy_complete=False,final_primary_energy_complete=False,
            zero_placeholder_for_unknown_auxiliary_is_not_a_physical_zero=True,
            normative_system_method_accepted=False))
        inputs[mode]=building.model_dump(mode='json')
        (out/(mode+'-input.json.gz')).write_bytes(gzip.compress(building.model_dump_json().encode(),mtime=0))
        (out/(mode+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(results[mode],separators=(',',':')).encode(),mtime=0))
        with (out/(mode+'-hourly.csv')).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=['hour_of_year','power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c'])
            writer.writeheader()
            for n,h in enumerate(thermal['hourly'],1):writer.writerow(dict(hour_of_year=n,**h['zones']['Z1']))
        print(mode,need,primary,flush=True)
    dump(out/'assumptions.json',assumptions);dump(out/'envelope-inputs.json',environment)
    # Only AFTER both independent simulations have completed do we read the
    # public report's aggregate outputs, kept in a distinct comparison file.
    expected=dict(heating_need_kwh=5.76*1000,delivered_kwh=13.4*1000,
        nonrenewable_primary_kwh=10.8*1000,energy_reference_area_m2=209.8,
        source_sha256=sha(actual_source),source_pages=dict(heating=9,delivered=4,primary=5),
        published_values_have_printing_uncertainty=True,not_accepted_as_ground_truth=True)
    own=results['actual'];systems=own['annual_systems']
    comparison=dict(building='RD Hlušičkova A',model_state='proposed_in_PENB_2025-03-17',
        published=expected,ours=dict(heating_need_kwh=own['thermal']['annual_heating_need_kwh'],**systems),
        thermal_difference_kwh=own['thermal']['annual_heating_need_kwh']-expected['heating_need_kwh'],
        same_physical_inputs_proven=False,material_assumptions=assumptions,
        prior_preliminary_run='public-calculation; fan-off ventilation and lighting input amplitude corrected without using published energy targets',
        changes_justified_by_inputs_not_output_fitting=True,
        inputs_from_published_thermal_areas_not_energy_outputs=True,
        native_energie_recalculated=False,native_deksoft_recalculated=False,
        reason='Úplné shodné vstupy a stejný stavební stav nejsou doložené; odchylka proto neidentifikuje chybu žádného programu.',
        source_conflicts=[dict(id='cooling',reason='PENB17.03.2025 neobsahuje chlazení, zatímco standardy zveřejněné v05/2025 uvádějí klimatizaci.',resolution='Oddělit oba stavy a doplnit chlazení pouze do pozdější doložené varianty.'),
            dict(id='ventilation',reason='PENB uvádí0,32MWh celkové energie větrání a0,19MWh provozu VZT, ale nezveřejňuje rozklad zbývající pomocné energie.',resolution='Získat podrobný výpočtový protokol nebo původní zadání příkonů a provozních hodin.')],
        can_issue=False,complete_unsigned_penb=False)
    dump(out/'comparison.json',comparison)
    manifest=dict(schema='public-penb-tabular-working-1',source_basis=basis,
        source_files={p.name:sha(p) for p in source.iterdir() if p.suffix in ['.pdf','.html']},
        producer_sha256=sha(Path(__file__)),thermal_implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        climate_sha256=penb_climate.EXPECTED_SHA256,energyplus_used=False,
        cases=['actual','reference'],hours_per_case=8760,geometry_mesh_created=False,
        uses_net_tabulated_surfaces_without_reinvented_mesh=True,source_area_sum_m2=sum(e[4] for e in ELEMENTS),
        unknown_inputs_block_final_penb=True,can_issue=False)
    dump(out/'manifest.json',manifest)
    return comparison


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();prepare(a.source.resolve(),a.output.resolve())
