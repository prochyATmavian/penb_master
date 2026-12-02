"""Extract public, unvetted examples; preserve inputs separately from targets.

No commercial executable, encrypted project or PDF script is executed.
The source's published aggregate U correction is retained as an audit operand;
its unknown physical category is never invented for the production calculator.
"""
import hashlib,json,re
from pathlib import Path
import fitz

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'validation/penb/public-cases-2026-10-19'

def decimal(text):return float(text.replace(' ','').replace(',','.'))
def save(name,data):(DATA/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
def checksum(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def assemblies():
    inputs=[];expected=[]
    with fitz.open(DATA/'vut-constructions.pdf') as pdf:
        for n in [4,6,8,15,17,19]:
            text=pdf[n].get_text(sort=True);output=pdf[n+1].get_text(sort=True)
            title=re.search(r'^\s*((?:STN|PDL|STR)[^\n]+: [^\n]+)',text,re.M)[1].strip()
            exclusion_legend='vrstvy uvedené šedým písmem nejsou ve výpočtu uvažovány' in text
            spans=[s for b in pdf[n].get_text('dict')['blocks'] for line in b.get('lines',[]) for s in line['spans']]
            layers=[]
            for line in text.splitlines():
                match=re.match(r'^\s*(\d+)\s+(.*?)\s*(\d+,\d{4})\s+(\d+,\d{3})\s+-',line)
                if match:
                    k,name,d,lam=match.groups()
                    markers=[s for s in spans if s['text'].strip()==k and 50<s['bbox'][0]<70 and 200<s['bbox'][1]<500]
                    assert len(markers)==1,(title,k,'Ambiguous visual row marker')
                    color=markers[0]['color']
                    assert color in [0,0x808080],(title,k,'Unreviewed source color')
                    if color==0x808080:assert exclusion_legend,'Gray has no documented interpretation'
                    layers.append(dict(id=k,name=name.strip() or 'Vrstva '+k+' dle zdrojové tabulky',
                        thickness_m=decimal(d),conductivity_w_mk=decimal(lam),
                        printed_thickness=d,printed_conductivity=lam,
                        included_in_calculation=not (exclusion_legend and color==0x808080),source_row_color=color,
                        exclusion_basis='Výslovná legenda PDF: šedé vrstvy se nezahrnují.' if color==0x808080 else None,
                        equivalent_air_layer='vzduchová' in name.lower()))
            assert len(layers)>=5 and [r['id'] for r in layers]==[str(i+1) for i in range(len(layers))]
            filmtext=text.split('Okrajové podmínky:')[0]
            inside=re.search(r'\bRsi\s+([\d,]+)\s+([\d,]+)',filmtext)[2]
            outside=re.search(r'\bRse\s+([\d,]+)\s+([\d,]+)',filmtext)[2]
            correction=re.search(r'Korekce součinitele prostupu tepla:\s+ΔU\s+([\d,]+)',output)[1]
            u=re.search(r'Součinitel prostupu tepla:\s+U\s+([\d,]+)',output)[1]
            resistance=re.search(r'Odpor při prostupu tepla:\s+RT\s+([\d,]+)',output)[1]
            key=title.split(':')[0]
            inputs.append(dict(id=key,title=title,layers=layers,inside=decimal(inside),outside=decimal(outside),
                declared_aggregate_correction=decimal(correction),printed_correction=correction,
                equivalent_thickness_diagnostic='spádové' in text,source_pages=[n+1,n+2]))
            expected.append(dict(id=key,corrected_u=decimal(u),corrected_resistance=decimal(resistance),
                u_decimals=len(u.split(',')[1]),resistance_decimals=len(resistance.split(',')[1]),source_pages=[n+2]))
    return inputs,expected

def energy_cases():
    # Transcription from the original vector PDFs, pages B/C/G, checked against
    # rendered pages; decimal strings preserve the actual published precision.
    uses=['heating','cooling','ventilation','humidity','dhw','lighting','other']
    cases=[dict(id='VUT-2023-DEKSOFT',file='vut-deksoft.pdf',program='ENERGETIKA 6.0.8',
        electricity=['0','0.11','10.5','0','2.67','6.52','0'],wood=['56.8','0','0','0','2.70','0','0'],ambient=['0','0.06','1.36','0','9.90','0.84','0'],
        delivered=['56.8','0.17','11.9','0','15.3','7.36','0'],delivered_total='91.5',
        primary_electricity=['0','0.28','27.4','0','6.95','17.0','0'],primary_wood=['5.68','0','0','0','0.27','0','0'],
        primary_total='57.5',export_credit='0',geometry=dict(total_area=2028.3,wall_area=717.6,roof_area=653.3,ground_area=544.9,opening_area=112.5,window_o2_jv_area=4.5),
        plant=[dict(id='heating',need_mwh='45.2',generation=.93,distribution=.92,emission=.93,expected_mwh='56.8'),
               dict(id='cooling',need_mwh='0.41',generation=2.9,distribution=.9,emission=.91,expected_mwh='0.17')]),
      dict(id='VUT-2023-ENERGIE',file='vut-energie.pdf',program='Energie 2020.11',
        electricity=['1.67','0.50','13.39','0','3.94','2.97','0'],wood=['50.05','0','0','0','8.11','0','0'],ambient=['4.31','0','0','0','7.82','2.08','0'],
        delivered=['56.03','0.50','13.39','0','19.87','5.04','0'],delivered_total='94.84',
        primary_electricity=['4.33','1.30','34.82','0','10.24','7.71','0'],primary_wood=['5.00','0','0','0','0.81','0','0'],
        primary_total='53.45',export_credit='10.77',geometry=dict(total_area=2029.6,wall_area=717.5,roof_area=653.3,ground_area=544.9,opening_area=114.0,window_o2_jv_area=6.0),plant=[])]
    inputs=[];targets=[]
    for case in cases:
        input_row=dict(id=case['id'],program=case['program'],source_file=case['file'],source_pages=dict(delivered=3,primary=4,plant=9 if 'DEKSOFT' in case['id'] else 9),
            reference_area_m2=1066.8,zone_areas_m2=[370.4,181.9,100.7,413.8],geometry=case['geometry'],
            carrier_end_uses_mwh={c:dict(zip(uses,case[c])) for c in ['electricity','wood','ambient']},
            primary_factors=dict(electricity=2.6,wood=.1,ambient=0),
            declared_export_credit_mwh=case['export_credit'],
            plant=[{k:v for k,v in row.items() if k!='expected_mwh'} for row in case['plant']])
        target=dict(id=case['id'],delivered_by_use=dict(zip(uses,case['delivered'])),delivered_total=case['delivered_total'],
            primary_by_carrier={'electricity':dict(zip(uses,case['primary_electricity'])),'wood':dict(zip(uses,case['primary_wood']))},primary_total=case['primary_total'],
            plant={row['id']:row['expected_mwh'] for row in case['plant']})
        inputs.append(input_row);targets.append(target)
    return inputs,targets

def mpo_geometry():
    labels=dict(volume='Obestavěný prostor',area='Celková plocha obalových konstrukcí, z toho:',shape='Faktor tvaru budovy A/V',
        transparent='Plocha průsvitných konstrukcí',opaque='Plocha neprůsvitných konstrukcí',walls='Plocha obvodových stěn',roof='Plocha střechy',
        floor='Plocha podlahy, z toho',openings='Plocha otvorových výplní, z toho',doors='Dveře',windows='Okna, z toho:')
    rows=[]
    with fitz.open(DATA/'mpo-parameters.pdf') as pdf:
        for i,n in enumerate(range(3,54,4)):
            text=pdf[n].get_text(sort=True);values={}
            for key,label in labels.items():
                if i==3 and key=='transparent':label='Plocha lehkého obvodového pláště'
                if i==3 and key=='openings':label='Plocha otevíravých otvorových výplní, z toho'
                m=re.search(re.escape(label)+r'(?:\s*\([^)]*\))?\s+(\d[\d ]*(?:,\d+)?)',text)
                if not m:raise ValueError(f'Missing {key} on MPO page {n+1}')
                values[key]=m[1].strip()
            rows.append(dict(id='MPO-2023-'+chr(65+i),page=n+1,printed=values,curtain_wall=i==3))
    return rows

def extract():
    ai,at=assemblies();ei,et=energy_cases()
    originals={name:dict(sha256=checksum(DATA/name),bytes=(DATA/name).stat().st_size) for name in ['vut-constructions.pdf','vut-deksoft.pdf','vut-energie.pdf','mpo-parameters.pdf','mpo-report.pdf']}
    inputs=dict(source_files=originals,assemblies=ai,energy=ei,mpo_geometry=mpo_geometry())
    targets=dict(assemblies=at,energy=et)
    save('benchmark-inputs.json',inputs);save('benchmark-expected.json',targets)
    print(json.dumps(dict(assemblies=len(ai),energy_cases=len(ei),mpo_geometry=len(inputs['mpo_geometry']),expected_separate=True)))

if __name__=='__main__':extract()
