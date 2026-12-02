import math
import numpy as np
import ifcopenshell
import ifcopenshell.api
from .geometry import segments, opening_vertices, horizontal_faces, validate, thermal_rooms


def export_ifc(doc, path):
    report=validate(doc)
    if not report['valid']:
        raise ValueError('Nejprve opravte geometrické chyby modelu.')
    f=ifcopenshell.api.run('project.create_file',version='IFC4')
    project=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcProject',name=doc.name)
    unit=ifcopenshell.api.run('unit.add_si_unit',f,unit_type='LENGTHUNIT')
    ifcopenshell.api.run('unit.assign_unit',f,units=[unit])
    model=ifcopenshell.api.run('context.add_context',f,context_type='Model')
    body=ifcopenshell.api.run('context.add_context',f,context_type='Model',context_identifier='Body',target_view='MODEL_VIEW',parent=model)
    site=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcSite',name='Lokalita')
    building=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcBuilding',name=doc.name)
    levels={}
    for z in sorted({r.elevation for r in thermal_rooms(doc)}):
        level=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcBuildingStorey',name=f'Podlaží · {z:g} m')
        level.Elevation=z;levels[z]=level
        ifcopenshell.api.run('aggregate.assign_object',f,products=[level],relating_object=building)
    for parent,child in [(project,site),(site,building)]:
        ifcopenshell.api.run('aggregate.assign_object',f,products=[child],relating_object=parent)

    def metadata(element,source):
        pset=ifcopenshell.api.run('pset.add_pset',f,product=element,name='Pset_ReconstructionEvidence')
        ifcopenshell.api.run('pset.edit_pset',f,pset=pset,properties={'ProjectRevision':doc.revision,'Source':source,'AnalyticalAssumptions':('Scan-fitted gable and capped occupied ceiling; attic boundary requires review' if doc.thermal_roof else 'Flat roof')+'; equivalent thermal materials; assumed wall thickness','ModelElementId':element.Name})

    def mesh(element,vertices,faces):
        rep=ifcopenshell.api.run('geometry.add_mesh_representation',f,context=body,vertices=[vertices],faces=[faces])
        ifcopenshell.api.run('geometry.assign_representation',f,product=element,representation=rep)
        ifcopenshell.api.run('geometry.edit_object_placement',f,product=element)

    def prism(name,kind,poly,z,height,source,predefined=None,level_z=None,holes=None,shaped=None):
        if sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(poly,poly[1:]+poly[:1]))<0:poly=list(reversed(poly))
        element=ifcopenshell.api.run('root.create_entity',f,ifc_class=kind,name=name,**({'predefined_type':predefined} if predefined else {}))
        if shaped:vertices,faces=shaped
        elif holes:
            from .building_completion import mesh_from_polygon
            from shapely.geometry import Polygon
            vertices,faces=mesh_from_polygon(Polygon(poly,holes),z,z+height)
        else:
            vertices=[(x,y,z) for x,y in poly]+[(x,y,z+height) for x,y in poly]; n=len(poly)
            faces=[tuple(reversed(range(n))),tuple(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]
        mesh(element,vertices,faces)
        level=levels[level_z if level_z is not None else min(levels,key=lambda v:abs(v-z))]
        if kind=='IfcSpace':
            ifcopenshell.api.run('aggregate.assign_object',f,products=[element],relating_object=level)
        else:
            ifcopenshell.api.run('spatial.assign_container',f,products=[element],relating_structure=level)
        metadata(element,source)
        return element

    from .energy_surfaces import enabled,compile_surfaces
    compiled=compile_surfaces(doc) if enabled(doc) else None
    spaces={}
    for room in thermal_rooms(doc):
        from .roof_geometry import applies,volume_mesh
        shaped=volume_mesh(room,doc.thermal_roof) if applies(doc.thermal_roof,room) else None
        if compiled:
            vertices=[];faces=[]
            for face in compiled['walls']+compiled['horizontal']:
                if face['room']!=room.id:continue
                ring=[]
                for point in face['vertices']:
                    point=tuple(point)
                    if point not in vertices:vertices.append(point)
                    ring.append(vertices.index(point))
                faces.append(tuple(ring))
            shaped=(vertices,faces)
        spaces[room.id]=prism(room.name,'IfcSpace',room.polygon,room.elevation,room.height,room.origin,level_z=room.elevation,holes=room.holes,shaped=shaped)
    emitted=set()
    for face in horizontal_faces(doc):
        if face['id'] in emitted:continue
        room=next(r for r in thermal_rooms(doc) if r.id==face['room'])
        z=face['vertices'][0][2]
        vv=face['vertices'];shaped=None
        if doc.thermal_roof and face['kind']=='Roof':
            n=len(vv);shaped=(vv+[[x,y,h+.2] for x,y,h in vv],[tuple(reversed(range(n))),tuple(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)])
        virtual=face['construction']=='open-passage'
        prism(face['id'],'IfcVirtualElement' if virtual else 'IfcSlab',[v[:2] for v in vv],z-.2 if face['kind']=='Floor' or face['adjacent'] else z,.2,'derived',None if virtual else 'ROOF' if face['kind']=='Roof' else 'FLOOR',level_z=room.elevation,shaped=shaped)
        emitted.add(face['id'])
        if face['adjacent']:emitted.add(face['adjacent'])
    wall_entities={}; opening_entities=set()
    for face in segments(doc):
        key=face['key']
        if key in wall_entities:
            wall=wall_entities[key]
        else:
            a=np.array(face['a']); b=np.array(face['b']); direction=(b-a)/np.linalg.norm(b-a); normal=np.array([-direction[1],direction[0]])*.1
            from .roof_geometry import wall_vertices
            vv=wall_vertices(doc,face);n=len(vv);sides=[[*((np.array(v[:2])-normal).tolist()),v[2]] for v in vv]+[[*((np.array(v[:2])+normal).tolist()),v[2]] for v in vv]
            shaped=(sides,[tuple(reversed(range(n))),tuple(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)])
            wall=prism(face['id'],'IfcVirtualElement' if face.get('air_boundary') else 'IfcWall',[tuple(a-normal),tuple(b-normal),tuple(b+normal),tuple(a+normal)],face['elevation'],face['height'],'derived',shaped=shaped if doc.thermal_roof else None)
            wall_entities[key]=wall
        f.create_entity('IfcRelSpaceBoundary',GlobalId=ifcopenshell.guid.new(),RelatingSpace=spaces[face['room']],RelatedBuildingElement=wall,
                        PhysicalOrVirtualBoundary='VIRTUAL' if face.get('air_boundary') else 'PHYSICAL',InternalOrExternalBoundary='INTERNAL' if face['adjacent'] else 'EXTERNAL')
        for opening in face['openings']:
            vertices=opening_vertices(face,opening)
            aperture_key=(key,opening.kind,tuple(np.round(np.mean(vertices,axis=0),3)),round(opening.width,3),round(opening.height,3))
            if aperture_key in opening_entities:
                continue
            opening_entities.add(aperture_key)
            a=np.array(vertices[0][:2]); b=np.array(vertices[1][:2]); direction=(b-a)/np.linalg.norm(b-a); normal=np.array([-direction[1],direction[0]])*.11
            void=prism(opening.id+'_void','IfcOpeningElement',[tuple(a-normal),tuple(b-normal),tuple(b+normal),tuple(a+normal)],vertices[0][2],opening.height,'derived')
            ifcopenshell.api.run('feature.add_feature',f,feature=void,element=wall)
            fill=prism(opening.id,'IfcWindow' if opening.kind=='window' else 'IfcDoor',[tuple(a-normal*.25),tuple(b-normal*.25),tuple(b+normal*.25),tuple(a+normal*.25)],vertices[0][2],opening.height,'derived')
            fill.OverallHeight=opening.height; fill.OverallWidth=opening.width
            ifcopenshell.api.run('feature.add_filling',f,opening=void,element=fill)
    f.write(str(path))
    return dict(spaces=len(spaces),walls=len(wall_entities),revision=doc.revision)
