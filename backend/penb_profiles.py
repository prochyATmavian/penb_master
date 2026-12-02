"""Read-only MPO hourly profiles, paired by title rather than inconsistent IDs."""
import calendar
from functools import lru_cache
import hashlib
import math
import re
import openpyxl
from .penb_climate import ROOT, SOURCE

PROFILE_SHA='d1332c132365fc3085835c0784f7587f750319f94acd296733036c187f21c3e7'
CALENDAR_SHA='2f33c0021ee0d106e9d37346175565f533db79bfd15ffba4b50a670bda45bb9f'
# Detailed sheets establish these area bases. Ubyt-3 has contradictory units.
AREA_VENTILATION_SOURCE = {
    'Sport5': 'Sport-5!C1:D1,D9:F10',
    'Vzd8': 'Vzd-8!D9:F10,G24',
    'Zdr7': 'Zdr-7!D9:F10,G24',
}
BED_VENTILATION_SOURCE = 'Zdr-1!D9:E10,D16:E16,G24,N24:O24'
FIELDS=['heating_c','cooling_c','air_changes_h','flow_m3_h_unit','rh_min_percent','rh_max_percent',
        'moisture_g_h_m2','dhw_l_h_unit','occupancy_m2_person','people_sensible_w_m2','equipment_w_m2','lighting_usage','illuminance_lx']
def normalized(text): return ' '.join(str(text).replace('\xa0',' ').lower().split())


@lru_cache(maxsize=1)
def load():
    pp=ROOT/'ENB2023-profily.xlsx'; cp=ROOT/'ENB2023-kalendar_profily.xlsx'
    if hashlib.sha256(pp.read_bytes()).hexdigest()!=PROFILE_SHA or hashlib.sha256(cp.read_bytes()).hexdigest()!=CALENDAR_SHA:
        raise ValueError('Otisk původních profilů/kalendáře MPO se změnil.')
    w=openpyxl.load_workbook(pp,read_only=True,data_only=True,keep_links=False)
    cw=openpyxl.load_workbook(cp,read_only=True,data_only=True,keep_links=False)
    central=list(cw.worksheets[0].iter_rows(values_only=True));cw.close()
    by_title={}
    for i,label in enumerate(central[2]):
        if label and i>=3:by_title.setdefault(normalized(label),[]).append(i)
    result={}
    try:
        for name in w.sheetnames:
            if not name.endswith('-profil'): continue
            key=name[:-7]; rows=list(w[name].iter_rows(max_row=76,max_col=15,values_only=True))
            cal=list(w[key+'-kalendar'].iter_rows(max_row=67,max_col=13,values_only=True))
            label=rows[0][4]
            if normalized(cal[0][5])!=normalized(label): raise ValueError('Název kalendáře neodpovídá profilu '+key)
            candidates=by_title.get(normalized(label),[])
            if key=='Ostat3':candidates=by_title.get(normalized('Ostatní provozy - stavby pro kulturu - výstavní prostory'),[])
            numbered=[i for i in candidates if central[1][i]==rows[0][2]]
            ci=(numbered or candidates or [None])[0]
            days=[]; anomalies=[]; central_id=central[1][ci] if ci is not None else None
            if ci is None:anomalies.append('Společný sešit má chybný nebo chybějící název této položky; použit je vlastní pojmenovaný kalendář profilu ze stejného sešitu.')
            elif rows[0][2]!=central_id: anomalies.append('Číslo profilu se mezi sešity liší; spojení bylo ověřeno podle celého názvu a všech 365 dnů.')
            if key=='Ostat3':anomalies.append('Společný kalendář zkracuje název výstavních prostor; shoda byla ověřena podle konkrétního listu a všech 365 dnů.')
            for month in range(1,13):
                for day in range(1,calendar.monthrange(2001,month)[1]+1):
                    index=3+day-1 if month<=6 else 36+day-1
                    column=2+2*((month-1)%6)
                    kind=cal[index][column]
                    target=central[len(days)+4]
                    if ci is not None and (target[0],target[1],target[ci])!=(month,day,kind):
                        raise ValueError('Neshoda 365denního kalendáře '+key+f' {day}.{month}.')
                    if kind not in [1,2,3,4,5]:raise ValueError('Neznámý typ dne MPO.')
                    days.append(dict(month=month,day=day,day_type=int(kind)))
            blocks={}
            for kind,first in [(1,4),(2,28),(5,52)]:
                actual=[]
                for h,row in enumerate(rows[first:first+24],1):
                    if row[1]!=h:raise ValueError('Nesouvislé hodiny MPO '+key)
                    values={field:(float(v) if isinstance(v,(int,float)) else None) for field,v in zip(FIELDS,row[2:15])}
                    if any(v is not None and not math.isfinite(v) for v in values.values()):raise ValueError('Nečíselný profil MPO.')
                    actual.append(dict(hour_ending=h,**values))
                blocks[kind]=actual
            # Row 29 explicitly labels the shared Saturday/Sunday/holiday block.
            if not all(str(n) in str(rows[28][0]) for n in [2,3,4]):raise ValueError('Neověřené sdílení víkendového bloku '+key)
            hours=[dict(d,**row) for d in days for row in blocks[1 if d['day_type']==1 else 5 if d['day_type']==5 else 2]]
            detail_name=next((s for s in w.sheetnames if re.sub(r'[- ]','',s).lower()==key.lower() and s!=name),None)
            detail=list(w[detail_name].iter_rows(max_row=19,max_col=6,values_only=True)) if detail_name else []
            meta=dict(design_occupancy_m2_unit=detail[15][3] if detail else None,dhw_unit=detail[14][3] if detail else None,
                ventilation_unit=detail[9][3] if detail else None)
            result[key]=dict(id=key,label=label,profile_number=rows[0][2],central_calendar_number=central_id,
                hours=hours,days=days,anomalies=anomalies,**meta,
                central_calendar_verified=ci is not None,
                source=dict(url=SOURCE,profile_sha256=PROFILE_SHA,calendar_sha256=CALENDAR_SHA,
                    cells=name+'!C:O5:76; '+key+'-kalendar!C:M4:67; calendar title column '+str(ci+1 if ci is not None else 'unmatched')))
    finally:w.close()
    return result


def catalogue():
    return [dict(id=p['id'],label=p['label'],hours=len(p['hours']),anomalies=p['anomalies']) for p in load().values()]


def expand(key):
    if key not in load():raise ValueError('Neznámý profil MPO: '+key)
    # The cached source records are never mutated by a consumer.
    import copy
    return copy.deepcopy(load()[key])


def outdoor_flow(hour, floor_area_m2, air_volume_m3, people_scale, profile_id, *, ventilation_area_m2=None):
    ach = hour['air_changes_h'] or 0.
    per_unit = hour['flow_m3_h_unit'] or 0.
    if ach and per_unit:
        raise ValueError('Profil současně zadává ACH i průtok na jednotku; vyžaduje ověřenou volbu '+profile_id)
    if ventilation_area_m2 is not None:
        if profile_id not in AREA_VENTILATION_SOURCE or ach or not math.isfinite(ventilation_area_m2) or ventilation_area_m2 <= 0:
            raise ValueError('Plošný průtok vyžaduje doložený plošný profil bez ACH a kladnou plochu.')
        return per_unit*ventilation_area_m2
    occupancy = hour['occupancy_m2_person']
    current_units = floor_area_m2/occupancy if occupancy and occupancy > 0 else 0.
    return ach*air_volume_m3 + per_unit*current_units*people_scale
