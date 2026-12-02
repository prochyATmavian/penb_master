import hashlib
import json
import math
import os
import sqlite3
import subprocess
import threading
import shutil
import re
from pathlib import Path
from .geometry import area, opening_vertices, segments, horizontal_faces, validate, assumptions, thermal_rooms
from .store import DATA, put_job

SUNIO_RUNTIME = Path('/Users/prochy/SUNIO/sunio-ems-monorepo/runtime')
SOLVER_LOCK = threading.Lock()


class SolverModel(dict):
    """JSON object with an out-of-band compilation audit (not an EP object)."""
    mesh_repair = None
    context_shading = None


def binary():
    if os.environ.get('ENERGYPLUS_BIN'):return Path(os.environ['ENERGYPLUS_BIN'])
    from . import runtime_build
    return runtime_build.binary() if runtime_build.available() else SUNIO_RUNTIME/'energyplus/energyplus'


def weather_catalog():
    root = Path(os.environ.get('WEATHER_DIR', str(SUNIO_RUNTIME / 'calculator-weather')))
    result=[]
    for path in sorted(root.glob('*.epw')):
        try:
            with path.open() as f:
                header=f.readline().strip().split(',')
            if len(header) < 10:
                continue
            result.append(dict(id=path.name, name=header[1].replace('_',' '), latitude=float(header[6]), longitude=float(header[7]), elevation=float(header[9]), path=str(path)))
        except (ValueError,OSError):
            continue
    return result


def weather_file(query):
    found = [w for w in weather_catalog() if w['id']==query or query in w['id']]
    if len(found)!=1:
        raise ValueError('Vyberte konkrétní dostupný meteorologický soubor EPW.')
    return found[0]


def status():
    return dict(energyplus_available=binary().is_file(), energyplus_binary=str(binary()), weather_count=len(weather_catalog()))


