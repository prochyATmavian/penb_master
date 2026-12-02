"""Explicit EPB source arithmetic; never the default normative arithmetic.

The source declares f_int_c as Single and multiplies (1-f_int_c) by a
Variant from the worksheet. Its stored node temperatures independently
confirm a Single-rounded complement. Other gains use typed Double powers.
Keeping this tiny gain surplus explicit reproduces the published workbook
without contaminating the conservative binary64 building solver.
"""
from typing import Literal
import hashlib
from pathlib import Path
import numpy as np

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

Policy=Literal['conservative_binary64','epb_vba_single']


def fractions(value:float,policy:Policy,*,internal=False):
    if policy=='conservative_binary64':return value,1-value
    if policy!='epb_vba_single':raise ValueError('Neznámá politika numerické aritmetiky.')
    convective=float(np.float32(value))
    radiant=float(np.float32(1-np.float32(convective))) if internal else 1-convective
    return convective,radiant
