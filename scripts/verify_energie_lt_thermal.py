"""Full source-input thermal recalculation; expected LT outputs enter only AFTER.

Current2026.0LT test fixture, never a normative calibration or generic default.
Unresolved source choices remain explicit and prevent whole-building acceptance.
"""
import argparse,gzip,hashlib,html,json,math,sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import epb_building as b,epb_ground,penb_solar_iso,penb_climate,penb_shading,penb_energie_lighting_replay
from backend import penb_energie_system_replay as native,penb_systems,penb_unconditioned
from backend import penb_pressure_airflow

BASE=native.BASE
LAYERS={
 'wall':[(.005,.87,840,1600),(.3,.25,960,900),(.004,.7,840,1300),(.2,.042,840,155),(.003,.75,840,1000),(.003,.8,840,1750)],
 'plinth':[(.005,.87,840,1600),(.3,.25,960,900),(.004,.7,840,1300),(.12,.034,2060,30),(.003,.75,840,1000),(.003,.8,840,1750)],
 'ceiling':[(.015,.87,840,1600),(.2,1.15,840,1200),(.2,.039,840,15.5)],
 'floor':[(.015,1.01,840,2000),(.055,1.2,840,2100),(.08,.035,1270,25)]}
WALLS=[(30.75,'W'),(55.25,'N'),(32.,'E'),(48.5,'S')]
PLINTH=[(1.8,'W'),(3.,'N'),(1.8,'E'),(3.,'S')]
WINDOWS=[(2.25,'W',.71), (1.5,'E',.64),(6.,'S',.81),(1.5,'W',.70),(.25,'N',.70),(1.,'E',.58),(3.,'S',.70),(2.,'N',.67)]
ATTIC=[(11.51,'W','wall'),(11.51,'E','wall'),(42.43,'S','roof'),(42.43,'N','roof'),(4.18,'N','wall'),(4.18,'S','wall')]
SKY_INPUTS=ROOT/'validation/penb/energie-lt-sky-inputs-2026-10-21'


def source_sky_views():
    """An explicit source override must not be replaced by geometric defaults.

    The zeroes were independently read in the original native input copy,
    including all eight openings; they are not fitted output corrections.
    """
    data=json.loads((SKY_INPUTS/'sky-inputs.json').read_text())
    for name,expected in data['proof_files'].items():
        if Path(name).name!=name or native.sha(SKY_INPUTS/name)!=expected:
            raise ValueError('Native sky-view input evidence changed')
    for name,expected in data['source_files'].items():
        if Path(name).name!=name or native.sha(BASE/'run-001'/name)!=expected:
            raise ValueError('Sky-view evidence belongs to another native input')
    groups={k:[r for r in data['rows'] if r['kind']==k] for k in ['opaque','window']}
    for kind,expected in [('opaque',WALLS+PLINTH),('window',WINDOWS)]:
        if len(groups[kind])!=len(expected):raise ValueError('Incomplete source sky-view mapping')
        for index,(row,source) in enumerate(zip(groups[kind],expected),1):
            if row['index']!=index or row['area_m2']!=source[0] or row['tilt_deg']!=90:
                raise ValueError('Native sky-view source order or area changed')
            if not 0<=row['factor']<=1:raise ValueError('Invalid declared sky-view factor')
    return groups,native.sha(SKY_INPUTS/'sky-inputs.json')


