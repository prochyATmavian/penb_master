import math
import numpy as np
from shapely.geometry import Polygon, Point, LineString
from .models import Document, Room, Opening


def area(room):
    return abs(room_polygon(room).area)


def thermal_rooms(doc):return doc.thermal_zones if doc.thermal_zones is not None else doc.rooms


def room_polygon(room):return Polygon(room.polygon,room.holes)


def room_volume(doc,room):
    from .roof_geometry import volume
    return volume(room,doc.thermal_roof)


def wall_edges(room):
    return [(a,ring[(i+1)%len(ring)]) for ring in [room.polygon,*room.holes] for i,a in enumerate(ring)]


def facing_wall_gaps(a,b,maximum=.35):
    """Nearby opposing faces with positive span, not just nearby corners.

    This describes a possible gap; it never snaps faces or proves adjacency,
    partition thickness, source correspondence or thermal boundary conditions.
    """
    pa,pb=room_polygon(a),room_polygon(b);result=[]
    for ai,(p,q) in enumerate(wall_edges(a)):
        p,q=np.array(p),np.array(q);axis=q-p;length=np.linalg.norm(axis)
        if length<.005:continue
        axis/=length;normal=np.array([axis[1],-axis[0]])
        for bi,(s,t) in enumerate(wall_edges(b)):
            s,t=np.array(s),np.array(t);other=t-s;other_length=np.linalg.norm(other)
            if other_length<.005 or np.dot(axis,other/other_length)>-.995:continue
            ds,dt=float((s-p)@normal),float((t-p)@normal)
            if not(.001<min(ds,dt) and max(ds,dt)<maximum):continue
            lo=max(0.,min(float((s-p)@axis),float((t-p)@axis)))
            hi=min(length,max(float((s-p)@axis),float((t-p)@axis)))
            if hi-lo<=.001:continue
            midpoint=p+axis*(lo+hi)/2+normal*(ds+dt)/4
            if pa.contains(Point(midpoint)) or pb.contains(Point(midpoint)):continue
            result.append(dict(wall_a=ai,wall_b=bi,span_m=float(hi-lo),gap_min_m=min(ds,dt),gap_max_m=max(ds,dt),
                               vertical_overlap_m=float(min(a.elevation+a.height,b.elevation+b.height)-max(a.elevation,b.elevation))))
    return result


def canonical_virtual_boundaries(boundaries):
    """A contained duplicate is one unresolved boundary, never two obstacles."""
    result=[]
    for item in sorted(boundaries,key=lambda i:(-i['length_m'],i['id'])):
        line=LineString(item['points']);parent=next((p for p in result if set(p['zone_ids'])==set(item['zone_ids'])
            and p['status']==item['status'] and line.difference(LineString(p['points']).buffer(.001,cap_style=2)).length<.001),None)
        if parent is not None:parent['contained_source_ids'].append(item['id'])
        else:result.append({**item,'contained_source_ids':[]})
    return result