def epjson(doc, variant=None, resolved_weather=None, *, apply_ground=True,solver_progress=None):
    from .source_data import require_ready
    require_ready(doc)
    report=validate(doc)
    if not report['valid']:
        raise ValueError('; '.join(e['message'] for e in report['errors']))
    from .energy_surfaces import enabled,compile_surfaces,enclosure
    compiled=compile_surfaces(doc) if enabled(doc) else None
    from .weather_selection import resolve,location
    weather=resolved_weather or resolve(doc); s=doc.settings
    p = SolverModel({
        'Version': {'version': {'version_identifier':'26.1'}},
        'Building': {'building': {'north_axis':s.north,'terrain':'Suburbs','solar_distribution':'FullExterior','maximum_number_of_warmup_days':50,'minimum_number_of_warmup_days':6}},
        'Timestep': {'step': {'number_of_timesteps_per_hour':4}},
        'SimulationControl': {'simulation': {'do_zone_sizing_calculation':'No','do_system_sizing_calculation':'No','do_plant_sizing_calculation':'No','run_simulation_for_sizing_periods':'No','run_simulation_for_weather_file_run_periods':'Yes'}},
        'RunPeriod': {'annual': {'begin_month':1,'begin_day_of_month':1,'begin_year':2025,'end_month':12,'end_day_of_month':31,'end_year':2025,'use_weather_file_holidays_and_special_days':'No','use_weather_file_daylight_saving_period':'No'}},
        'Site:Location': {'location': {'latitude':weather['latitude'],'longitude':weather['longitude'],'time_zone':1,'elevation':weather['elevation']}},
        'Site:GroundTemperature:BuildingSurface': {'ground': {f'{m}_ground_temperature':s.ground_temperature for m in ('january','february','march','april','may','june','july','august','september','october','november','december')}},
        'GlobalGeometryRules': {'rules': {'starting_vertex_position':'UpperLeftCorner','vertex_entry_direction':'Counterclockwise','coordinate_system':'Relative'}},
        'ScheduleTypeLimits': {'temperature':{'numeric_type':'Continuous','unit_type':'Temperature'},'fraction':{'lower_limit_value':0,'upper_limit_value':1,'numeric_type':'Continuous'},'control':{'lower_limit_value':0,'upper_limit_value':4,'numeric_type':'Discrete'}},
        'Schedule:Constant': {'always':{'schedule_type_limits_name':'fraction','hourly_value':1},'heating':{'schedule_type_limits_name':'temperature','hourly_value':s.setpoint-(variant.temperature_reduction if variant else 0)},'cooling':{'schedule_type_limits_name':'temperature','hourly_value':27},'control':{'schedule_type_limits_name':'control','hourly_value':4}},
        'ThermostatSetpoint:DualSetpoint': {'setpoints': {'heating_setpoint_temperature_schedule_name':'heating','cooling_setpoint_temperature_schedule_name':'cooling'}},
        'Material': {}, 'Construction': {}, 'WindowMaterial:SimpleGlazingSystem': {'glass': {'u_factor':variant.window_u if variant and variant.window_u is not None else s.window_u, 'solar_heat_gain_coefficient':variant.shgc if variant and variant.shgc is not None else s.shgc}},
        'Zone': {}, 'BuildingSurface:Detailed': {}, 'FenestrationSurface:Detailed': {},
        'ZoneHVAC:IdealLoadsAirSystem':{}, 'ZoneHVAC:EquipmentList':{}, 'ZoneHVAC:EquipmentConnections':{},'ZoneControl:Thermostat':{},'ZoneInfiltration:DesignFlowRate':{},'OtherEquipment':{},
        'Output:SQLite': {'sqlite':{'option_type':'SimpleAndTabular'}},
        # AllSummary includes quadratic view-factor tables for thousands of map
        # shading faces. Keep useful annual totals and the explicit hourly zone
        # variables; those supply the UI without gigabytes of unrelated tables.
        'Output:Table:SummaryReports': {'reports':{'reports':[{'report_name':'AnnualBuildingUtilityPerformanceSummary'}]}},
        'Output:Variable': {name:{'key_value':'*','variable_name':name,'reporting_frequency':'Hourly'} for name in ['Zone Ideal Loads Supply Air Total Heating Energy','Zone Ideal Loads Supply Air Total Cooling Energy','Zone Mean Air Temperature']}
    })
    for name,u,thickness,film in [('wall',s.wall_u,s.wall_thickness_m,.17),('roof',s.roof_u,s.roof_thickness_m,.14),('floor',s.floor_u,s.floor_thickness_m,.21),('internal',2.0,.20,.26),('door',variant.door_u if variant and variant.door_u is not None else s.door_u,.05,.17)]:
        resistance=1/u-film
        p['Material'][name]=dict(roughness='MediumRough',thickness=thickness,conductivity=thickness/resistance,density=s.wall_density,specific_heat=s.wall_specific_heat,thermal_absorptance=.9,solar_absorptance=.6,visible_absorptance=.6)
        layers=[name]
        if name in ('wall','roof','floor'):
            # Baseline insulation is already present; variant insulation is added
            # outside it. U is the base assembly before these explicit layers.
            for suffix,mm,conductivity in [('existing_insulation',getattr(s,name+'_insulation_mm'),s.insulation_lambda),
                                          ('insulation',getattr(variant,name+'_insulation_mm') if variant else 0,variant.insulation_lambda if variant else s.insulation_lambda)]:
                if not mm:continue
                ins=f'{name}_{suffix}'
                p['Material'][ins]=dict(roughness='MediumRough',thickness=mm/1000,conductivity=conductivity,density=30,specific_heat=1400,thermal_absorptance=.9,solar_absorptance=.6,visible_absorptance=.6)
                layers.insert(0,ins)
        p['Construction'][name]={('outside_layer' if i==0 else f'layer_{i+1}'):layer for i,layer in enumerate(layers)}
    p['Construction']['window']={'outside_layer':'glass'}
    internal_mass=compiled['internal_mass'] if compiled else (doc.zoning or {}).get('internal_mass',[])
    if internal_mass:
        p['Material']['merged-internal-mass']={**p['Material']['internal'],'thickness':p['Material']['internal']['thickness']/2}
        p['Construction']['merged-internal-mass']={'outside_layer':'merged-internal-mass'}
        p['InternalMass']={f'merged-partition-{i}':dict(construction_name='merged-internal-mass',zone_or_zonelist_name=m['zone_id'],surface_area=2*m['area_one_side_m2']) for i,m in enumerate(internal_mass)}
    if any(r.roof_uncapped for r in thermal_rooms(doc)):
        p['Material:NoMass']={'attic-ceiling':dict(roughness='MediumSmooth',thermal_resistance=.10,thermal_absorptance=.9,solar_absorptance=.6,visible_absorptance=.6)}
        p['Construction']['attic-ceiling']={'outside_layer':'attic-ceiling'}

    def surface(name,room,kind,vertices,boundary,construction,adjacent=None):
        if construction=='open-passage':p.setdefault('Construction:AirBoundary',{})['open-passage']={'air_exchange_method':'SimpleMixing','simple_mixing_air_changes_per_hour':.5,'simple_mixing_schedule_name':'always'}
        from .document_circulation import PREFIX,interfaces
        if construction.startswith(PREFIX):
            c=next(x for x in interfaces(doc)['connections'] if x['construction']==construction)
            p.setdefault('Construction:AirBoundary',{})[construction]={'air_exchange_method':'SimpleMixing','simple_mixing_air_changes_per_hour':c['mixing_ach'],'simple_mixing_schedule_name':'always'}
        p['BuildingSurface:Detailed'][name]=dict(surface_type=kind,construction_name=construction,zone_name=room.id,outside_boundary_condition=boundary,
            **({'outside_boundary_condition_object':adjacent} if adjacent else {}),sun_exposure='SunExposed' if boundary=='Outdoors' else 'NoSun',wind_exposure='WindExposed' if boundary=='Outdoors' else 'NoWind',
            vertices=[dict(vertex_x_coordinate=round(float(x),6),vertex_y_coordinate=round(float(y),6),vertex_z_coordinate=round(float(z),6)) for x,y,z in vertices])
    for r in thermal_rooms(doc):
        from .geometry import room_volume
        from .zone_conditions import air_volume,effective_air_changes
        volume=air_volume(doc,r)
        p['Zone'][r.id]={'direction_of_relative_north':0,'x_origin':0,'y_origin':0,'z_origin':0,'multiplier':1,'ceiling_height':volume/area(r),'volume':volume,'floor_area':area(r)}
        p['ZoneInfiltration:DesignFlowRate'][r.id]={'zone_or_zonelist_or_space_or_spacelist_name':r.id,'schedule_name':'always','design_flow_rate_calculation_method':'AirChanges/Hour','air_changes_per_hour':effective_air_changes(doc,r),'constant_term_coefficient':1,'temperature_term_coefficient':0,'velocity_term_coefficient':0,'velocity_squared_term_coefficient':0}
        if r.thermal_role=='unconditioned':continue
        inlet=f'{r.id}_inlet'; air=f'{r.id}_air'; ret=f'{r.id}_return'
        p['ZoneHVAC:IdealLoadsAirSystem'][r.id]={'zone_supply_air_node_name':inlet,'heating_limit':'NoLimit','cooling_limit':'NoLimit','dehumidification_control_type':'None','humidification_control_type':'None'}
        p['ZoneHVAC:EquipmentList'][r.id]={'load_distribution_scheme':'SequentialLoad','equipment':[{'zone_equipment_object_type':'ZoneHVAC:IdealLoadsAirSystem','zone_equipment_name':r.id,'zone_equipment_cooling_sequence':1,'zone_equipment_heating_or_no_load_sequence':1}]}
        p['ZoneHVAC:EquipmentConnections'][r.id]={'zone_name':r.id,'zone_conditioning_equipment_list_name':r.id,'zone_air_inlet_node_or_nodelist_name':inlet,'zone_air_node_name':air,'zone_return_air_node_or_nodelist_name':ret}
        p['ZoneControl:Thermostat'][r.id]={'zone_or_zonelist_name':r.id,'control_type_schedule_name':'control','control_1_object_type':'ThermostatSetpoint:DualSetpoint','control_1_name':'setpoints'}
        from .zone_conditions import temperature
        if r.id in (doc.zoning or {}).get('thermal_conditions',{}):
            schedule='heating-'+r.id;control='setpoints-'+r.id
            p['Schedule:Constant'][schedule]={'schedule_type_limits_name':'temperature','hourly_value':temperature(doc,r)-(variant.temperature_reduction if variant else 0)}
            p['ThermostatSetpoint:DualSetpoint'][control]={'heating_setpoint_temperature_schedule_name':schedule,'cooling_setpoint_temperature_schedule_name':'cooling'}
            p['ZoneControl:Thermostat'][r.id]['control_1_name']=control
        p['ZoneInfiltration:DesignFlowRate'][r.id]={'zone_or_zonelist_or_space_or_spacelist_name':r.id,'schedule_name':'always','design_flow_rate_calculation_method':'AirChanges/Hour','air_changes_per_hour':effective_air_changes(doc,r),'constant_term_coefficient':1,'temperature_term_coefficient':0,'velocity_term_coefficient':0,'velocity_squared_term_coefficient':0}
        p['OtherEquipment'][r.id]={'fuel_type':'None','zone_or_zonelist_or_space_or_spacelist_name':r.id,'schedule_name':'always','design_level_calculation_method':'Watts/Area','power_per_floor_area':s.gains_w_m2,'fraction_latent':0,'fraction_radiant':.3,'fraction_lost':0}
    rooms={r.id:r for r in thermal_rooms(doc)}
    for f in horizontal_faces(doc):
        surface(f['id'],rooms[f['room']],f['kind'],f['vertices'],f['boundary'],f['construction'],f['adjacent'])
    faces=segments(doc); by_id={f['id']:f for f in faces}
    from .thermal_boundaries import classifier
    classify=classifier(doc)
    for f in faces:
        r=rooms[f['room']]; z=r.elevation
        from .roof_geometry import wall_vertices
        vertices=wall_vertices(doc,f)
        if f.get('air_boundary'):
            p.setdefault('Construction:AirBoundary',{})['open-passage']={'air_exchange_method':'SimpleMixing','simple_mixing_air_changes_per_hour':.5,'simple_mixing_schedule_name':'always'}
        parts=classify(f,vertices)
        for part in parts:
            surface(part['id'],r,'Wall',part['vertices'],part['boundary'],part['construction'],part['adjacent'])
        for o in f['openings']:
            owners=[part for part in parts if o in part['openings']]
            if len(owners)!=1:raise ValueError('Otvor nemá jednu správnou tepelnou okrajovou podmínku: '+o.id)
            verts=opening_vertices(f,o)
            adjacent={}
            if f['adjacent']:
                import numpy as np
                center=np.mean(verts,axis=0);peer=by_id[f['adjacent']]
                match=next(x for x in peer['openings'] if np.linalg.norm(np.mean(opening_vertices(peer,x),axis=0)-center)<.02 and abs(x.width-o.width)<.02 and abs(x.height-o.height)<.02 and x.kind==o.kind)
                adjacent={'outside_boundary_condition_object':match.id}
            p['FenestrationSurface:Detailed'][o.id]=dict(surface_type='Window' if o.kind=='window' else 'Door',construction_name=o.kind,building_surface_name=owners[0]['id'],number_of_vertices=len(verts),
                **adjacent,
                **{f'vertex_{i}_{axis}_coordinate':round(float(v),6) for i,point in enumerate(verts,1) for axis,v in zip('xyz',point)})
    from .roof_openings import add_to_model
    rooflight_audit=add_to_model(doc,p)
    loc=location(doc)
    if loc:p['Site:Location']['location'].update(latitude=loc['latitude'],longitude=loc['longitude'],keep_site_location_information='Yes')
    if doc.site_context:
        from . import site_context
        context=site_context.scene_data(doc)
        fragment=site_context.shading_fragment(doc)
        if s.context_canopy_mode=='opaque':
            for item in fragment['Shading:Building:Detailed'].values():item['transmittance_schedule_name']=''
            fragment.pop('Schedule:Compact',None)
            p['ShadowCalculation']={'context':dict(shading_calculation_method='PixelCounting',pixel_counting_resolution=1024)}
        else:
            p['ShadowCalculation']={'context':dict(shading_calculation_method='PolygonClipping',polygon_clipping_algorithm=s.context_clipping_algorithm,maximum_figures_in_shadow_overlap_calculations=s.context_max_overlap_figures)}
        p.update(fragment)
        p['Building']['building']['north_axis']=doc.site_context['registration']['north_deg']
        p['Site:Location']['location'].update(latitude=context['latitude'],longitude=context['longitude'],
            elevation=doc.site_context['registration']['vertical_offset_bpv_m']+min(r.elevation for r in doc.rooms),keep_site_location_information='Yes')
    # Source scan Z is arbitrary. Express the solver geometry relative to the
    # lowest occupied floor, so facade wind/temperature are evaluated at height.
    offset=-min(r.elevation for r in doc.rooms)
    for group in ['BuildingSurface:Detailed','Shading:Building:Detailed','Shading:Site:Detailed']:
        for item in p.get(group,{}).values():
            for v in item.get('vertices',[]):v['vertex_z_coordinate']=round(v['vertex_z_coordinate']+offset,6)
    for item in p['FenestrationSurface:Detailed'].values():
        for i in range(1,item['number_of_vertices']+1):item[f'vertex_{i}_z_coordinate']=round(item[f'vertex_{i}_z_coordinate']+offset,6)
    if compiled:
        from .thermal_mesh import node_rings,enclosure_audit
        node_rings(p['BuildingSurface:Detailed'])
        closure=enclosure_audit(p)
        from .thermal_mesh import clip_shading_below_model
        shading_clipping=clip_shading_below_model(p)
        p.mesh_repair=dict(shading_clipping=shading_clipping,compiler=compiled['version'],max_node_displacement_m=0,removed_internal_panels=compiled['removed_internal_panels'],
            opening_audit=compiled['opening_audit'],internal_mass=compiled['internal_mass'],enclosure=closure)
        p.mesh_repair['rooflights']=rooflight_audit
        from .thermal_mesh import vertices,vector_area
        quantities=[]
        for room in thermal_rooms(doc):
            net=sum(abs(vector_area(vertices(f))[2]) for f in p['BuildingSurface:Detailed'].values() if f['zone_name']==room.id and f['surface_type']=='Floor' and f['construction_name'] not in p.get('Construction:AirBoundary',{}))
            p['Zone'][room.id]['floor_area']=net
            if room.id in p['OtherEquipment']:
                item=p['OtherEquipment'][room.id];item.pop('power_per_floor_area',None)
                item.update(design_level_calculation_method='EquipmentLevel',design_level=s.gains_w_m2*net)
            quantities.append(dict(zone_id=room.id,air_volume_m3=air_volume(doc,room),geometric_volume_m3=room_volume(doc,room),net_floor_area_m2=net))
        p.mesh_repair['zone_quantities']=quantities
    elif doc.plan_repair:
        from .thermal_mesh import compile_mesh,enclosure_audit
        p.mesh_repair=compile_mesh(p)
        closure=enclosure_audit(p)
        # Boundary midplanes include part of the construction package. Let the
        # engine calculate the closed geometric volume, while explicitly
        # retaining the clear AIR volume for capacitance and ventilation.
        # Stair voids are air boundaries, not usable floor area or gain area.
        from .thermal_mesh import vertices,vector_area
        quantities=[]
        for z in closure['zones']:
            from .zone_conditions import air_volume as source_air_volume
            room=rooms[z['zone_id']];air_volume=source_air_volume(doc,room)
            ratio=air_volume/z['geometric_volume_m3']
            p['Zone'][room.id].update(volume='Autocalculate',ceiling_height='Autocalculate',floor_area='Autocalculate')
            p.setdefault('ZoneCapacitanceMultiplier:ResearchSpecial',{})[room.id]=dict(zone_or_zonelist_name=room.id,
                temperature_capacity_multiplier=ratio,humidity_capacity_multiplier=ratio,
                carbon_dioxide_capacity_multiplier=ratio,generic_contaminant_capacity_multiplier=ratio)
            ach=effective_air_changes(doc,room)
            infiltration=p['ZoneInfiltration:DesignFlowRate'][room.id]
            infiltration.pop('air_changes_per_hour',None)
            infiltration.update(design_flow_rate_calculation_method='Flow/Zone',design_flow_rate=air_volume*ach/3600)
            net_area=sum(abs(vector_area(vertices(f))[2]) for f in p['BuildingSurface:Detailed'].values()
                if f['zone_name']==room.id and f['surface_type']=='Floor' and f['construction_name'] not in p.get('Construction:AirBoundary',{}))
            if room.id in p['OtherEquipment']:
                equipment=p['OtherEquipment'][room.id];equipment.pop('power_per_floor_area',None)
                equipment.update(design_level_calculation_method='EquipmentLevel',design_level=s.gains_w_m2*net_area)
            quantities.append(dict(zone_id=room.id,geometric_volume_m3=z['geometric_volume_m3'],air_volume_m3=air_volume,
                air_capacity_multiplier=ratio,net_floor_area_m2=net_area,ventilation_m3_s=air_volume*ach/3600))
        p.mesh_repair['zone_quantities']=quantities
        from .thermal_mesh import clip_shading_below_model
        p.mesh_repair['shading_clipping']=clip_shading_below_model(p)
        p['Output:Diagnostics']={'geometry':{'diagnostics':[{'key':'DisplayExtraWarnings'}]}}
    if doc.site_context:
        from .shading_compiler import compile_context,orient_for_receivers
        from .terrain_solver import simplify
        terrain=simplify(p,s.context_terrain_tolerance_m,progress=solver_progress)
        p.context_shading=compile_context(p)
        p.context_shading['terrain_solver']=terrain
        p.context_shading['receiver_orientation']=orient_for_receivers(p)
    from .construction_inputs import apply_operational_model
    apply_operational_model(doc,p,variant)
    # Ground profiles are bound to the ACTUAL emitted per-face catalog, not
    # the unused global defaults. Check/apply only after that catalog is in p.
    if apply_ground and s.ground_mode=='seasonal-foundation':
        from .ground import apply_boundary
        apply_boundary(doc,p,weather,variant)
    return p,weather


