"""Convert a declared fuel basis once at the Czech assessment boundary.

Decree264/2020 §2(h): fuel energy in the PENB is based on net calorific value.
Detailed boiler equations retain their original HHV energy-conservation ledger.
No universal natural-gas conversion factor is assumed.
"""
import math
import numpy as np


def to_net(values,basis,ratio=None):
    data=np.asarray(values,dtype=float)
    if not np.isfinite(data).all() or np.any(data<0):raise ValueError('Palivová energie musí být konečná a nezáporná.')
    if basis=='gross_calorific_value':
        if ratio is None or not math.isfinite(ratio) or not 1<=ratio<=1.5:
            raise ValueError('Převod spalného tepla na výhřevnost vyžaduje doložený poměr HHV/LHV.')
        factor=1/ratio
    elif basis=='net_calorific_value':
        if ratio is not None:raise ValueError('Palivo již na výhřevnost se nesmí převést podruhé.')
        factor=1.
    else:raise ValueError('Chybí jednoznačný základ palivové energie.')
    return data*factor,dict(input_basis=basis,output_basis='net_calorific_value',fuel_hhv_lhv_ratio=ratio,
        conversion_factor=factor,input_kwh=float(data.sum()),output_kwh=float(data.sum()*factor),
        source_locator='Vyhláška264/2020 Sb. §2(h), aktuální znění222/2024; no assumed fuel ratio',
        component_hhv_balance_retained=True)
