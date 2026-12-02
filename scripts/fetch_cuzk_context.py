"""Fetch an attributed numerical terrain/surface patch for a selected S-JTSK point.

Not a scraper of Mapy.com. Output is an unregistered context reference, not an
EnergyPlus shading model. Surface mesh still includes the target building.
"""
import argparse,hashlib,json,math
from datetime import datetime,timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse
import httpx
import numpy as np
from PIL import Image

API='https://ags.cuzk.gov.cz/arcgis2/rest/services/'
LICENSE='https://www.cuzk.gov.cz/Uvod/Produkty-a-sluzby/Otevrena-data/Otevrena-data-zakladni-informace.aspx'


def fetch(client,name,x,y,radius,cell,out):
    service=API+name+'/ImageServer';meta=client.get(service,params={'f':'json'});meta.raise_for_status();meta=meta.json()
    bbox=[x-radius,y-radius,x+radius,y+radius];n=int(math.ceil(radius*2/cell))
    params=dict(f='json',bbox=','.join(map(str,bbox)),bboxSR=5514,imageSR=5514,size=f'{n},{n}',format='tiff',pixelType='F32',
                renderingRule=json.dumps({'rasterFunction':'None'}),interpolation='RSP_NearestNeighbor')
    r=client.get(service+'/exportImage',params=params);r.raise_for_status();info=r.json()
    if 'error' in info:raise ValueError(info['error'])
    href=info['href'];u=urlparse(href)
    if u.scheme!='https' or u.hostname!='ags.cuzk.gov.cz':raise ValueError('Unexpected raster output host.')
    image=client.get(href);image.raise_for_status();raw=image.content
    with Image.open(BytesIO(raw)) as im:
        if im.mode!='F':raise ValueError(f'Expected numerical F32 heights, got {im.mode}; shaded imagery is not elevation data.')
        grid=np.array(im,dtype=np.float32)
    valid=np.isfinite(grid)&(grid>-500)&(grid<5000)
    if valid.mean()<.95:raise ValueError('Raster has too much missing height data for this context patch.')
    (out/(name+'.tif')).write_bytes(raw);np.savez_compressed(out/(name+'.npz'),heights_bpv_m=grid,valid=valid)
    (out/(name+'-service.json')).write_text(json.dumps(meta,ensure_ascii=False,indent=2))
    return grid,valid,dict(service=service,request=params,extent=info['extent'],width=grid.shape[1],height=grid.shape[0],
                          native_cell_m=meta['pixelSizeX'],export_cell_m=cell,raster_sha256=hashlib.sha256(raw).hexdigest(),
                          height_min_m=float(grid[valid].min()),height_max_m=float(grid[valid].max()),valid_fraction=float(valid.mean()),
                          acquisition_date='Unknown; fetch time is not acquisition time. Inspect source tile metadata before use.')


def mesh(grid,valid,extent,x0,y0,z0,path,cell):
    h,w=grid.shape;dx=(extent['xmax']-extent['xmin'])/w;dy=(extent['ymax']-extent['ymin'])/h;step=max(1,int(round(cell/dx)))
    rows=list(range(0,h,step));cols=list(range(0,w,step));ids={};lines=['# Derived from CUZK DMP/DMR; CC BY 4.0; local S-JTSK grid axes, Z-up; NOT registered to the interior scan.']
    for i in rows:
        for j in cols:
            if not valid[i,j]:continue
            ids[i,j]=len(ids)+1;xx=extent['xmin']+(j+.5)*dx-x0;yy=extent['ymax']-(i+.5)*dy-y0
            lines.append(f'v {xx:.6f} {yy:.6f} {float(grid[i,j])-z0:.6f}')
    faces=0
    for ia,ib in zip(rows,rows[1:]):
        for ja,jb in zip(cols,cols[1:]):
            for keys in [((ia,ja),(ib,ja),(ib,jb)),((ia,ja),(ib,jb),(ia,jb))]:
                if all(k in ids for k in keys):lines.append('f '+' '.join(str(ids[k]) for k in keys));faces+=1
    path.write_text('\n'.join(lines)+'\n');return dict(vertices=len(ids),triangles=faces,mesh_cell_m=step*dx,method='sampled height-field triangulation; open surface, no cadastral building segmentation')


def main():
    p=argparse.ArgumentParser();p.add_argument('--x',required=True,type=float);p.add_argument('--y',required=True,type=float);p.add_argument('--radius',default=150,type=float);p.add_argument('--out',required=True);args=p.parse_args()
    if not 20<=args.radius<=500:raise ValueError('Use a 20–500 m radius for a bounded context patch.')
    out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    with httpx.Client(timeout=90,follow_redirects=True) as c:
        terrain,tm,dt=fetch(c,'dmr5g',args.x,args.y,args.radius,2.,out)
        surface,sm,ds=fetch(c,'dmp',args.x,args.y,args.radius,1.,out)
    i,j=np.array(terrain.shape)//2;z0=float(np.median(terrain[max(0,i-2):i+3,max(0,j-2):j+3]))
    dt['mesh']=mesh(terrain,tm,dt['extent'],args.x,args.y,z0,out/'terrain.obj',4.)
    ds['mesh']=mesh(surface,sm,ds['extent'],args.x,args.y,z0,out/'surface.obj',4.)
    report=dict(attribution='© ČÚZK; mesh simplification by RE:BUILD',license='CC BY 4.0',license_source=LICENSE,fetched_at=datetime.now(timezone.utc).isoformat(),
                origin=dict(x=args.x,y=args.y,z=z0,crs='EPSG:5514',height_datum='Bpv / Baltic 1957'),radius_m=args.radius,
                datasets=dict(terrain=dt,surface=ds),registered_to_building=False,target_building_removed=False,energy_ready=False,
                limitations=['DSM includes buildings and vegetation and still contains the target house.','Mesh is a sampled height field, not a watertight textured photogrammetric city model.',
                             'Acquire/verify scan-to-map control points, true north/grid convergence and absolute Z before shading use.','Classify deciduous vegetation with seasonal transmission instead of treating every canopy as an opaque building.'])
    (out/'context.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='datasets'},ensure_ascii=False,indent=2))
    print({name:(d['height_min_m'],d['height_max_m'],d['mesh']) for name,d in report['datasets'].items()})


if __name__=='__main__':main()