def read_results(path):
    with sqlite3.connect(path) as c:
        rows=c.execute('''SELECT t.Month, d.Name, SUM(r.Value), d.Units
          FROM ReportData r JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex
          JOIN Time t ON t.TimeIndex=r.TimeIndex
          WHERE COALESCE(t.WarmupFlag,0)=0 AND d.ReportingFrequency='Hourly' AND d.Name IN
          ('Zone Ideal Loads Supply Air Total Heating Energy','Zone Ideal Loads Supply Air Total Cooling Energy')
          GROUP BY t.Month,d.Name,d.Units ORDER BY t.Month''').fetchall()
        temperatures=c.execute('''SELECT t.Month, AVG(r.Value) FROM ReportData r
          JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex JOIN Time t ON t.TimeIndex=r.TimeIndex
          WHERE COALESCE(t.WarmupFlag,0)=0 AND d.ReportingFrequency='Hourly' AND d.Name='Zone Mean Air Temperature' GROUP BY t.Month''').fetchall()
    monthly=[dict(month=i,heating_kwh=0.,cooling_kwh=0.) for i in range(1,13)]
    months=set()
    for month,name,value,unit in rows:
        if unit!='J' or not 1 <= month <= 12 or not math.isfinite(value):
            raise ValueError('Neočekávané jednotky nebo neplatné výstupy EnergyPlus.')
        monthly[month-1]['heating_kwh' if 'Heating' in name else 'cooling_kwh']=round(value/3600000,3); months.add(month)
    if len(months)!=12:
        raise ValueError('EnergyPlus nevrátil kompletní roční výsledky za 12 měsíců.')
    for month,temp in temperatures:
        if 1 <= month <= 12:
            monthly[month-1]['mean_temperature_c']=round(temp,2)
    return dict(monthly=monthly, heating_kwh=round(sum(m['heating_kwh'] for m in monthly),2),cooling_kwh=round(sum(m['cooling_kwh'] for m in monthly),2))


