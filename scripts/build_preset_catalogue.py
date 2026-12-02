"""Extract selected vendor recommendations with locators; keep historic tables out."""
import csv,hashlib,json,re,pprint
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'validation/penb/kcad-current-2026-10-21'
SPECS={'183':('distribution','emission_efficiency',.01),'184':('distribution','distribution_efficiency',.01),
 '195':('heating','performance',.01),'232':('distribution','cooling_emission',.01),'233':('distribution','cooling_distribution',.01),
 '320':('ventilation','unit_sfp_ws_m3',1)}

def main():
 rows={r['HelpIndex']:r for r in csv.DictReader((SOURCE/'help-export.csv').open())};out=[]
 sha=hashlib.sha256((SOURCE/'energie-2026.11-help.mdb').read_bytes()).hexdigest()
 for idx,(category,field,multiplier) in SPECS.items():
  r=rows[idx];text='\n'.join(v for k,v in r.items() if k not in ('HelpIndex','HelpTitle','HelpOnly') and v);section='';n=0
  for line in text.splitlines():
   if line.strip()=='*':break
   if '---#@#---' in line:section=line.split('---#@#---')[-1];continue
   # Only current ČSN recommendations; TNI/foreign/historic branches stay excluded.
   if 'ČSN' not in section or 'TNI' in section:continue
   m=re.match(r'^\s*(\d+(?:[.,]\d+)?)\s+(.+?)\s*$',line)
   if not m:continue
   if idx=='195' and 'kotel' not in m[2].lower():continue
   n+=1
   out.append(dict(id=f'energie-{idx}-{n}',category=category,label=m[2],kind='standard',values={field:round(float(m[1].replace(',','.'))*multiplier,8)},
    conditions=section,compatible_generator_kind='boiler' if idx=='195' else None,
    sources=[dict(title='Energie 2026.11 · '+r['HelpTitle'],url='https://kcad.cz/cz/ke-stazeni/energie/',edition='2026.11',locator='HelpIndex '+idx+'; '+section,sha256=sha)],
    note='Doporučená typová hodnota z nápovědy výrobce. Použití pro tuto budovu je předpoklad; podmínky doporučení musí odpovídat skutečné soustavě.'))
 dest=ROOT/'backend/building_preset_catalogue.py'
 dest.write_text('"""Generated source-located recommendations; scripts/build_preset_catalogue.py."""\nDATA = '+pprint.pformat(dict(version=1,source_sha256=sha,entries=out),width=110,sort_dicts=False)+'\n')
 print(json.dumps(dict(entries=len(out),categories=sorted({e['category'] for e in out}))))
if __name__=='__main__':main()