def source():
    manifest=json.loads((BASE/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        if not (BASE/name).resolve().is_relative_to(BASE.resolve()) or native.sha(BASE/name)!=expected:raise ValueError('Original native fixture changed')
    file=BASE/'run-001/derived/Demo LT 2026_Konstrukce.txt'
    return dict(title='Original Energie2026.0LT source-input fixture',edition='2026.0LT',sha256=native.sha(file),
        locator='Native construction layer protocol + original input/profile block; no native output heating need or air-flow used')


def source_pressure():
    help_file=ROOT/'validation/penb/kcad-current-2026-10-21/help-text.json'
    basis=dict(title='Original LT geometry, options and current EN16798-7 informative defaults',
        edition='2026.0LT source; 2026.11 help1022/1023/540',sha256=native.sha(help_file),
        locator='Vair234; externalV300/referenceArea120 gives2.5m; facade193.6; no exposed roof behind attic; high shielding, urban, cross ventilation')
    selection=penb_pressure_airflow.DefaultPaths(source_basis=basis,n50_air_changes_h=.6,air_volume_m3=234,
        zone_height_m=300/120,zone_base_height_m=0,outdoor_facade_area_m2=193.6,outdoor_roof_area_m2=0,roof_tilt_deg=0,
        shielding='shielded',cross_ventilation=True,terrain='urban',informative_default_selection_basis=basis,
        meteorological_roughness_and_topography_one_confirmed=True,site_topography_one_confirmed=True,
        geometry_is_external_air_boundary_confirmed=True,balanced_background_flows_only_confirmed=True)
    return penb_pressure_airflow.ThermalEnvelope.model_validate(penb_pressure_airflow.default_paths(selection)['thermal_envelope'])


def build(label,*,attic_method='external_58',pressure=None,input_block=None):
    basis=source();source_blocks=native.blocks();input_header,inputs=input_block if input_block is not None else source_blocks[0]
    if len(inputs)!=8760 or input_header!=source_blocks[0][0]:raise ValueError('Invalid or unmapped native input profile')
    sky,sky_sha=source_sky_views()
    values=lambda column:np.array([native.number(row[column]) for row in inputs])
    climate=penb_climate.hourly();days=[i//24+1 for i in range(8760)];he=[i%24+1 for i in range(8760)]
    # Latitude/longitude as observed in the native global input controls.
    geometry=penb_solar_iso.sun_path(days,he,50.1,15.34,1)
    up=np.sin(np.radians(geometry['altitude_deg']));beam=np.array([r['beam_horizontal_w_m2'] for r in climate])
    if np.any((up<=0)&(beam>0)):raise ValueError('Positive horizontal beam below the declared native horizon; time convention needs resolution')
    dni=np.divide(beam,up,out=np.zeros(8760),where=up>0)
    solar=penb_solar_iso.transpose(days,he,[r['diffuse_horizontal_w_m2'] for r in climate],dni,
        {p:dict(azimuth_deg=a,tilt_deg=90) for p,a in [('N',0),('E',90),('S',180),('W',270)]},
        latitude_deg=50.1,longitude_deg=15.34,utc_offset_hours=1,ground_reflectivity=.1,epsilon_coefficient=1.014)
    planes={p:np.array(row['total_w_m2']) for p,row in solar['planes'].items()}
    planes['HOR']=np.array([r['global_horizontal_w_m2'] for r in climate])
    reference=label=='reference'
    for i,(_,direction,_) in enumerate(WINDOWS):
        fc=.2 if reference and direction in ['E','S','W'] else .9
        factors=penb_shading.manual_factors(planes[direction],closed_factor=fc)['factors']
        planes['win'+str(i)]=planes[direction]*np.array(factors)
    lighting=penb_energie_lighting_replay.calculate((input_header,inputs),label)
    light=np.array([h['total_wh'] for h in lighting['result']['hourly']])
    # Source: average luminous efficiency20%; all HVAC gain options disabled.
    internal=90*(values(7)+values(8))+.8*light+values(12)
    resistance={k:math.fsum(d/lam for d,lam,_,_ in rows) for k,rows in LAYERS.items()}
    capacity={k:math.fsum(d*c*rho for d,_,c,rho in rows) for k,rows in LAYERS.items()}
    if reference:resistance.update(wall=1/.21-.17,plinth=1/.21-.17,ceiling=1/.21-.2,floor=1/.315-.17)
    month=[int(w['month']) for w in climate];te=[w['temperature_c'] for w in climate]
    monthly=[math.fsum(t for t,m in zip(te,month) if m==i)/month.count(i) for i in range(1,13)]
    # Explicit standard-input convention; native exact C.4 temperature
    # convention still needs independent confirmation and is not fitted.
    ground=epb_ground.ISOSlab(method='ISO-13370:2017-slab-no-edge-insulation' if reference else 'ISO-13370:2017-slab-annex-D-edge-insulation',
        source_basis=basis,area_m2=60,exposed_perimeter_m=32,wall_thickness_m=.5,
        floor_resistance_m2k_w=resistance['floor'],ground_conductivity_w_mk=2,ground_volumetric_capacity_j_m3k=2e6,
        interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
        floor_u_exterior_surface_resistance_m2k_w=0,hourly_interior_surface_resistance_m2k_w=1/5.83,
        periodic_penetration_method='H.1_table',periodic_soil_category='sand_gravel',
        perimeter_bridge_w_mk=0,internal_mean_c=20,internal_amplitude_k=0,external_mean_c=math.fsum(te)/8760,
        external_amplitude_k=(max(monthly)-min(monthly))/2,minimum_temperature_month=monthly.index(min(monthly))+1,
        monthly_internal_temperatures_c=[20.]*12,monthly_external_temperatures_c=monthly,monthly_temperature_basis=basis,
        edge_insulation=[] if reference else [epb_ground.EdgeInsulation(source_basis=basis,orientation='vertical',thickness_m=.2,
            conductivity_w_mk=.034,width_or_depth_m=.9,small_compared_to_building_width_confirmed=True,
            junction_psi_already_includes_this_insulation=False)])
    def surface(id_,area,key,plane,*,boundary='outdoors',tilt=90):
        indoor=.7 if tilt>150 else 5 if tilt<30 else 2.5
        return dict(id=id_,kind='opaque',boundary=boundary,area_m2=area,resistance_m2k_w=resistance[key] if key!='roof' else 1/2.5-.17,
            capacity_j_m2k=capacity[key] if key!='roof' else 110000,mass_class='I' if key!='roof' else 'D',
            solar_absorptance=.6 if boundary=='outdoors' else 0,window_solar_transmittance=0,
            solar_plane=plane,hci_w_m2k=indoor,hri_w_m2k=5.13,hce_w_m2k=20 if boundary=='outdoors' else 0,
            hre_w_m2k=4.14 if boundary=='outdoors' else 0,sky_view=.5 if boundary=='outdoors' else 0)
    surfaces=[surface('wall'+str(i),a,'wall',p) for i,(a,p) in enumerate(WALLS)]
    surfaces +=[surface('plinth'+str(i),a,'plinth',p) for i,(a,p) in enumerate(PLINTH)]
    for s,row in zip(surfaces,sky['opaque']):s['sky_view']=row['factor']
    for i,(a,p,glass) in enumerate(WINDOWS):
        uw=(1.19 if i==7 else 1.05) if reference else (.9 if i==7 else .7)
        s=surface('window'+str(i),a,'wall','win'+str(i))
        s.update(kind='window',capacity_j_m2k=0,resistance_m2k_w=1/uw-.17,solar_absorptance=0,
            window_solar_transmittance=(.5 if reference else .55)*.9*glass,sky_view=sky['window'][i]['factor'])
        surfaces.append(s)
    surfaces.append(surface('floor',60,'floor','HOR',boundary='ground',tilt=180))
    heat_setpoint=values(1)
    def hours(af,flow,gains,heated):
        annual=[dict(month=int(w['month']),hour_ending=int(w['hour_end']),temperature_c=w['temperature_c'],
            wind_speed_m_s=w['wind_m_s'],irradiation_w_m2={p:float(row[n]) for p,row in planes.items()},
            heating_setpoint_c=float(heat_setpoint[n]) if heated else -50,cooling_setpoint_c=80,
            airflow_m3_h=float(flow[n]),internal_gains_w=float(gains[n]),heating_enabled=heated,cooling_enabled=False) for n,w in enumerate(climate)]
        return annual[-744:]+annual
    bridge_factor=.7 if reference else 1
    zone=dict(id='RD',name='Native demo RD',method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass',
        source_basis=basis,solar_data_policy='nonnegative',floor_area_m2=90,air_furniture_capacity_j_m2k=165000,
        air_capacity_wh_m3k=1.204*.279,internal_convective_fraction=.4,solar_convective_fraction=.1,
        heating_convective_fraction=.4,cooling_convective_fraction=.4,heating_capacity_w=1e6,cooling_capacity_w=0,
        thermal_bridges_w_k=(193.6+60)*.02*bridge_factor,sky_temperature_difference_k=11,initial_temperature_c=20,
        warmup_hours=744,surfaces=surfaces,hours=hours(90,values(64),internal,True),ground=ground,pressure_infiltration=pressure)
    partitions=[];thermal_links=[];buffers=[];zones=[zone]
    # Attic envelope is ACTUAL in both native cases (outside thermal envelope).
    attic_surfaces=[]
    for i,(a,p,key) in enumerate(ATTIC):
        s=surface('attic'+str(i),a,key,p)
        if key=='wall':s['resistance_m2k_w']=math.fsum(d/lam for d,lam,_,_ in LAYERS['wall'])
        attic_surfaces.append(s)
    if attic_method=='external_58':
        ceiling=surface('ceiling',60,'ceiling','HOR',boundary='external_unconditioned',tilt=0)
        ceiling.update(buffer_id='attic',hce_w_m2k=5.83,hre_w_m2k=0)
        zone['surfaces'].append(ceiling)
        hi=60/(resistance['ceiling']+.2)+1.2*bridge_factor
        hext=sum(s['area_m2']*(1/(s['resistance_m2k_w']+.17)+.02) for s in attic_surfaces)+81*3*1.204*.279
        buffers=[penb_unconditioned.Buffer(id='attic',method='ISO52016-1:2017-external-unconditioned-58-59',source_basis=basis,
            external_conductance_w_k=[hext]*12,zone_conductance_w_k={'RD':[hi]*12},temperature_limit_factor=1,
            temperature_limit_basis=dict(basis,locator='Current508210 tableB.16 c=1, national selection not independently accepted'),
            direct_gains_w=[0]*9504,direct_gains_basis=dict(basis,locator='Closed opaque unoccupied attic; no windows or internal gains; E.3 transmitted-gain branch zero'),
            junction_conductance_w_k={'RD':1.2*bridge_factor})]
    elif attic_method=='capacitive_coupled':
        attic=dict(zone,id='attic',name='Native attic, alternative explicit-capacity interpretation',floor_area_m2=0,
            air_furniture_capacity_j_m2k=0,unconditioned=True,ground=None,pressure_infiltration=None,
            heating_capacity_w=0,cooling_capacity_w=0,surfaces=attic_surfaces,
            hours=hours(0,np.full(8760,81*3),np.zeros(8760),False),
            thermal_bridges_w_k=sum(s['area_m2'] for s in attic_surfaces)*.02)
        zones.append(attic)
        partitions=[dict(id='ceiling',zone_a='RD',zone_b='attic',kind='opaque',area_m2=60,
            resistance_m2k_w=resistance['ceiling'],capacity_j_m2k=capacity['ceiling'],mass_class='E',
            hci_a_w_m2k=5,hri_a_w_m2k=5.13,hci_b_w_m2k=.7,hri_b_w_m2k=5.13,source_basis=basis)]
        thermal_links=[dict(id='ceiling-bridge',zone_a='RD',zone_b='attic',conductance_w_k=1.2*bridge_factor,source_basis=basis)]
    else:raise ValueError('Unknown attic method')
    case=b.Building(name='Source-only current LT '+label,method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',
        source_basis=basis,zones=zones,partitions=partitions,thermal_links=thermal_links,external_unconditioned=buffers)
    unresolved=[dict(id='infiltration',reason='Zdrojové n50 je0,6/h, ale přesné normové tlakové koeficienty a převod větru ještě nejsou v tomto přepočtu připojené.',solution='Doplnit z aktuální EN16798-7 výšky, rozdělení netěsností a stínění větrem a ověřit hodinové hmotnostní průtoky.'),
        dict(id='native_attic_algorithm',reason='Protokol neuvádí, zda nativní hodinový výpočet půdy používá přímo rovnici58 nebo alternativní kapacitní model.',solution='Porovnat hodinové teploty půdy nebo izolovaný test obou doložených metod bez změn cílových výsledků.'),
        dict(id='source_precision',reason='Vnitřní transformace fyzických vrstev a kapacitních tříd na5uzlů není samostatným nativním mezivýsledkem potvrzená.',solution='Porovnat samostatné konstrukční testy a uzlové teploty, nikoli měnit kapacity podle ročního cíle.'),
        dict(id='ground_convention',reason='Statistiky zeminy jsou nyní výslovně odvozené z MPO a20°C uvnitř, ale identická nativní volba měsíčních vnitřních teplot není doložená.',solution='Vyčíst měsíční virtuální teploty a porovnat je po jednotlivých mezivýpočtech ISO13370, bez dosazování nativních výsledků do vstupu.')]
    if pressure:unresolved=[x for x in unresolved if x['id']!='infiltration']
    return case,dict(lighting_kwh=(light/1000).tolist(),dhw_l=(values(9)*1000).tolist()),dict(
        construction_resistance_m2k_w=resistance,construction_capacity_j_m2k=capacity,attic_method=attic_method,
        source_profile_input_only=True,vendor_output_used_as_input=False,solar_latitude_deg=50.1,solar_longitude_deg=15.34,
        sky_view_source_sha256=sky_sha,sky_view_source='Original native input controls76/129; explicit zeroes retained',
        normal_incidence_correction=.9,window_glass_fractions=[r[2] for r in WINDOWS],ground_model=epb_ground.calculate(ground),unresolved=unresolved)


def run(out,methods,include_source_pressure=False):
    out.mkdir(parents=True,exist_ok=True);source_blocks=native.blocks();results=[]
    for method in methods:
        for label,(header,target_rows) in zip(['actual','reference'],source_blocks[1:]):
            case,services,audit=build(label,attic_method=method,pressure=source_pressure() if include_source_pressure else None)
            stem=method+'-'+label
            (out/(stem+'-input.json.gz')).write_bytes(gzip.compress(case.model_dump_json().encode(),mtime=0))
            thermal=b.calculate(case,include_hourly=True)
            config,_=native.inputs();config.zones={'RD':config.zones['z']}
            meta=dict(mechanical_flow_m3_h=[0]*8760,lighting_kwh=services['lighting_kwh'],reference_lighting_kwh=services['lighting_kwh'],
                dhw_l=services['dhw_l'],fan_sfp_ws_m3=1500,fan_count=2,residential=True)
            service_input=dict(zones={'RD':meta},other_electricity_kwh=[0]*8760,pv_irradiation_w_m2=[0]*8760)
            systems=penb_systems.calculate(thermal,service_input,config,reference=label=='reference')
            # All native output columns are read only after independent solve.
            target=lambda key:np.array([native.number(row[header.index(key)]) for row in target_rows])
            expected=target('Energy need for heating [Wh]');power=np.array([r['zones']['RD']['power_w'] for r in thermal['hourly']])
            heat=thermal['annual_heating_need_kwh'];native_heat=float(expected.sum()/1000)
            native_total=float(target('Total energy use [Wh]').sum()/1000)
            errors=abs(power-expected)
            summary=dict(case=label,our_heating_need_kwh=heat,vendor_heating_need_kwh=native_heat,
                heating_difference_kwh=heat-native_heat,heating_difference_percent=100*(heat-native_heat)/native_heat,
                our_delivered_kwh=systems['annual_delivered_kwh'],vendor_delivered_kwh=native_total,
                delivered_difference_kwh=systems['annual_delivered_kwh']-native_total,
                heating_matching_source_output_precision_hours=int(np.sum(errors<=.0005)),maximum_hourly_power_difference_w=float(errors.max()),
                rms_hourly_power_difference_w=float(np.sqrt(np.mean(errors**2))),
                source_pressure_defaults_enabled=include_source_pressure,
                source_precision_is_normative_tolerance=False,whole_building_accepted=False,can_issue=False,
                maximum_energy_balance_residual_w=thermal['maximum_whole_zone_balance_error_w'],**audit)
            (out/(stem+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(dict(thermal=thermal,systems=systems,services=service_input,
                configuration=config.model_dump(mode='json')),ensure_ascii=False).encode(),mtime=0))
            (out/(stem+'-audit.json')).write_text(json.dumps(summary,ensure_ascii=False,indent=2))
            results.append(summary)
            print(json.dumps({k:v for k,v in summary.items() if k not in ['ground_model','unresolved']},ensure_ascii=False),flush=True)
    report=dict(cases=results,can_issue=False,whole_buildings_accepted=0,
        source_manifest_sha256=native.sha(BASE/'manifest.json'),producer_sha256=native.sha(Path(__file__)),
        kernel_sha256=b.IMPLEMENTATION_SHA256,expected_targets_modified=False,source_inputs_modified=False)
    (out/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    e=lambda v:html.escape(str(v));rows=[]
    for r in results:rows.append('<tr>'+''.join('<td>'+e(r[k])+'</td>' for k in ['case','attic_method','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent','delivered_difference_kwh'])+'</tr>')
    (out/'verification.html').write_text('<!doctype html><meta charset="utf-8"><title>Tepelný přepočet Energie2026LT</title><style>body{font:16px/1.5 system-ui;max-width:1200px;margin:40px auto;color:#203e39}td,th{padding:10px;border:1px solid #ccc}table{border-collapse:collapse}.note{background:#fff1d8;padding:20px}</style><h1>Samostatný tepelný přepočet vstupů Energie2026LT</h1><p class="note">Původní vstupy jsou zachované, potřeba tepla se počítá vlastním řešičem a nepřebírá se z výsledků Energie; rozdíly a chybějící shodné volby brání přijetí celého PENB.</p><table><tr><th>Budova</th><th>Metoda půdy</th><th>Náš výsledek kWh</th><th>Energie kWh</th><th>Rozdíl %</th><th>Rozdíl dodané energie kWh</th></tr>'+''.join(rows)+'</table><h2>Co zbývá a jak to ověřit</h2><ul>'+''.join('<li>'+e(x['reason'])+' '+e(x['solution'])+'</li>' for x in results[0]['unresolved'])+'</ul><p><a href="verification.json">Přesné výsledky a zdroje</a>; úplné opakovatelné vstupy a výsledky jednotlivých variant jsou uložené vedle tohoto souboru.</p>')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--methods',nargs='+',choices=['external_58','capacitive_coupled'],default=['external_58','capacitive_coupled'])
    p.add_argument('--source-pressure',action='store_true')
    args=p.parse_args();run(args.output_dir,args.methods,args.source_pressure)