def assumptions(doc):
    return [
        ('Výpočetní profil: svislé stěny, vodorovné podlahy; horní zóny mají šikminy a rovný strop podle scanu. ' if doc.thermal_roof else 'Výpočetní profil: svislé stěny, vodorovné podlahy/stropy a plochá střecha; ')+ (f'{sum(r.thermal_role=="conditioned" for r in thermal_rooms(doc))} vytápěných a {sum(r.thermal_role=="unconditioned" for r in thermal_rooms(doc))} nevytápěných zón. ')+('Vodorovné návaznosti se dělí průnikem půdorysů zón; protější líce musí výškově navazovat.' if doc.thermal_zones is not None else 'Skládaná podlaží vyžadují přesně shodné půdorysy protějších zón.'),
        'Ideal Loads: výstup vyjadřuje potřebu tepla a chladu, nikoli odběr elektřiny, paliva nebo cenu.',
        ('Výslovný teplotní scénář podle zón: '+', '.join(str(v) for v in sorted({c['heating_setpoint_c'] for c in (doc.zoning or {}).get('thermal_conditions',{}).values()}))+' °C; zdroje a pracovní volby jsou u jednotlivých zón. Reálné hodinové nastavení není tímto doloženo.' if (doc.zoning or {}).get('thermal_conditions') else f'Společná stálá teplota vytápění {doc.settings.setpoint:g} °C je výpočetní nastavení, nikoli měření.'),
        'Schodišťové AirBoundary je otevřené analytické rozhraní, nikoli pevná deska. Výslovně zadané ACH promísení jsou pracovní předpoklady, nikoli změřený komínový efekt. Neokótované stupně a tloušťka ramen zůstávají odhady.',
        ('Větrání: výslovný roční průměr citelného toku podle systémových průtoků, provozních podílů a rekuperace plus samostatný odhad infiltrace. Nativní ekvivalent ACH není hodinový model VZT, latentních toků, ventilátorů ani spotřeby zdrojů. ' if any(c.get('annual_ventilation') for c in (doc.zoning or {}).get('thermal_conditions',{}).values()) else f'Záložní konstantní větrání {doc.settings.air_changes:g} h⁻¹ bez rekuperace. ')+f'Vnitřní zisky {doc.settings.gains_w_m2:g} W/m² jsou výpočetní předpoklad.',
        ('Vzduchový objem zdrojových místností se počítá z přiřazených čistých ploch a světlých výšek, odděleně od hrubých analytických povrchů. Přiřazení a nezadané místnosti zůstávají odhady; rozdílný objem neopravuje přesný šikmý podhled.' if any(c.get('air_volume_components') for c in (doc.zoning or {}).get('thermal_conditions',{}).values()) else 'Vzduchový objem vychází z analytické geometrie; není nezávisle změřený.'),
        (f'Stálá teplota zeminy {doc.settings.ground_temperature:g} °C je pracovní předpoklad, nikoli měření.' if doc.settings.ground_mode=='constant' else 'Sezónní zemina: měsíční teploty vnějšího líce desky a případných zapuštěných stěn počítá nativní EnergyPlus Slab/Basement podle uloženého typu kontaktu, místního EPW, ekvivalentních základů a vnitřních teplot reference. Půdní vlastnosti jsou odhady; nejde o měření pod domem ani plně spřažený hodinový výpočet.'),
        ('Jednotlivě přiřazené zdrojové typy mají přednost před společnými parametry. Doložené vrstvy jsou uchované od interiéru; operativní ekvivalent zachovává U a celkovou plošnou kapacitu, nikoli normově účinnou kapacitu nebo odezvu jednotlivých vrstev. Záložní hodnoty následují pro nepřiřazené části. ' if doc.construction_inputs else '')+f'Ekvivalentní konstrukce ze vstupního U: stěna {doc.settings.wall_thickness_m:g} m, střecha {doc.settings.roof_thickness_m:g} m, podlaha {doc.settings.floor_thickness_m:g} m. Hustota {doc.settings.wall_density:g} kg/m³ a měrná tepelná kapacita {doc.settings.wall_specific_heat:g} J/kgK jsou společné záložní hodnoty; nejde o rozpoznanou skladbu.',
        f'Izolace výchozího stavu: stěny {doc.settings.wall_insulation_mm:g} mm, střecha {doc.settings.roof_insulation_mm:g} mm, podlaha {doc.settings.floor_insulation_mm:g} mm; λ {doc.settings.insulation_lambda:g} W/mK. Přidává se k zadanému U základní konstrukce; při U celé skladby musí být tato izolace nulová. Varianty přidávají další vrstvu. Izolace má pracovní hustotu 30 kg/m³ a kapacitu 1400 J/kgK.',
        'Původ tepelných parametrů: '+{'assumed':'pracovní odhad','user':'zadání uživatele','document':'uživatelem označená dokumentace','mixed':'kombinace doložených nebo zadaných hodnot a pracovních odhadů; přesný původ viz evidence jednotlivých údajů'}[doc.settings.parameter_basis]+('. '+doc.settings.parameter_note if doc.settings.parameter_note else '. Dodané řezy a skladby musí být zpracované; pokud chybí, pracovní náhrada zůstává označeným odhadem. Fotografie tepelné vlastnosti neurčují.'),
        'Počasí TMYx 2011–2025 představuje typický rok, nikoli rok vyúčtování. '+('Okolí ČÚZK je ve výpočtu jako zjednodušené stínicí plochy. Výřez a zarovnání vyžadují ověření.' if doc.site_context else 'Venkovní stínicí objekty zatím nejsou ve výpočtu.'),
        ('Vegetace je pro tento rychlý test neprůhledná celoročně, GPU PixelCounting 1024; nejde o sezónní model listnatých stromů.' if doc.site_context and doc.settings.context_canopy_mode=='opaque' else 'Vegetační propustnost 0,15 v květnu–říjnu a 0,7 v zimě je pracovní předpoklad polygonového stínění.'),
        'Stropy a stěny odvozené z půdorysu nejsou nezávislé měření; tloušťky pro IFC jsou předpoklady.'
    ] + ([
        'Rozdělení místností je analytická kopie naměřených stěn a dveří. Konce příček se spojují v zadané toleranci a síť má přesnost 1 mm; původní scan zůstává zachovaný. Výšky se přebírají z patra, tloušťky příček se nerozlišují.',
        'Samostatná zóna vyžaduje uzavřený obrys, ne čtyři libovolné stěny. Neověřené doplněné hranice blokují výpočet; otevřený průchod používá AirBoundary s předpokládaným promícháním 0,5 h⁻¹.'
    ] if doc.thermal_zones is not None else []) + (['Symetrický hřeben je extrapolovaný ze šikmých horních hran, nikoli zaměřený. Rovná část stropu zůstává zachovaná. '+('Prostor pod hřebenem je samostatná nevytápěná zóna; izolace je ve šikminách. Odpor SDK stropu 0,10 m²K/W a větrání této zóny jsou pracovní předpoklady.' if doc.thermal_roof.get('attic_boundary')=='explicit-unconditioned' else 'Ekvivalentní střecha nad rovným stropem je zjednodušení se zadaným U střechy; při neověřené tepelné hranici je výpočet blokovaný.')] if doc.thermal_roof else []) + [a for a in (doc.plan_repair or {}).get('assumptions',[]) if doc.settings.ground_mode=='constant' or not a.startswith('Zemina používá konstantní')] + ((doc.ground_model or {}).get('notes',[]) if doc.settings.ground_mode!='constant' else []) + [w for w in (doc.reconstruction or {}).get('warnings',[]) if not (doc.thermal_zones is not None and 'neobsahuje automatické rozdělení' in w)]


