"""Make a standalone chart and readable report from completed native results."""
import argparse,html,json,os
from pathlib import Path


def main():
    p=argparse.ArgumentParser();p.add_argument('--results',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    r=json.loads(args.results.read_text())
    if r['stage']!='complete-conditional-screening':raise ValueError('Report vyžaduje dokončenou analýzu.')
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault('MPLCONFIGDIR',str(out/'.matplotlib'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter
    rows=r['rankings'];base=r['reference']['baseline']['heating_kwh']
    fig,ax=plt.subplots(figsize=(11,7.5));fig.patch.set_facecolor('#f8f8f3');ax.set_facecolor('#f8f8f3')
    for i,row in enumerate(rows):
        low=row['heating_min_kwh']-base;high=row['heating_max_kwh']-base
        ax.barh(i,high-low,left=low,height=.58,color='#64816b',zorder=3)
        ax.text(high+max(120,.01*base),i,f"{row['heating_span_kwh']/1000:.2f} MWh".replace('.',','),va='center',fontsize=10,color='#334938')
    labels=[f"{('Posun teplot styku se zeminou' if row['key']=='ground_offset_c' else row['name'])}\n"+(('vypnuto / zapnuto') if row['key']=='garage_heating' else f"{row['low']:g}–{row['high']:g} {row['unit']}") for row in rows]
    ax.set_yticks(range(len(rows)),labels,fontsize=10);ax.invert_yaxis();ax.axvline(0,color='#293e33',linewidth=1.1,zorder=4)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x/1000:g}'.replace('.',',')))
    ax.grid(axis='x',color='#d9e0d6',linewidth=.7,zorder=0);ax.tick_params(axis='y',length=0,pad=12)
    for spine in ['top','right','left']:ax.spines[spine].set_visible(False)
    ax.spines['bottom'].set_color('#bcc8b9');ax.set_xlabel('Změna roční potřeby tepla vůči referenci [MWh/rok]',labelpad=12)
    ax.set_title('Které neznámé nejvíc mění výsledek?',loc='left',fontsize=18,pad=28,color='#293e33')
    fig.text(.02,.98,f"Vranov · revize {r['revision']} · referenční potřeba tepla {base/1000:.2f} MWh/rok",ha='left',va='top',fontsize=11,color='#56674e')
    fig.text(.02,.018,'Samostatné změny jednoho údaje. Pracovní rozsahy, nikoli společný interval nejistoty.\nStejné počasí, geometrie, stínění a 15min krok; sezónní teploty základů zůstávají pevné.',fontsize=9,color='#56674e')
    ax.margins(x=.17);fig.tight_layout(rect=[0,.06,1,.96]);fig.savefig(out/'sensitivity.png',dpi=160);fig.savefig(out/'sensitivity.svg');plt.close(fig)
    e=html.escape
    def n(v):return f'{v:,.0f}'.replace(',',' ')
    table=''.join(f"<tr><td><b>{e('Posun teplot styku se zeminou' if x['key']=='ground_offset_c' else x['name'])}</b><br><small>{x['low']:g}–{x['high']:g} {e(x['unit'])}</small></td><td>{n(x['heating_min_kwh'])}–{n(x['heating_max_kwh'])}</td><td><b>{n(x['heating_span_kwh'])}</b><br>{x['heating_span_percent']:.1f} %</td><td>{n(x['cooling_span_kwh'])}</td><td>{e(x['action'])}</td></tr>" for x in rows)
    notes=''.join('<li>'+e(x)+'</li>' for x in r['assumptions'])
    intervals=''.join(f"<p><b>{e(x['name'])}:</b> {e(x.get('note') or x['basis'])}</p>" for x in r['parameters'])
    body=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Vranov · Citlivost vstupů</title><style>body{{font:16px/1.6 system-ui;color:#263b30;background:#f8f8f3;max-width:1180px;margin:45px auto;padding:0 24px}}h1{{font-size:34px}}small{{color:#667560}}.meta{{display:flex;gap:36px;flex-wrap:wrap}}.meta strong{{font-size:27px;display:block}}img{{max-width:100%;height:auto}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{text-align:left;padding:13px;border-bottom:1px solid #d6dfd1;vertical-align:top}}th{{background:#e9eee2}}.note{{background:#f1e8d5;padding:20px;margin:25px 0}}li{{margin:10px 0}}@media print{{body{{margin:0}}table{{font-size:11px}}}}</style><h1>Citlivost vstupních údajů domu</h1><p>Vranov · revize {r['revision']} · technický výpočet EnergyPlus · Ideal Loads</p><div class="meta"><div>Referenční potřeba tepla<strong>{n(base)} kWh/rok</strong></div><div>Referenční potřeba chladu<strong>{n(r['reference']['baseline']['cooling_kwh'])} kWh/rok</strong></div><div>Prověřeno<strong>{len(rows)} údajů · {r['completed_cases']} scénářů</strong></div></div><p>Každý scénář mění jeden údaj a zachovává ostatní. Výsledky platí pro uvedená pracovní rozmezí a mohou se po jejich zpřesnění změnit. Šířky rozsahů nejsou procenta vysvětlené variability ani pravděpodobnosti.</p><img src="sensitivity.png" alt="Pořadí vlivu nejistých vstupů na potřebu tepla"><table><thead><tr><th>Údaj a rozmezí</th><th>Potřeba tepla kWh/rok</th><th>Rozdíl tepla</th><th>Rozdíl chladu kWh/rok</th><th>Možné zpřesnění</th></tr></thead><tbody>{table}</tbody></table><div class="note"><b>Podklady mohou zůstat nedostupné.</b> V takovém případě zachováme odůvodněný interval a vyhodnotíme, zda se navržené rozhodnutí při jeho změnách mění. Dokumentace není podmínkou a stejný nedostupný podklad znovu nevyžadujeme. Konkrétní dostupnost lze sdělit Codexu slovně.</div><h2>Jak analýza pokračuje</h2><p>Po doplnění dostupných údajů se interval upraví a analýza aktualizuje. Stejné nativní případy se znovu použijí podle hashů. U významných vazeb základů s podlahou a provozem musí následovat spřažené ověření; tato etapa drží půdní teplotní profily pevné. Výchozí analýza hodnotí stávající dům. Opatření lze přidat pomocí include_variants=true.</p><h2>Předpoklady a hranice</h2><ul>{notes}</ul><h2>Původ pracovních intervalů</h2>{intervals}<p><small>Zdrojový běh: {e(r['source_job_id'])}. Metoda: {e(r['method'])}. EPW SHA-256: {e(r['weather_sha256'])}. Model ani schválení budovy analýza nemění. Přesné vstupy, SQL, diagnostiky a manifest jsou v reprodukčním ZIP.</small></p></html>'''
    (out/'report.html').write_text(body);(out/'results.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
    print(json.dumps(dict(report=str(out/'report.html'),plot=str(out/'sensitivity.png'),parameters=len(rows),scenarios=r['completed_cases']),ensure_ascii=False))


if __name__=='__main__':main()