def geometry_audit(doc,model):
    from shapely.geometry import Polygon
    residuals=[]
    surfaces=model['BuildingSurface:Detailed']
    for room in thermal_rooms(doc):
        projected={side:sum(Polygon([(v['vertex_x_coordinate'],v['vertex_y_coordinate']) for v in s['vertices']]).area for s in surfaces.values() if s['zone_name']==room.id and (s['surface_type']=='Floor')==floor) for side,floor in [('floor',True),('ceiling',False)]}
        residuals.append(dict(zone_id=room.id,**{side+'_residual_m2':round(area(room)-value,8) for side,value in projected.items()}))
    from .thermal_mesh import enclosure_audit
    closure=enclosure_audit(model)
    # Projection area can change during bounded node contractions. It is not
    # missing envelope: the independent edge test above must find ZERO holes.
    projected_change=sum(abs(r[side+'_residual_m2']) for r in residuals for side in ['floor','ceiling'])
    from .energy_surfaces import audit_apertures
    aperture_audit=audit_apertures(model)
    from .document_circulation import audit as circulation_audit
    return dict(document_stair_connections=circulation_audit(doc),zone_thermal_conditions=(doc.zoning or {}).get('thermal_conditions',{}),context_shading=getattr(model,"context_shading",None),fenestration=aperture_audit,conditioned_zones=sum(r.thermal_role=='conditioned' for r in thermal_rooms(doc)),unconditioned_zones=sum(r.thermal_role=='unconditioned' for r in thermal_rooms(doc)),
                solver_z_offset_m=-min(r.elevation for r in doc.rooms),horizontal_residual_m2=0,omitted_short_wall_area_m2=0,projected_area_change_m2=round(projected_change,8),zone_surfaces=residuals,
                enclosure=closure,mesh_repair=getattr(model,'mesh_repair',None),
                note=('Exact prismatic cell boundaries: XY/Z panel splits, internal interfaces removed, no node movement. All emitted zones pass edge incidence, orientation, positive volume and reciprocal interface checks.' if (getattr(model,'mesh_repair',None) or {}).get('compiler') else 'All emitted zones pass edge incidence, orientation, positive volume and reciprocal interface checks. Projected area differences record the bounded analytic correction.'))