def segments(doc):
    """Split a long wall at neighboring room vertices, then pair identical faces."""
    from .energy_surfaces import enabled,compile_surfaces
    if enabled(doc):return compile_surfaces(doc)["walls"]
    faces = []
    for room in thermal_rooms(doc):
        for i,(a,b) in enumerate(wall_edges(room)):
            line = LineString([a, b]); length = line.length
            if length < .001:
                continue
            cuts = [0., length]
            for gap in (doc.zoning or {}).get('virtual_boundaries',[]):
                if room.id not in gap['zone_ids']:continue
                for q in gap['points']:
                    if line.distance(Point(q))<.002:
                        t=line.project(Point(q))
                        if .001<t<length-.001:cuts.append(t)
            for other in thermal_rooms(doc):
                if other.id == room.id:
                    continue
                if abs(other.elevation-room.elevation)>.001 or abs(other.height-room.height)>.001:continue
                for q in [p for ring in [other.polygon,*other.holes] for p in ring]:
                    if line.distance(Point(q)) < .001:
                        t = line.project(Point(q))
                        if .001 < t < length - .001:
                            cuts.append(t)
            cuts = sorted({round(t, 5) for t in cuts})
            # Quantize only interior cut deduplication. Rounding a wall's full
            # length moves its endpoint off the exact floor/ceiling vertex.
            cuts[0]=0.;cuts[-1]=length
            for j, (start, end) in enumerate(zip(cuts, cuts[1:])):
                if end - start < .001:
                    continue
                aa = tuple(a) if start==0 else list(line.interpolate(start).coords)[0]
                bb = tuple(b) if end==length else list(line.interpolate(end).coords)[0]
                key = tuple(sorted((tuple(round(v, 3) for v in aa), tuple(round(v, 3) for v in bb))))
                faces.append(dict(id=f'{room.id}_wall_{i}_{j}', room=room.id, wall=i, a=aa, b=bb, start=start, end=end,
                                  key=(key,round(room.elevation,5),round(room.height,5)), elevation=room.elevation, height=room.height, adjacent=None, openings=[]))
    groups = {}
    for face in faces:
        face['air_boundary']=False
        for gap in (doc.zoning or {}).get('virtual_boundaries',[]):
            if gap['status']!='air' or face['room'] not in gap['zone_ids']:continue
            if LineString(gap['points']).buffer(.003).covers(LineString([face['a'],face['b']])):face['air_boundary']=True
        groups.setdefault(face['key'], []).append(face)
    for group in groups.values():
        if len(group) == 2:
            a, b = group
            a['adjacent'] = b['id']; b['adjacent'] = a['id']
    for room in thermal_rooms(doc):
        for opening in room.openings:
            candidates = [f for f in faces if f['room'] == room.id and f['wall'] == opening.wall
                          and opening.offset >= f['start'] - .001 and opening.offset + opening.width <= f['end'] + .001]
            if len(candidates) != 1:
                raise ValueError(f'{room.name}: otvor {opening.id} protíná roh nebo hranici sousední místnosti.')
            candidates[0]['openings'].append(opening)
    # One measured aperture needs an analytical face on both sides of a shared
    # wall. Mirror its geometry, not an invented second physical opening.
    by_id={f['id']:f for f in faces}
    for face in faces:
        if not face['adjacent']:
            continue
        peer=by_id[face['adjacent']]
        for opening in list(face['openings']):
            center=np.mean(opening_vertices(face,opening),axis=0)
            matches=[o for o in peer['openings'] if np.linalg.norm(np.mean(opening_vertices(peer,o),axis=0)-center)<.02
                     and abs(o.width-opening.width)<.02 and abs(o.height-opening.height)<.02 and o.kind==opening.kind]
            if not matches:
                length=math.dist(peer['a'],peer['b']);direction=(np.array(peer['b'])-peer['a'])/length
                offset=peer['start']+float(np.dot(center[:2]-peer['a'],direction))-opening.width/2
                import hashlib
                mirror=Opening(id='paired_'+hashlib.sha256(opening.id.encode()).hexdigest()[:16],kind=opening.kind,wall=peer['wall'],offset=max(0,offset),width=opening.width,height=opening.height,sill=opening.sill)
                peer['openings'].append(mirror)
    return faces


def opening_vertices(face, opening):
    if opening.id in face.get('opening_vertices_by_id',{}):
        return face['opening_vertices_by_id'][opening.id]
    a = np.array(face['a']); direction = (np.array(face['b']) - a) / (face['end'] - face['start'])
    left = a + direction * (opening.offset - face['start']); right = left + direction * opening.width
    z = face['elevation'] + opening.sill
    return [[*left, z], [*right, z], [*right, z + opening.height], [*left, z + opening.height]]


def exposed_floor_boundary(room,lowest):
    if room.floor_boundary!='auto':return {'outdoors':'Outdoors','ground':'Ground'}[room.floor_boundary]
    return 'Ground' if abs(room.elevation-lowest)<.001 else 'Outdoors'


