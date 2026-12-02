"""Read-only Czech address/place candidates from the official CUZK service."""
import httpx
from pyproj import Transformer

URL='https://ags.cuzk.gov.cz/arcgis/rest/services/RUIAN/MapServer/exts/GeocodeSOE/findAddressCandidates'


def search(query):
    query=query.strip()
    if not 2<=len(query)<=100:raise ValueError('Zadejte obec nebo adresu o 2–100 znacích.')
    with httpx.Client(timeout=25,follow_redirects=False) as client:
        r=client.get(URL,params=dict(f='json',SingleLine=query,outSR=4326,maxLocations=5,outFields='*'));r.raise_for_status();data=r.json()
    if data.get('error'):raise ValueError('ČÚZK nevrátilo lokalitu; upřesněte obec/okres nebo použijte souřadnice.')
    sr=data.get('spatialReference',{}).get('latestWkid',data.get('spatialReference',{}).get('wkid',4326));candidates=[]
    for c in data.get('candidates',[])[:5]:
        x,y=c['location']['x'],c['location']['y']
        if sr!=4326:x,y=Transformer.from_crs(sr,4326,always_xy=True).transform(x,y)
        if not (-90<=y<=90 and -180<=x<=180):continue
        candidates.append(dict(address=c.get('address',''),latitude=y,longitude=x,score=c.get('score'),type=c.get('attributes',{}).get('Addr_type'),attributes=c.get('attributes',{})))
    return dict(query=query,candidates=candidates,source=URL,attribution='© ČÚZK / RÚIAN',read_only=True,
                message='Porovnejte adresu s popisem uživatele. Při více odpovídajících místech se doptejte na obec/okres; samotné pořadí ani skóre nepotvrzuje správný dům. Obec postačuje pro počasí, ne pro přesné mapové zarovnání.')
