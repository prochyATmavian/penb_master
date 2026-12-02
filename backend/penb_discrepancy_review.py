"""Joint feasibility of PUBLIC rounded inputs, never inferred original inputs.

An LP witness proves only that all printed cells can coexist; it is never
fed to a building calculation or substituted for published source values.
"""
import hashlib,json
from pathlib import Path
import numpy as np
from scipy.optimize import linprog
from .penb_normative import CZ_NREN
DATA=Path(__file__).resolve().parents[1]/'validation/penb/current-2026-10-19'


def interval(text):
    if text=='0':return (0.,0.)
    x=float(text);half=.5*10**(-len(text.split('.')[1]) if '.' in text else 0)
    return max(0.,x-half),x+half


def run():
    data=json.loads((DATA/'trnava-input.json').read_text());target=json.loads((DATA/'trnava-expected.json').read_text())
    source=DATA/data['source_file']
    if hashlib.sha256(source.read_bytes()).hexdigest()!=data['source_sha256']:raise ValueError('Změněný původní veřejný PENB.')
    ledger=data['supplied_annual_ledger_mwh'];keys=[(c,u) for c,row in ledger.items() for u in row]
    bounds=[tuple((lo+1e-6,hi-1e-6)) if hi>lo else (lo,hi) for c,u in keys for lo,hi in [interval(ledger[c][u])]];rows=[];rhs=[];labels=[]
    for metric,items,weights in [('delivered',target['delivered_by_use'],dict.fromkeys(ledger,1.)),('primary',target['primary_by_use'],CZ_NREN)]:
        for use,text in items.items():
            a=np.array([weights[c] if u==use else 0 for c,u in keys]);lo,hi=interval(text)
            rows.extend([a,-a]);rhs.extend([hi-1e-6 if hi>lo else hi,-lo-1e-6 if hi>lo else -lo]);labels.append(metric+'.'+use)
    for name,weights in [('delivered',dict.fromkeys(ledger,1.)),('primary',CZ_NREN)]:
        a=np.array([weights[c] for c,u in keys]);lo,hi=interval(target[name+'_total'])
        rows.extend([a,-a]);rhs.extend([hi-1e-6 if hi>lo else hi,-lo-1e-6 if hi>lo else -lo]);labels.append(name+'_total')
    a=np.array(rows);b=np.array(rhs);solution=linprog(np.zeros(len(keys)),A_ub=a,b_ub=b,bounds=bounds,method='highs')
    feasible=bool(solution.success);witness=None
    if feasible:
        if np.max(a@solution.x-b)>1e-8:raise ArithmeticError('Neuzavřená kontrola zaokrouhlovacích intervalů.')
        witness={c:{u:float(solution.x[keys.index((c,u))]) for u in values} for c,values in ledger.items()}
    return dict(case=data['id'],source_sha256=data['source_sha256'],source_pages=data['source_pages'],
        exact_public_native_inputs_available=False,simultaneous_rounding_feasible=feasible,
        constraints_checked=labels,rounding_boundaries_excluded=True,feasibility_witness_not_original_data=witness,
        witness_used_in_energy_engine=False,original_targets_changed=False,strict_mismatches_preserved=True,
        conclusion='underdetermined_public_precision' if feasible else 'published_cells_mutually_inconsistent',
        reason=('Všechny zveřejněné součty i primární energie mohou současně vzniknout z nezaokrouhlených vstupů v intervalech tisku, takže bodový přepočet zaokrouhlené tabulky nedokazuje chybu enginu ani původce PENB.' if feasible else 'Zveřejněné buňky nelze současně splnit ani při jejich zaokrouhlovací nejistotě, proto je třeba ověřit původní podklad.'),
        proposed_resolution='Pro přejímací test použít přesný původní vstup nebo jiný nezávislý příklad se zveřejněnou přesností vstupů; matematický svědek nesmí nahradit skutečná data.',
        causal_rounding_proven=False,independent_complete_penb_accepted=False,can_issue=False)