def horizontal_faces(doc):
    from .energy_surfaces import enabled,compile_surfaces
    if enabled(doc):return compile_surfaces(doc)["horizontal"]
    """Pair exact stacked footprints; never label an intermediate floor as roof."""
    # Drawing blocks can have a smaller rooftop head or a setback before room
    # zoning exists. Use the same intersection-based pairing as zoned cells;
    # never enlarge the head to the lower footprint or call its contact a roof.
    partial_drawing_contact=False
    if (doc.reconstruction or {}).get('method')=='document-building':
        for a in doc.rooms:
            for b in doc.rooms:
                if a.id==b.id or abs(a.elevation+a.height-b.elevation)>.001:continue
                pa,pb=room_polygon(a),room_polygon(b)
                if pa.intersection(pb).area>=.002 and pa.symmetric_difference(pb).area>.002:
                    partial_drawing_contact=True
                    break
            if partial_drawing_contact:break
    if (doc.thermal_roof or doc.thermal_zones is not None or any(r.holes for r in doc.rooms)
            or partial_drawing_contact):
        return partitioned_horizontal_faces(doc)
    faces=[]
    lowest=min(r.elevation for r in doc.rooms)
    for r in doc.rooms:
        for side in ('floor','roof'):
            z=r.elevation if side=='floor' else r.elevation+r.height
            peers=[]
            for peer in doc.rooms:
                if peer.id==r.id:continue
                opposite=peer.elevation+peer.height if side=='floor' else peer.elevation
                if abs(z-opposite)>.001:continue
                a,b=Polygon(r.polygon),Polygon(peer.polygon)
                if a.intersection(b).area<.002:continue
                if a.symmetric_difference(b).area>.002:
                    raise ValueError('Návaznost podlaží vyžaduje přesně shodné půdorysy zón; částečné překryvy nejsou podporované.')
                peers.append(peer)
            if len(peers)>1:raise ValueError('Nejednoznačný protější strop nebo podlaha.')
            peer=peers[0] if peers else None
            faces.append(dict(id=f'{r.id}_{side}',room=r.id,kind='Floor' if side=='floor' else 'Ceiling' if peer else 'Roof',
                vertices=[[*q,z] for q in (list(reversed(r.polygon)) if side=='floor' else r.polygon)],
                boundary='Surface' if peer else exposed_floor_boundary(r,lowest) if side=='floor' else 'Outdoors',
                construction='internal' if peer else 'floor' if side=='floor' else 'roof',
                adjacent=f'{peer.id}_{"roof" if side=="floor" else "floor"}' if peer else None))
    return faces


def convex_patches(poly,min_area=1e-10):
    from shapely import constrained_delaunay_triangles,set_precision,normalize
    if poly.is_empty:return []
    poly=normalize(set_precision(poly,.000001));parts=list(poly.geoms) if hasattr(poly,'geoms') else [poly]
    result=[]
    for part in parts:
        if part.geom_type!='Polygon' or part.area<min_area:continue
        cells=list(constrained_delaunay_triangles(part).geoms)
        # Merge coplanar triangles into convex polygons. This removes thin
        # triangulation needles while keeping EnergyPlus shadow casters convex.
        while True:
            options=[]
            for i,t in enumerate(cells):
                for j,c in enumerate(cells[i+1:],i+1):
                    length=t.boundary.intersection(c.boundary).length
                    if length<1e-8:continue
                    merged=t.union(c)
                    if merged.geom_type=='Polygon' and not merged.interiors and merged.convex_hull.area-merged.area<1e-8:
                        options.append((length,i,j,merged.convex_hull))
            if not options:break
            _,i,j,merged=max(options,key=lambda x:x[0]);cells=[c for k,c in enumerate(cells) if k not in [i,j]]+[merged]
        for c in cells:
            if c.area<1e-10:continue
            c=c.simplify(.000001,preserve_topology=True)
            points=list(c.exterior.coords)[:-1]
            result.append(c)
    return result

