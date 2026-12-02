"""Public MPO regulatory climate, isolated from operational/local EPW selection."""
import csv
import hashlib
import io
import math
from datetime import datetime,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/'validation/penb/mpo-2022'
CLIMATE='ENB2023-klima_data-csv.csv'
EXPECTED_SHA256='557e1f8bbb835252aab4d791f18b3d594facc6af33aa4fe4d697231248a06837'
SOURCE='https://mpo.gov.cz/cz/energetika/energeticka-ucinnost/prohlaseni-k-vyuzivani-hodinovych-klimatickych-dat-pri-vypoctu-energeticke-narocnosti-budov--270834/'


def hourly():
    data=(ROOT/CLIMATE).read_bytes()
    if hashlib.sha256(data).hexdigest()!=EXPECTED_SHA256:raise ValueError('Originální normová klimadata MPO se změnila.')
    rows=list(csv.reader(io.StringIO(data.decode('cp1250')),delimiter=';'))
    if rows[20]!=['DD','MM','HH','TT','RH','GR','DR','BR','WV','WD','PP','E']:raise ValueError('Neznámé sloupce MPO.')
    result=[]
    keys=['day','month','hour_end','temperature_c','relative_humidity_percent','global_horizontal_w_m2',
          'diffuse_horizontal_w_m2','beam_horizontal_w_m2','wind_m_s','wind_deg','pressure_hpa','illuminance_lx']
    for i,r in enumerate(rows[22:]):
        if not any(r):continue
        values=[float(x.replace(',','.')) for x in r]
        if len(values)!=12 or any(not math.isfinite(x) for x in values):raise ValueError('Neplatná řádka MPO.')
        d=datetime(2001,1,1)+timedelta(hours=i)
        if values[:3]!=[d.day,d.month,d.hour+1]:raise ValueError('Chybí nebo je přeházená hodina MPO.')
        result.append(dict(zip(keys,values)))
    if len(result)!=8760:raise ValueError('Normový rok musí obsahovat právě 8760 hodin.')
    return result


def catalogue():
    try:
        data=hourly()
        return dict(status='verified',dataset_id='MPO-ENB2023-hourly-2022',sha256=EXPECTED_SHA256,hours=len(data),
            mean_temperature_c=math.fsum(x['temperature_c'] for x in data)/len(data),
            source_url=SOURCE,latitude=49.74,longitude=15.34,utc_offset_hours=1,daylight_saving=False,
            radiation='GR, DR and BR are HORIZONTAL W/m²; BR is not direct-normal irradiance.',
            scope='MPO recommended common Czech hourly boundary conditions, not the nearest weather station and not original TNI monthly test climate.',
            available_profiles=['ENB2023-kalendar_profily.xlsx','ENB2023-profily.xlsx'],
            profile_mapping_verified=False,hourly_solver_implemented=True,
            mpo_to_hourly_solver_pipeline_verified=False,
            hourly_solver_scope='Single-zone sensible outdoor boundaries only; explicit plane irradiation required.')
    except (OSError,ValueError) as e:return dict(status='blocked',reason=str(e),source_url=SOURCE)


def monthly_mean_temperatures():
    months = [[] for _ in range(12)]
    for row in hourly():
        months[int(row['month'])-1].append(row['temperature_c'])
    return tuple(math.fsum(values)/len(values) for values in months)


def monthly_horizontal_irradiation():
    months = [[] for _ in range(12)]
    for row in hourly():
        months[int(row['month'])-1].append(row['global_horizontal_w_m2'])
    return tuple(math.fsum(values)/1000. for values in months)
