"""Native Slab auxiliary equivalent, not a measured or layer-resolved soil model.

Input/output conventions follow the pinned EnergyPlus26.1 SlabGHT.idd and
src/Slab/3DSlabHT.f90. Main building constructions are never replaced.
"""
import math,re
from .thermal_mesh import vertices,vector_area

DOC_URL='https://bigladdersoftware.com/epx/docs/26-1/auxiliary-programs/auxiliary-programs.html#use-of-the-ground-temperatures-with-slabs'

def material(model,thickness=.2):
    from .ground import equivalent_material
    areas={}
    for s in model['BuildingSurface:Detailed'].values():
        if s['surface_type']=='Floor' and s['outside_boundary_condition']=='Ground':
            name=s['construction_name'];areas[name]=areas.get(name,0)+float(math.dist((0,0,0),vector_area(vertices(s))))
    if not areas or any(a<=0 for a in areas.values()):raise ValueError('Chybí kladné kontaktní plochy desky.')
    items={k:equivalent_material(model,k,thickness) for k in areas};total=sum(areas.values())
    # Parallel paths preserve area-weighted layer conductance; mass/capacity
    # are separately area weighted. No arbitrary choice of a dominant type.
    resistance=total/sum(areas[k]/v['resistance_m2k_w'] for k,v in items.items())
    mass=sum(areas[k]*v['density']*thickness for k,v in items.items())/total
    capacity=sum(areas[k]*v['areal_heat_capacity_j_m2k'] for k,v in items.items())/total
    return dict(thickness=thickness,conductivity=thickness/resistance,density=mass/thickness,specific_heat=capacity/mass,
                resistance_m2k_w=resistance,areal_heat_capacity_j_m2k=capacity,source_areas_m2=areas,
                approximation='Auxiliary common slab: area-weighted parallel conductance and mass/capacity. Actual per-face constructions remain in the main model; a common monthly soil profile is an approximation.')

def make_input(doc,model,geometry,indoor):
    from .ground import soil
    if geometry['ground_wall_area_m2']>1e-7:raise ValueError('Slab nesmí nahradit doložené zapuštěné stěny.')
    ap=geometry['area_perimeter_ratio_m']
    if not 1.5<=ap<=22:raise ValueError('A/Pdesky je mimo podporovaný interval nativního Slab1,5–22m.')
    if len(indoor)!=12 or not all(math.isfinite(t) for t in indoor):raise ValueError('Chybí12vnitřních měsíčních teplot reference.')
    floor=material(model);p=soil(doc)
    vv=[v for s in model['BuildingSurface:Detailed'].values() for v in vertices(s)]
    height=max(v[2] for v in vv)-min(v[2] for v in vv)
    # Complete assembly R is already in MatlProps. Insulation=0 avoids
    # adding the same insulation again. Lower boundary has zero heat flux.
    text=f'''! RE:BUILD Slab26.1, equivalent A/P and heterogeneous slab paths.
Materials,2,.16,.40,.94,.86,.75,.25,6.13,9.26;
MatlProps,{floor['density']},{p['soil_density']},{floor['specific_heat']},{p['soil_specific_heat']},{floor['conductivity']},{p['soil_conductivity']};
BoundConds,TRUE,FALSE,,FALSE,;
BldgProps,30,0,{height},{','.join(str(t) for t in indoor)},0,.1;
Insulation,0,0,0,0,0;
EquivalentSlab,{ap},{floor['thickness']},15,15;
'''
    return text,dict(floor=floor,surface_assumptions=dict(albedo_no_snow=.16,albedo_snow=.40,emissivity_no_snow=.94,emissivity_snow=.86,building_height_m=height,lower_boundary='zero_flux',evapotranspiration=True),documentation_url=DOC_URL)

def read_profile(directory,stdout):
    path=directory/'SLABSurfaceTemps.TXT'
    if not path.is_file():raise ValueError('Slab nevrátil soubor vnějších povrchových teplot.')
    text=path.read_text(errors='replace');err=(directory/'eplusout.err').read_text(errors='replace') if (directory/'eplusout.err').exists() else ''
    if re.search(r'\*\*\s*(Severe|Fatal)',err,re.I) or '! Convergence has been gained.' not in text or 'Convergence has NOT' in text:
        raise ValueError('Slab nedosáhl konvergence nebo odmítl vstup: '+(err+'\n'+stdout)[-3000:])
    code='\n'.join(line.split('!',1)[0] for line in text.splitlines())
    def temperatures(name):
        match=re.search(r'Schedule:Compact,\s*'+re.escape(name)+r',\s*(.*?);',code,re.S|re.I)
        if not match:raise ValueError('Chybí nativní měsíční rozvrh Slab: '+name)
        values=[float(x) for x in re.findall(r'Until:\s*24:00,\s*([-+\d.]+)',match[1],re.I)]
        if len(values)!=12 or not all(math.isfinite(t) and -30<t<50 for t in values):raise ValueError('Slab nemá12platných vnějších teplot.')
        return values
    debug=(directory/'SLABDBOUT.TXT').read_text(errors='replace') if (directory/'SLABDBOUT.TXT').exists() else ''
    years=[int(x) for x in re.findall(r'YEAR\s*=\s*(\d+)',debug,re.I)]
    return dict(floor_monthly_c=temperatures('scheduleOSCSlabAverageSurfaceTemp'),floor_perimeter_monthly_c=temperatures('scheduleOSCSlabPerimeterTemp'),floor_core_monthly_c=temperatures('scheduleOSCSlabCoreTemp'),converged=True,iterations=max(years,default=None),diagnostics=err,method='native-Slab26.1-area-perimeter-monthly',documentation_url=DOC_URL)