def partitioned_horizontal_faces(doc):
    """Identical interface patches, including a separate unconditioned attic."""
    import hashlib
    from shapely import constrained_delaunay_triangles,set_precision,normalize
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union
    from . import roof_geometry as roof
    rooms=thermal_rooms(doc);lowest=min(r.elevation for r in rooms);faces=[]
    from .document_circulation import interfaces
    stair_interfaces=interfaces(doc)['connections']
    pieces=convex_patches
    def flat(room,side,poly,z):
        covered=[]
        for peer in rooms:
            if peer.id==room.id:continue
            opposite=peer.elevation+peer.height if side=='floor' else peer.elevation
            if abs(z-opposite)>.001:continue
            shared=poly.intersection(room_polygon(peer))
            if (doc.zoning or {}).get('exact_roof_contact_cells') and side=='floor' and roof.applies(doc.thermal_roof,peer):
                plateaus=[region for region in roof.regions(room_polygon(peer),doc.thermal_roof,not peer.roof_uncapped)
                    if abs(roof.height(doc.thermal_roof,region.representative_point().coords[0],not peer.roof_uncapped)-z)<1e-8
                    and all(abs(roof.height(doc.thermal_roof,q,not peer.roof_uncapped)-z)<1e-8 for q in list(region.exterior.coords)[:-1])]
                shared=shared.intersection(unary_union(plateaus)) if plateaus else Polygon()
            if shared.area<.000001:continue
            covered.append(shared)
            voids=[]
            for opening in (doc.plan_repair or {}).get('stair_openings',[]):
                if {room.source_room_id,peer.source_room_id}=={opening['lower_room_id'],opening['upper_room_id']}:voids.append(Polygon(opening['polygon']))
            void=shared.intersection(unary_union(voids)) if voids else Polygon()
            stair_patches=[]
            for opening in stair_interfaces:
                if {room.id,peer.id}=={opening['lower_cell_id'],opening['upper_cell_id']} and abs(z-opening['elevation_m'])<.001:
                    p=shared.intersection(unary_union([Polygon(q) for q in opening.get('polygons',[opening['polygon']])]))
                    stair_patches.append((p,opening['construction']))
            stair_void=unary_union([p for p,_ in stair_patches]) if stair_patches else Polygon()
            patches=[(shared.difference(void.union(stair_void)),'attic-ceiling' if room.roof_uncapped or peer.roof_uncapped else 'internal'),(void.difference(stair_void),'open-passage'),*stair_patches]
            for triangle,construction in [(t,c) for patch,c in patches for t in pieces(patch)]:
                coords=list(orient(triangle,sign=1).exterior.coords)[:-1]
                key=hashlib.sha256(repr(sorted((round(x,6),round(y,6)) for x,y in coords)).encode()).hexdigest()[:12]
                attic=room.roof_uncapped or peer.roof_uncapped
                faces.append(dict(id=f'{room.id}_{side}_{peer.id}_{key}',room=room.id,kind='Floor' if side=='floor' else 'Ceiling',
                    vertices=[[*q,z] for q in (list(reversed(coords)) if side=='floor' else coords)],boundary='Surface',
                    construction=construction,adjacent=f'{peer.id}_{"roof" if side=="floor" else "floor"}_{room.id}_{key}'))
        remaining=poly.difference(unary_union(covered)) if covered else poly
        from .roof_openings import protected_roof_patches
        exterior_patches=protected_roof_patches(doc,room,remaining,z) if side=='roof' else pieces(remaining)
        for i,triangle in enumerate(exterior_patches):
            coords=list(orient(triangle,sign=1).exterior.coords)[:-1]
            key=hashlib.sha256(repr(sorted((round(x,6),round(y,6)) for x,y in coords)).encode()).hexdigest()[:12]
            faces.append(dict(id=f'{room.id}_{side}_exterior_{key}',room=room.id,kind='Floor' if side=='floor' else 'Roof',
                vertices=[[*q,z] for q in (list(reversed(coords)) if side=='floor' else coords)],
                boundary=exposed_floor_boundary(room,lowest) if side=='floor' else 'Outdoors',construction='floor' if side=='floor' else 'roof',adjacent=None))
    for room in rooms:
        poly=room_polygon(room)
        flat(room,'floor',poly,room.elevation)
        if roof.applies(doc.thermal_roof,room):
            profile=doc.thermal_roof
            for region in roof.regions(poly,profile,not room.roof_uncapped):
                point=region.representative_point()
                if not room.roof_uncapped and abs(roof.height(profile,point.coords[0])-profile['ceiling_z'])<1e-8:
                    flat(room,'roof',region,profile['ceiling_z'])
                else:
                    from .roof_openings import protected_roof_patches
                    for triangle in protected_roof_patches(doc,room,region,None):
                        coords=list(orient(triangle,sign=1).exterior.coords)[:-1]
                        key=hashlib.sha256(repr(sorted((round(x,6),round(y,6)) for x,y in coords)).encode()).hexdigest()[:12]
                        faces.append(dict(id=f'{room.id}_roof_scan_{key}',room=room.id,kind='Roof',vertices=[[*q,roof.height(profile,q,not room.roof_uncapped)] for q in coords],boundary='Outdoors',construction='roof',adjacent=None))
        else:flat(room,'roof',poly,room.elevation+room.height)
    return faces