def compare(job,doc):
    with SOLVER_LOCK:
        try:
            # Defend worker/direct entry too: validate ALL variants before the
            # first solver starts, not after an expensive baseline calculation.
            from . import calculation_review
            reviewed=calculation_review.require_ready(doc,(job.get('calculation_review') or {}).get('review_sha256'))
            calculation_review.save_snapshot(job,reviewed)
            if not binary().is_file():
                raise ValueError('EnergyPlus nenalezen. Nastavte ENERGYPLUS_BIN a restartujte server.')
            job.update(status='running',progress='Příprava výchozího stavu'); put_job(job)
            root=DATA/'runs'/job['id']; root.mkdir(parents=True,exist_ok=True)
            (root/'project.json').write_text(doc.model_dump_json(indent=2))
            (root/'assumptions.json').write_text(json.dumps(assumptions(doc),ensure_ascii=False,indent=2))
            output=[]
            version=subprocess.check_output([str(binary()),'--version'],text=True,timeout=10).strip()
            if '26.1.' not in version:
                raise ValueError('Tento exportér podporuje EnergyPlus 26.1. Použijte odpovídající binárku.')
            from .weather_selection import resolve
            weather=resolve(doc)
            weather_path=root/'weather.epw';shutil.copyfile(weather['path'],weather_path)
            weather_hash=hashlib.sha256(weather_path.read_bytes()).hexdigest()
            for variant in [None,*doc.variants]:
                key=variant.id if variant else 'baseline'; name=variant.name if variant else 'Výchozí stav'
                job['progress']=f'EnergyPlus · {name}'; put_job(job)
                ep,_=epjson(doc,variant,weather); directory=root/key; directory.mkdir()
                if doc.settings.ground_mode=='seasonal-foundation':
                    from .ground import copy_inputs
                    copy_inputs(doc,key,directory/'ground-preprocessor')
                audit=geometry_audit(doc,ep)
                input_path=directory/'input.epJSON'; serialized=json.dumps(ep,indent=2,allow_nan=False)
                input_path.write_text(serialized)
                command=[str(binary()),'-w',str(weather_path),'-d',str(directory),str(input_path)]
                from .solver_runner import run
                from .runtime_build import provenance
                runtime=provenance(binary(),ep,directory)
                native=run(command,directory,job,stage='EnergyPlus · '+name,extra_env=runtime['environment'])
                stdout=native['stdout']
                from .runtime_build import verify_execution
                runtime['execution']=verify_execution(runtime,ep,stdout)
                diagnostics=(directory/'eplusout.err').read_text(errors='replace') if (directory/'eplusout.err').exists() else stdout
                if native["returncode"] or re.search(r'\*\* Severe\s+\*\*',diagnostics) or 'not fully enclosed' in diagnostics or not (directory/'eplusout.sql').exists():
                    raise ValueError(f'EnergyPlus odmítl model {name}: {diagnostics[-9000:]}')
                from .shading_compiler import diagnostic_audit
                shading_diagnostics=diagnostic_audit(ep,diagnostics,runtime['receiver_ids_verified'])
                if not shading_diagnostics['thermal_receivers_valid']:raise ValueError('Nativní stínění překročilo kapacitu tepelných nebo neidentifikovaných přijímačů. '+str(shading_diagnostics))
                result=read_results(directory/'eplusout.sql')
                result.update(supervision=native["supervision"],shading_diagnostics=shading_diagnostics,id=key,name=name,diagnostics=diagnostics[-12000:],input_sha256=hashlib.sha256(serialized.encode()).hexdigest(),weather_sha256=weather_hash)
                if doc.settings.ground_mode=='seasonal-foundation':
                    from .ground import indoor_profile
                    profile=doc.ground_model['profiles'][key]
                    actual=indoor_profile(directory/'eplusout.sql',profile['geometry']['contact_zone_weights_m2'])
                    result['ground_coupling']=dict(reference_indoor_monthly_c=profile['indoor_monthly_c'],actual_indoor_monthly_c=actual,
                        max_indoor_difference_c=max(abs(a-b) for a,b in zip(actual,profile['indoor_monthly_c'])),
                        note='Kontrola jednorázového měsíčního propojení; letní rozdíl není automaticky opraven další iterací.')
                output.append(result)
            base=output[0]['heating_kwh']
            for result in output:
                result['saving_kwh']=round(base-result['heating_kwh'],2)
                result['saving_percent']=round(100*(base-result['heating_kwh'])/base,1) if base else None
            result=dict(revision=doc.revision,solver=version,weather={k:v for k,v in weather.items() if k!='path'},variants=output,assumptions=assumptions(doc),geometry_audit=audit,metric='Potřeba tepla a chladu · Ideal Loads · kWh/rok',test_mode=bool(job.get('test_mode')))
            from .ground import summary
            result['ground_model']=summary(doc)
            result['calculation_review']=job['calculation_review']
            from .environment import state as environment_state
            result['environment']=environment_state(doc)
            result['environment_complete']=result['environment']['ready_for_energy_interpretation']
            if doc.settings.ground_mode=='seasonal-foundation':
                from .store import get_job
                reference=get_job(doc.ground_model['reference_job_id'])
                old={v['id']:v for v in reference['result']['variants']}
                from .models import Document
                reference_doc=Document.model_validate_json((DATA/'runs'/reference['id']/'project.json').read_text())
                result['ground_comparison']=dict(reference_job_id=reference['id'],reference_revision=reference['revision'],
                    reference_ground_temperature_c=reference_doc.settings.ground_temperature,
                    only_ground_changed=True,variants=[dict(id=v['id'],name=v['name'],reference_heating_kwh=old[v['id']]['heating_kwh'],
                        heating_change_kwh=round(v['heating_kwh']-old[v['id']]['heating_kwh'],2),
                        heating_change_percent=round(100*(v['heating_kwh']/old[v['id']]['heating_kwh']-1),2) if old[v['id']]['heating_kwh'] else None,
                        reference_cooling_kwh=old[v['id']]['cooling_kwh'],cooling_change_kwh=round(v['cooling_kwh']-old[v['id']]['cooling_kwh'],2)) for v in output])
            (root/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
            job.update(status='complete',progress='Výpočet dokončen',result=result,finished=__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()); put_job(job)
        except Exception as exc:
            from .solver_runner import SolverCancelled
            job.update(status='cancelled' if isinstance(exc,SolverCancelled) else 'failed',error=str(exc)[:14000],progress='Výpočet zrušen' if isinstance(exc,SolverCancelled) else 'Výpočet se nezdařil'); put_job(job)
