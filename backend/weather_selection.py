"""Select the nearest available EPW by station header coordinates, in metres/km."""
import math


def distance_km(lat,lon,other_lat,other_lon):
    a,b=map(math.radians,[lat,other_lat]);dl=math.radians(other_lon-lon)
    h=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(dl/2)**2
    return 6371.0088*2*math.asin(math.sqrt(min(1,max(0,h))))


def location(doc):
    s=doc.settings
    if s.latitude is not None:return dict(latitude=s.latitude,longitude=s.longitude,label=s.location_label,source='settings')
    facts=(doc.brief or {}).get('facts',{}) or (doc.intake or {}).get('facts',{})
    if facts.get('latitude') is not None and facts.get('longitude') is not None:
        return dict(latitude=facts['latitude'],longitude=facts['longitude'],label=facts.get('address') or '',source='description')
    if doc.site_context and doc.site_context.get('bundle_id'):
        from . import site_context
        try:
            _,meta,_=site_context.bundle(doc.site_context['bundle_id']);_,_,lat,lon=site_context.frame(meta)
            return dict(latitude=lat,longitude=lon,label=s.location_label or doc.site_context.get('target_name',''),source='map-context')
        except (OSError,KeyError,ValueError):pass
    return None


def preview(doc):
    from .energy import weather_catalog,weather_file
    catalog=weather_catalog();loc=location(doc);warnings=[]
    ordered=sorted([{**w,'distance_km':distance_km(loc['latitude'],loc['longitude'],w['latitude'],w['longitude'])} for w in catalog],key=lambda w:(w['distance_km'],w['id'])) if loc else []
    if doc.settings.weather_mode=='manual':
        try:chosen=weather_file(doc.settings.weather);method='manual'
        except ValueError:chosen=None;method='manual-unavailable';warnings.append('Ručně vybraný soubor EPW není dostupný.')
        if loc and chosen:chosen={**chosen,'distance_km':distance_km(loc['latitude'],loc['longitude'],chosen['latitude'],chosen['longitude'])}
    elif loc:
        chosen=ordered[0] if ordered else None;method='nearest' if ordered else 'data-unavailable'
        if not ordered:warnings.append('Nejsou dostupné soubory počasí EPW; model lze připravit, výpočet vyžaduje doplnění katalogu.')
    elif doc.settings.weather_mode=='legacy':
        try:chosen=weather_file(doc.settings.weather)
        except ValueError:chosen=None
        method='legacy-without-location'
        warnings.append('Původní stanice starého projektu není ověřená podle lokality. Doplňte místo v rozhovoru s Codexem.')
    else:chosen=None;method='location-required'
    if chosen and loc and chosen['distance_km']>100:warnings.append('Nejbližší dostupný EPW je vzdálenější než 100 km; rozšiřte katalog pro tuto lokalitu.')
    public=lambda w:{k:v for k,v in w.items() if k!='path'}
    return dict(location=loc,mode='manual' if doc.settings.weather_mode=='manual' else 'nearest',method=method,
                station=public(chosen) if chosen else None,alternatives=[public(w) for w in ordered[:5]],available_stations=len(catalog),
                selection_rule='Nejmenší vzdálenost vzdušnou čarou mezi lokalitou a souřadnicemi stanice v hlavičce dostupného EPW; shody rozhoduje ID souboru.',
                warnings=warnings,needs_location=loc is None,weather_kind='EPW / typický meteorologický rok, nikoli aktuální předpověď.')


def resolve(doc):
    from .energy import weather_file
    selection=preview(doc)
    if not selection['station']:raise ValueError('Pro automatický výběr počasí doplňte lokalitu domu v rozhovoru s Codexem.' if selection['needs_location'] else 'Vybraný soubor počasí EPW není dostupný; doplňte katalog nebo změňte ruční výjimku.')
    return {**weather_file(selection['station']['id']),'selection':selection}


def sync(doc):
    selection=preview(doc)
    if selection['station']:
        doc.settings.weather=selection['station']['id']
        if selection['method']=='nearest':doc.settings.weather_mode='nearest'
    doc.weather_selection=selection
    return doc