def validate(doc: Document):
    from . import gbxml_zones
    if gbxml_zones.active(doc):return gbxml_zones.validation(doc)
    from .energy_surfaces import enabled,spatial_cells,compile_surfaces,enclosure
    cell_mode=enabled(doc); spatial=thermal_rooms(doc);owners={}
    if cell_mode:
        try:spatial,owners=spatial_cells(doc)
        except (ValueError,KeyError) as exc:
            return dict(valid=False,errors=[dict(element_id=None,message=str(exc))],warnings=[],assumptions=assumptions(doc),rooms=len(thermal_rooms(doc)),openings=0,area_m2=sum(area(r) for r in thermal_rooms(doc)),volume_m3=sum(room_volume(doc,r) for r in thermal_rooms(doc)))
    elif (doc.zoning or {}).get('composite_zones'):
        return dict(valid=False,errors=[dict(element_id=None,message='Složené zóny se šikmou střechou nejsou podporované; rozdělte je před výpočtem.')],warnings=[],assumptions=assumptions(doc),rooms=len(thermal_rooms(doc)),openings=0,area_m2=sum(area(r) for r in thermal_rooms(doc)),volume_m3=sum(room_volume(doc,r) for r in thermal_rooms(doc)))
    errors, warnings = [], []
    from .zone_conditions import issues as zone_condition_issues
    errors.extend(zone_condition_issues(doc))
    from .physical_integrity import assess as assess_physical
    try:physical=assess_physical(doc)
    except (ValueError,KeyError,IndexError,TypeError) as exc:
        physical=dict(applicable=True,passed=False,issues=[dict(code='physical_check_failed',element_id=None,message='Kontrola fyzického modelu selhala: '+str(exc))])
    errors.extend(physical['issues'])
    circulation=(doc.zoning or {}).get('vertical_circulation')
    if circulation:
        for c in circulation['missing_connections']:errors.append(dict(element_id=None,message=f'Podlaží {c["lower_story"]} → {c["upper_story"]}: chybí doložené svislé propojení. Schodiště nelze vymyslet z počtu pater.'))
        if (doc.reconstruction or {}).get('document_recipe'):
            from .document_circulation import audit as stair_audit
            try:errors.extend(stair_audit(doc)['issues'])
            except (ValueError,KeyError) as exc:errors.append(dict(element_id=None,message='Kontrola schodišť selhala: '+str(exc)))
        else:
            for c in circulation['connections']:
                if c['thermal_status']=='unverified':errors.append(dict(element_id=c['part_id'],message='Schodiště je pracovně zobrazené, ale stropní otvor, návaznost tepelných zón a proudění vzduchu nejsou ověřené.'))
    elif len({r.story for r in thermal_rooms(doc) if r.story is not None})>1 and not any(p['kind']=='stair' for p in (doc.building or {}).get('parts',[])):
        warnings.append(dict(element_id=None,message='Více podlaží bez modelovaného schodiště: ověřte svislý přístup, případně doloženou rampu nebo vnější schodiště.'))
    if (doc.reconstruction or {}).get('method')=='document-building' and doc.thermal_zones is None:
        errors.append(dict(element_id=None,message='Stavební rekonstrukce z výkresů obsahuje agregované bloky a označené odhady. Před energetickým výpočtem vytvořte a ověřte tepelné zóny a jejich hranice.'))
    if doc.thermal_roof:
        from . import roof_geometry
        if not roof_geometry.current(doc):errors.append(dict(element_id=None,message='Střešní profil ze scanu je zastaralý; vytvořte nový návrh.'))
        if doc.thermal_roof['attic_boundary']=='unverified':errors.append(dict(element_id=None,message='Rovný strop pod hřebenem odděluje nezaměřený prostor půdy. Ověřte jeho tepelnou hranici, nebo výslovně zvolte pracovní ekvivalentní střechu.'))
        if doc.thermal_roof.get('conflicting_top_vertices'):warnings.append(dict(element_id=doc.thermal_roof['source_room_id'],message=f'{len(doc.thermal_roof["conflicting_top_vertices"])} horních bodů příček je nad proloženou šikminou; zdroj zůstává zachovaný, ověřte rozporné detekce.'))
    if doc.plan_repair:
        from . import plan_repair
        if not plan_repair.current(doc):errors.append(dict(element_id=None,message='Oprava podle půdorysu je zastaralá; znovu sestavte její návrh.'))
    if doc.thermal_zones is not None:
        from . import thermal_zoning
        if not thermal_zoning.current(doc):errors.append(dict(element_id=None,message='Rozdělení podle příček je zastaralé; vytvořte nový návrh.'))
        for gap in canonical_virtual_boundaries((doc.zoning or {}).get('virtual_boundaries',[])):
            if gap['status']=='unverified':errors.append(dict(element_id=gap['zone_ids'][0],message='Navržená hranice průchodu '+gap['id']+' ('+str(round(gap['length_m'],2))+' m) vyžaduje ověření; nejde o změřenou plnou stěnu.'))
        for issue in (doc.zoning or {}).get('unresolved_openings',[]):errors.append(dict(element_id=issue['id'],message=issue['message']))
    for issue in (doc.reconstruction or {}).get('roomplan_report',{}).get('issues',[]):
        if issue.get('status')=='unresolved':
            errors.append(dict(element_id=issue['id'],message=f'Nevyřešený prvek {issue["id"]}: {issue["message"]} Naměřená geometrie je zachovaná v importním reportu.'))
    if doc.reconstruction and doc.reconstruction.get('units')=='arbitrary':
        errors.append(dict(element_id=None, message='Rekonstrukce má relativní měřítko datasetu. Před energetickým výpočtem doložte převod do metrů a vytvořte stavební model.'))
    if not thermal_rooms(doc):
        errors.append(dict(element_id=None, message='Projekt zatím nemá energetické zóny. Nahrajte RoomPlan nebo převezměte prostory z IFC.'))
    polys = {}
    for room in spatial:
        poly = room_polygon(room)
        if not poly.is_valid or poly.area < .1 or len(set(room.polygon)) != len(room.polygon) or any(len(h)<3 or len(h)>100 for h in room.holes):
            errors.append(dict(element_id=room.id, message=f'{room.name}: půdorys je neplatný, kříží se nebo má plochu pod 0,1 m².'))
            continue
        if any(r.is_ccw for r in poly.interiors):errors.append(dict(element_id=room.id,message='Vnitřní obrysy místnosti musí být po směru hodinových ručiček.'))
        if not poly.exterior.is_ccw:
            errors.append(dict(element_id=room.id, message=f'{room.name}: vrcholy musí být seřazeny proti směru hodinových ručiček.'))
        if any(abs(v) > 10000 for point in room.polygon for v in point):
            errors.append(dict(element_id=room.id, message='Souřadnice musí být v lokálních metrech do 10 km.'))
        polys[room.id] = poly
        if not (.1 if room.thermal_role=='unconditioned' else 2)<=room.height<=12:
            errors.append(dict(element_id=room.id, message=f'{room.name}: naměřená výška {room.height:g} m je zachována v návrhu; aktuální výpočetní profil podporuje 2–12 m.'))
        for opening in room.openings:
            if opening.wall >= len(wall_edges(room)):
                errors.append(dict(element_id=opening.id, message='Otvor odkazuje na neexistující stěnu.')); continue
            a,b=wall_edges(room)[opening.wall]
            if opening.offset + opening.width > math.dist(a, b) + .001 or opening.sill + opening.height > room.height + .001:
                errors.append(dict(element_id=opening.id, message=f'{room.name}: otvor se nevejde do své stěny.'))
            if doc.thermal_roof:
                from .roof_geometry import applies,height
                if applies(doc.thermal_roof,room):
                    direction=(np.array(b)-a)/math.dist(a,b)
                    if any(room.elevation+opening.sill+opening.height>height(doc.thermal_roof,np.array(a)+direction*t)+.002 for t in [opening.offset,opening.offset+opening.width]):
                        errors.append(dict(element_id=opening.id,message=f'{room.name}: otvor zasahuje nad šikmý strop; zkontrolujte zdrojovou detekci.'))
            for other in room.openings:
                if opening.id >= other.id or other.wall != opening.wall:
                    continue
                if min(opening.offset+opening.width, other.offset+other.width) > max(opening.offset, other.offset)+.001 and min(opening.sill+opening.height, other.sill+other.height) > max(opening.sill, other.sill)+.001:
                    errors.append(dict(element_id=opening.id, message='Otvory se překrývají.'))
        warnings.extend(dict(element_id=room.id, message=n.replace('rovný strop a agregovaná zóna','rovný strop a zjednodušené zóny') if doc.thermal_zones is not None else n) for n in room.notes)
    for room in spatial:
        if not cell_mode and any(abs(room.elevation-r.elevation)<.001 and abs(room.height-r.height)>.001 for r in spatial):
            errors.append(dict(element_id=room.id, message='Zóny na stejné úrovni musí mít shodnou výšku; částečné výškové napojení stěn zatím není podporované.'))
    vertical_seen=set()
    for i, a in enumerate(spatial):
        for b in spatial[i+1:]:
            if a.id not in polys or b.id not in polys:
                continue
            if (doc.reconstruction or {}).get('roomplan_report') and a.story is not None and b.story is not None and a.story!=b.story:
                low,high=sorted((a,b),key=lambda r:r.elevation)
                gap=high.elevation-(low.elevation+low.height)
                if 0.05<gap<1 and polys[a.id].intersection(polys[b.id]).area>.5*min(polys[a.id].area,polys[b.id].area) and (low.story,high.story,round(gap,3)) not in vertical_seen:
                    vertical_seen.add((low.story,high.story,round(gap,3)))
                    errors.append(dict(element_id=low.id,message=f'Svislá návaznost úrovní {low.story} → {high.story}: mezi mediánem stropu a další podlahou zbývá {gap:.2f} m. Doplňte ověřenou geometrii stropu a tepelnou návaznost; půdorysné zarovnání tento rozdíl neřeší.'))
            if min(a.elevation+a.height,b.elevation+b.height)-max(a.elevation,b.elevation)<=.001:
                continue
            pa, pb = polys[a.id], polys[b.id]
            if pa.intersection(pb).area > .002:
                errors.append(dict(element_id=b.id, message=f'Místnosti {a.name} a {b.name} se překrývají.'))
            distance = pa.distance(pb)
            if .001 < distance < .35:
                facing=facing_wall_gaps(a,b)
                if facing:errors.append(dict(element_id=b.id, message=f'Mezera {distance:.2f} m mezi {a.name} a {b.name}: může jít o tloušťku příčky; návaznost je nutné opravit v analytickém modelu.',
                                             code='facing-wall-gap',related_ids=[a.id,b.id],facing_faces=facing))
    fs = []
    if not errors:
        try:
            fs = segments(doc)
            horizontal_faces(doc)
            if cell_mode:enclosure(doc)
            by_id = {f['id']:f for f in fs}
            for f in fs:
                for i,o in enumerate(f['openings']):
                    for other in f['openings'][i+1:]:
                        if f.get('opening_vertices_by_id'):
                            a=np.array(f['a']);axis=(np.array(f['b'])-a)/math.dist(f['a'],f['b'])
                            def pane_shape(p):return Polygon([(float((np.array(v[:2])-a)@axis),v[2]) for v in opening_vertices(f,p)])
                            if pane_shape(o).intersection(pane_shape(other)).area>1e-6:
                                errors.append(dict(element_id=o.id,message='Neshodné nebo překrývající se skutečné mnohoúhelníkové výplně.'))
                            continue
                        if min(o.offset+o.width,other.offset+other.width)>max(o.offset,other.offset)+.001 and min(o.sill+o.height,other.sill+other.height)>max(o.sill,other.sill)+.001:
                            errors.append(dict(element_id=o.id,message='Neshodné nebo překrývající se otvory na protějších stranách sdílené stěny.'))
                if f['adjacent'] and abs(by_id[f['adjacent']]['height']-f['height'])>2e-6:
                    errors.append(dict(element_id=f['room'], message='Nesouhlasí výšky sdílené stěny.'))
        except ValueError as exc:
            errors.append(dict(element_id=None, message=str(exc)))
    if not any(r.openings for r in thermal_rooms(doc)):
        warnings.append(dict(element_id=None, message='Model neobsahuje žádná okna ani dveře; ověřte úplnost obálky.'))
    if doc.exterior and doc.exterior.source!='ifc' and not doc.exterior.alignment_points:
        warnings.append(dict(element_id=None, message='Exteriérový podklad není ověřen kontrolními body.'))
    from .source_data import assess as assess_source_data
    transfer=assess_source_data(doc)
    errors.extend(i for i in transfer['issues'] if i['code']!='source_page_unreviewed')
    if transfer['applicable'] and transfer['page_counts']['unreviewed']:
        warnings.append(dict(code='source_extraction_incomplete',element_id=None,message=f"Přenos podkladů není uzavřen: {transfer['page_counts']['unreviewed']} neověřených stránek. Schválení a výpočet jsou blokované."))
    for issue in errors+warnings:issue["element_id"]=owners.get(issue.get("element_id"),issue.get("element_id"))
    return dict(valid=not errors, errors=errors, warnings=warnings, assumptions=assumptions(doc),physical_integrity=physical,source_data=transfer,
                ready_for_calculation=not errors and transfer['ready'],
                area_m2=round(sum(area(r) for r in thermal_rooms(doc)), 3), volume_m3=round(sum(room_volume(doc,r) for r in thermal_rooms(doc)), 3),
                conditioned_area_m2=round(sum(area(r) for r in thermal_rooms(doc) if r.thermal_role=='conditioned'),3),
                unconditioned_area_m2=round(sum(area(r) for r in thermal_rooms(doc) if r.thermal_role=='unconditioned'),3),
                exterior_wall_area_m2=round(sum(math.dist(f['a'],f['b'])*f['height'] for f in fs if not f['adjacent']), 3),
                rooms=len(thermal_rooms(doc)), openings=sum(len(r.openings) for r in thermal_rooms(doc)))


