"""Prepare one explicit synthetic case; no vendor result or legal PENB claimed."""
import argparse,csv,gzip,hashlib,html,json,math,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.models import Document,Room,Opening
from backend.penb_assessment_models import Assessment,Construction,ZoneUse,Generator,HotWater,Photovoltaic
from backend import penb_project_adapter as adapter,penb_climate,penb_profiles,epb_ground,epb_building


def prepare(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    if (out/'case-manifest.json').exists():raise ValueError('Existing prepared case is preserved; choose another output directory.')
    case_id='REBUILD-LT-ONE-ZONE-001'
    doc=Document(id=case_id,name='SYNTETICKÝ TEST – jedna zóna 80 m²',rooms=[Room(
        id='Z1',name='Jedna zóna',polygon=[(0,0),(10,0),(10,8),(0,8)],height=2.7,origin='manual',
        notes=['Synthetic comparison geometry; not an existing building or a normative reference case.'],
        openings=[Opening(id='W1',wall=0,offset=4,width=2,height=1.5,sill=.9)])])
    parameters=dict(width_m=10,depth_m=8,height_m=2.7,window_m2=3,
        wall_u=.3,roof_u=.2,floor_u=.4,window_u=1.1,wall_capacity=100000,roof_capacity=50000,floor_capacity=100000,
        ground_lambda=1.5,ground_rho_c=1.8e6,wall_thickness=.3)
    basis=dict(title='Explicit synthetic LT comparison case',edition=case_id,
        sha256=hashlib.sha256(json.dumps(parameters,sort_keys=True).encode()).hexdigest(),
        locator='Generated case parameters; no actual building, vendor result or certified material declaration')
    constructions={k:Construction(kind=k,u_w_m2k=u,capacity_j_m2k=cap,mass_class='D',absorptance=.6)
        for k,u,cap in [('wall',.3,100000),('roof',.2,50000),('floor',.4,100000),('window',1.1,0)]}
    cfg=Assessment(address='SYNTETICKÝ TEST, bez skutečné adresy',purpose='Controlled comparison input, not issuance of a PENB',
        energy_reference_area_m2=80,residential_units=1,zones={'Z1':ZoneUse(profile_id='Obyt2',residential=True,design_units=3,
            heating_enabled=True,cooling_enabled=False,mechanical_ventilation=False,infiltration_air_changes=0,
            heating_convective_fraction=.4,cooling_convective_fraction=.4)},
        constructions=constructions,reference_un20={k:c.u_w_m2k for k,c in constructions.items()},
        reference_values_basis='Synthetic same-as-actual placeholders; this preparation calculates ACTUAL only and does not validate a reference building.',
        heating=Generator(kind='resistance',carrier='electricity',performance=1,distribution_efficiency=1,emission_efficiency=1,
            auxiliary_active_w=0,recoverable_distribution_fraction=0),hot_water=HotWater(enabled=False),pv=Photovoltaic(),
        zone_coupling='uncoupled_iso52016',include_sensitivity=False,automatic_setback=False,
        whole_window_transmittance=.5,fixed_shading_factor=.75,thermal_bridge_delta_u=.05,
        soil_conductivity_w_mk=1.5,soil_volumetric_capacity_j_m3k=1.8e6,stair_mixing_air_changes=0,
        source_notes=['All constants are explicit synthetic comparison choices, not values inferred from user documents.',
            'Obyt2 source profile, all hourly flows/gains and solar transposition must be matched before any vendor agreement is evaluated.'])
    climate=penb_climate.hourly()
    monthly=[math.fsum(h['temperature_c'] for h in climate if h['month']==m)/sum(h['month']==m for h in climate) for m in range(1,13)]
    stats=dict(external_mean_c=math.fsum(h['temperature_c'] for h in climate)/8760,
        external_amplitude_k=(max(monthly)-min(monthly))/2,minimum_temperature_month=monthly.index(min(monthly))+1)
    rsi=1/5.83
    cfg.ground_slabs={'Z1':epb_ground.ISOSlab(method='ISO-13370:2017-slab-no-edge-insulation',source_basis=basis,
        area_m2=80,exposed_perimeter_m=36,wall_thickness_m=.3,floor_resistance_m2k_w=1/.4-rsi-.04,
        ground_conductivity_w_mk=1.5,ground_volumetric_capacity_j_m3k=1.8e6,
        interior_surface_resistance_m2k_w=rsi,exterior_surface_resistance_m2k_w=.04,
        perimeter_bridge_w_mk=0,internal_mean_c=20,internal_amplitude_k=0,**stats)}
    cfg=Assessment.model_validate(cfg.model_dump(mode="json"))
    compiled=adapter.compile_project(doc,cfg)
    assert len(compiled['actual'].zones)==1
    zone=compiled['actual'].zones[0]
    assert zone.floor_area_m2==80
    def write(name,obj):
        data=(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode()
        if name.endswith('.gz'):data=gzip.compress(data,mtime=0)
        (out/name).write_bytes(data)
    write('project.json',doc.model_dump(mode='json'));write('configuration.json',cfg.model_dump(mode='json'))
    write('actual-input.json.gz',compiled['actual'].model_dump(mode='json'));write('services.json.gz',compiled['services'])
    write('envelope.json',compiled['envelope']);write('profile.json',penb_profiles.expand('Obyt2'))
    with (out/'mpo-climate.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(climate[0]));w.writeheader();w.writerows(climate)
    hours=zone.hours[-8760:]
    planes=sorted(hours[0].irradiation_w_m2)
    with (out/'thermal-hourly-inputs.csv').open('w',newline='') as f:
        fields=['hour_of_year','month','hour_ending','temperature_c','heating_setpoint_c','cooling_setpoint_c','airflow_m3_h','internal_gains_w','heating_enabled','cooling_enabled']
        w=csv.DictWriter(f,fieldnames=fields+['solar_'+p+'_w_m2' for p in planes]);w.writeheader()
        for i,h in enumerate(hours,1):
            row={k:getattr(h,k) for k in fields if k!='hour_of_year'};row['hour_of_year']=i
            row.update({'solar_'+p+'_w_m2':h.irradiation_w_m2[p] for p in planes});w.writerow(row)
    result=epb_building.calculate(compiled['actual'],include_hourly=False)
    write('our-thermal-result.json',result)
    summary=dict(case_id=case_id,synthetic=True,vendor_result_present=False,independent_vendor_cases_accepted=0,
        zones=1,area_m2=80,volume_m3=216,source_climate_sha256=penb_climate.EXPECTED_SHA256,
        ground_temperature_statistics=stats,
        annual_heating_need_kwh=result['annual_heating_need_kwh'],annual_cooling_need_kwh=result['annual_cooling_need_kwh'],
        scope='Actual sensible thermal calculation only; no Czech reference, complete delivered-energy acceptance or legal PENB',
        matching_required=['physical surface conventions and areas','capacity distribution and air/furniture capacity',
            'same MPO climate and calendar','same 8760-hour profile, gains and ventilation','same solar planes and window optics',
            'same ground statistics and physical slab','same warmup and initial conditions','same heating control and fractions'],can_issue=False)
    write('summary.json',summary)
    e=lambda value:html.escape(str(value))
    rows=[]
    for x in compiled['envelope']:
        rows.append('<tr>'+''.join('<td>'+e(x[k])+'</td>' for k in ['construction','boundary','area_m2','azimuth_deg','tilt_deg','u_w_m2k'])+'</tr>')
    (out/'input-sheet.html').write_text('<!doctype html><html lang="cs"><meta charset="utf-8"><title>Jednozónové srovnávací zadání Energie LT</title><style>body{max-width:1000px;margin:35px auto;font:16px/1.5 system-ui;color:#203e39}table{border-collapse:collapse;width:100%}td,th{padding:8px;border:1px solid #cbd5ce;text-align:left}.note{padding:15px;background:#fff1d8}</style><h1>RE:BUILD ↔ Energie LT: samostatný testovací případ</h1><p class="note">Syntetické zadání, nikoli skutečná budova nebo normový etalon; výsledek Energie zatím není k dispozici.</p><p>Jedna zóna 10 × 8 × 2,7 m, plocha 80 m², objem 216 m³; jedno svislé okno 2 × 1,5 m na stěně se zdrojovým azimutem dle tabulky, bez dalšího okolí.</p><table><tr><th>Konstrukce</th><th>Hranice</th><th>Plocha m²</th><th>Azimut °</th><th>Sklon °</th><th>U W/(m²K)</th></tr>'+''.join(rows)+'</table><p>Vytápění ideálním elektrickým zdrojem s účinnostmi 1 a bez pomocné energie, chlazení a TV vypnuté, bez FVE; typické užívání podle profilu MPO Obyt2.</p><p>Náš výsledek potřeby tepla: '+e(round(summary['annual_heating_need_kwh'],3))+' kWh/rok; jde o předběžný výsledek našeho enginu, nikoli o očekávaný výsledek výrobce.</p><h2>Podmínky srovnání</h2><ul>'+''.join('<li>'+e(s)+'</li>' for s in summary['matching_required'])+'</ul><p>Pokud nelze v Energii LT doložit shodnou volbu, zaznamenat rozdíl zadání a neposuzovat čísla jako shodu nebo chybu metody.</p><p><a href="configuration.json">Přesná konfigurace</a> · <a href="thermal-hourly-inputs.csv">8760 hodin vstupů</a> · <a href="mpo-climate.csv">Klima</a> · <a href="our-thermal-result.json">Náš výsledek</a> · <a href="summary.json">Rozsah a stav</a></p></html>')
    files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir() if p.is_file()}
    write('case-manifest.json',dict(files=files,producer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),**summary))
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',type=Path,required=True);a=p.parse_args();prepare(a.output_dir)
