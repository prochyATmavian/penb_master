"""Explicit whole-window U declaration and bounded Czech2025 inclination rule.

The six correction anchors were independently extracted from Energie2026.11
HelpIndex1010, which cites ČSN730540-2:2025 5.2.7 note2. This is a vendor
cross-check, not independent acceptance of the complete Czech methodology.
Never apply the correction twice or infer a glazing type from photographs.
"""
import hashlib
from pathlib import Path
from typing import Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class WindowU(Model):
    declared_u_w_m2k: float = Field(gt=0,le=10)
    declaration: Literal['installed_inclination','vertical_double_glazing','vertical_triple_glazing']
    tilt_deg: float = Field(ge=0,le=180)
    source_basis: Basis


def calculate(case:WindowU):
    delta=0.
    if case.declaration!='installed_inclination' and case.tilt_deg<90:
        horizontal,mid=(.5,.3) if case.declaration=='vertical_double_glazing' else (.2,.1)
        t=case.tilt_deg
        delta=horizontal+(mid-horizontal)*t/45 if t<=45 else mid*(90-t)/45
    return dict(declared_u_w_m2k=case.declared_u_w_m2k,delta_u_w_m2k=delta,
        installed_u_w_m2k=case.declared_u_w_m2k+delta,tilt_deg=case.tilt_deg,
        declaration=case.declaration,source_basis=case.source_basis.model_dump(mode='json'),
        source_locator='ČSN730540-2:2025 5.2.7 note2 as documented in Energie2026.11 help1010; explicit whole-window declaration only',
        vendor_rule_reviewed=True,full_normative_acceptance=False,
        reference_window_selection_supported=False,nzu_requirement_evaluation=False,
        implementation_sha256=IMPLEMENTATION_SHA256,can_issue=False)