def surface_vertices(raw):
    m = np.array(raw['transform'], dtype=float)
    if m.size != 16 or not np.isfinite(m).all():
        raise ValueError('RoomPlan: neplatná transformace.')
    m = m.reshape(4,4,order='F')
    dimensions = raw.get('dimensions', [])
    if len(dimensions) < 2 or any(not math.isfinite(v) or v <= 0 for v in dimensions[:2]):
        raise ValueError('RoomPlan: neplatné rozměry povrchu.')
    corners = raw.get('polygonCorners') or [[-dimensions[0]/2,-dimensions[1]/2,0],[dimensions[0]/2,-dimensions[1]/2,0],[dimensions[0]/2,dimensions[1]/2,0],[-dimensions[0]/2,dimensions[1]/2,0]]
    if not 3 <= len(corners) <= 100:
        raise ValueError('RoomPlan: polygon musí mít 3–100 vrcholů.')
    return [(m @ np.array([*p,1.]))[:3] for p in corners]


def import_roomplan(raw, with_report=False):
    from .roomplan import import_scan
    rooms,report=import_scan(raw)
    return (rooms,report) if with_report else rooms


def align_points(source, target):
    """Yaw-only least squares similarity: preserve vertical building axes."""
    a, b = np.asarray(source,dtype=float), np.asarray(target,dtype=float)
    if a.shape != b.shape or a.ndim != 2 or a.shape[1] != 3 or not 3 <= len(a) <= 30 or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('Zadejte 3–30 odpovídajících kontrolních bodů [x,y,z] v metrech.')
    ac,bc = a[:,:2]-a[:,:2].mean(0),b[:,:2]-b[:,:2].mean(0)
    if np.linalg.matrix_rank(ac) < 2 or np.linalg.matrix_rank(bc) < 2:
        raise ValueError('Kontrolní body nesmí ležet na jedné přímce.')
    u,_,vt = np.linalg.svd(ac.T @ bc); d=np.eye(2); d[-1,-1]=np.linalg.det(vt.T @ u.T)
    rot = vt.T @ d @ u.T
    scale = float(np.sum((ac @ rot.T)*bc)/np.sum(ac*ac))
    if not .001 <= scale <= 1000:
        raise ValueError('Neplatné měřítko zarovnání.')
    translation_xy = b[:,:2].mean(0)-scale*(rot @ a[:,:2].mean(0)); tz = float(np.mean(b[:,2]-scale*a[:,2]))
    predicted=np.column_stack([scale*(a[:,:2] @ rot.T)+translation_xy, scale*a[:,2]+tz])
    return dict(translation=[*map(float,translation_xy),tz],rotation_deg=float(math.degrees(math.atan2(rot[1,0],rot[0,0]))),scale=scale,
                alignment_rmse=float(np.sqrt(np.mean(np.sum((predicted-b)**2,axis=1)))), alignment_points=len(a))
