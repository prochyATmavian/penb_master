"""Update only declared sequence rows; prove every other page unchanged."""
from pathlib import Path
import argparse,hashlib,json
import fitz
ROOT=Path(__file__).resolve().parents[1]
PDF=ROOT/'output/pdf/penb-mapa-modulu-a-predani-dat.pdf'
ROWS={
 'enex':(9,(47,350.3,548.2756,395.2),'Místní export ENEX',
 'XML, audit, seznam chybějících polí a ZIP s otisky jsou připravené. Místní XSD lze ověřit; aktuální oficiální schéma/import nebyly potvrzeny. Autentizované odeslání zůstává TODO.'),
 'alternatives':(9,(47,202.3,548.2756,258.6),'Alternativy, varianty a ekonomika',
 'Podrobné samostatně vypočtené případy všech technologií: fyzické ceny, přetoky, stálé platby a čtyři rodiny H. SZTE má vlastní náhradní srovnání. Původ a ověření energetických případů jsou oddělené od ekonomiky.'),
 'pv':(7,(47,356,548.2756,411.8),'FVE s dalšími soustavami',
 'Samostatné priority tepla a elektřiny, více TVsys, přímý H/TV, DC/AC, baterie FVE/KVET/OZE a export mají společnou knihu M6 a B/C/G. Cílené roční testy prošly; nové kombinace ještě nemají číselnou přejímku DEKSOFTu.'),
 'monthly':(7,(47,412.3,548.2756,468.6),'Obecný měsíční výpočet',
 'Použitelné měsíční větve: zóny, zdroje, rozvody, TV, SER/PAR a obě reference do M6 a protokolu. Složitější hodinové soustavy se předají hodinové cestě s konkrétním důvodem; vstupy se nedoplňují odhadem.'),
}
def pixels(page):return hashlib.sha256(page.get_pixmap(matrix=fitz.Matrix(1,1),alpha=False).samples).hexdigest()
def main():
 parser=argparse.ArgumentParser();parser.add_argument('row',choices=ROWS);parser.add_argument('--evidence-directory',type=Path,required=True)
 parser.add_argument('--pv-numeric-evidence',type=Path)
 parser.add_argument('--pv-full-chain-evidence',type=Path)
 args=parser.parse_args();index,box,title,body=ROWS[args.row]
 accepted_pv=False
 full_chain=False
 if args.pv_full_chain_evidence:
  assert args.row=='pv'and not args.pv_numeric_evidence
  evidence=json.loads(args.pv_full_chain_evidence.read_text())
  assert all(evidence['cases'][k]['actual_and_two_references_calculated']and evidence['cases'][k]['M6_arithmetic_passed']for k in ['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV'])
  assert evidence['whole_PENB_accepted']is False
  full_chain=True
  body='Čtyři vlastní roční průchody a obě reference do M6/B/C/D a pracovních PDF proběhly. Zbývá malá tepelná odchylka a odlišná dodaná energie KVET; úplná přejímka PENB neprošla. Komponentová shoda není vydatelnost dokumentu.'
 if args.pv_numeric_evidence:
  assert args.row=='pv'
  evidence=json.loads(args.pv_numeric_evidence.read_text())
  assert all(evidence['cases'][k]['accepted'] for k in ['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV','PV_CHP_BAT_ALT'])
  accepted_pv=True
  body='Čtyři kombinace FVE, TV, baterií a KVET souhlasí s DEKSOFTem po 8760 h; prošla i předem určená změna účinností. Výroba a dispečink jsou ověřeny na společných zdrojových potřebách, nikoli nezávislý výpočet celého PENB.'
 A=args.evidence_directory;A.mkdir(parents=True,exist_ok=True)
 source=PDF.read_bytes();(A/'before-map.pdf').write_bytes(source)
 doc=fitz.open(stream=source,filetype='pdf');before=[pixels(p)for p in doc];page=doc[index];rect=fitz.Rect(box)
 page.add_redact_annot(rect,fill=(1,1,1));page.apply_redactions(images=0,graphics=0)
 css='*{margin:0;padding:0}body{font-family:sans-serif}'
 titlebox=fitz.Rect(rect.x0+9,rect.y0+6,222,rect.y1-3)
 bodybox=fitz.Rect(233,rect.y0+6,rect.x1-9,rect.y1-3)
 status='E2E PROVEDENO / ROZDÍLY OTEVŘENÉ'if full_chain else'PŘEJÍMKA KOMPONENT PROŠLA'if accepted_pv else'PŘIPRAVENÝ EXPORT'if args.row=='enex'else'ROZŠÍŘENO / PŘEJÍMKA ČÁSTEČNÁ'if args.row=='pv'else'UZAVŘENO V ROZSAHU'
 results=[page.insert_htmlbox(titlebox,
   f'<div style="font-size:9pt;font-weight:bold;line-height:1.1">{title}</div>'
   f'<div style="font-size:6.8pt;color:{"#9c6210"if args.row=="pv"and not accepted_pv else"#176647"};padding-top:5pt">{status}</div>',css=css,scale_low=.8),
   page.insert_htmlbox(bodybox,f'<div style="font-size:8pt;line-height:1.17">{body}</div>',css=css,scale_low=.8)]
 if any(r[0]<0 for r in results):raise ValueError('Map row does not fit')
 page.draw_line((rect.x0,rect.y1),(rect.x1,rect.y1),color=(.83,.88,.9),width=.3)
 if index==9:
  footer=fitz.Rect(208,809.5,460,823)
  page.add_redact_annot(footer,fill=(1,1,1));page.apply_redactions(images=0,graphics=0)
  page.insert_htmlbox(footer,'<div style="font-size:8pt;color:#4c6570">Stav podle evidence v projektu · 11. listopadu 2026</div>',css=css)
 data=doc.tobytes(garbage=4,deflate=True);out=fitz.open(stream=data,filetype='pdf')
 assert all(pixels(p)==before[i]for i,p in enumerate(out)if i!=index)
 PDF.write_bytes(data);(A/'updated-map.pdf').write_bytes(data)
 out[index].get_pixmap(matrix=fitz.Matrix(1.6,1.6),alpha=False).save(A/f'map-page-{index+1}.png')
 (A/'map-preservation.json').write_text(json.dumps(dict(changed_page=index+1,row=args.row,
 all_other_pages_pixel_identical=True,pdf_sha256=hashlib.sha256(data).hexdigest()),indent=2)+'\n')
 print(json.dumps(dict(row=args.row,scales=[r[1]for r in results],other_pages_unchanged=True)))
if __name__=='__main__':main()
