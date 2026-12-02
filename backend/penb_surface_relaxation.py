"""Explicit stabilization of the zone-local surface boundary iteration.

ISO52016 D.2 note2 requires suitable relaxation for strong interactions but
does not prescribe a numerical coefficient or acceptance tolerance. These
are declared solver controls, never fitted energy corrections. A caller
must keep storage and weather fixed throughout one hour's iterations.
"""
from typing import Literal
import numpy as np
from pydantic import Field
from .models import Model
from .penb_normative import Basis


class Control(Model):
    method: Literal['d2_relaxed_local_surface_fixed_point']
    source_basis: Basis
    relaxation: float = Field(gt=0,le=1,allow_inf_nan=False)
    maximum_iterations: int = Field(ge=2,le=20000,strict=True)
    maximum_surface_mismatch_k: float = Field(gt=0,le=1e-5,allow_inf_nan=False)
    maximum_boundary_mismatch_w: float = Field(gt=0,le=1e-4,allow_inf_nan=False)


def solve(initial, conductance, evaluate, control):
    """Return a freshly evaluated, converged *unrelaxed* local solution.

    `evaluate` returns own surface temperatures in the same owner/side order
    as `initial`, plus opaque payload. It cannot advance old capacities.
    Convergence checks the fixed-point defect, not a small relaxed step.
    """
    guess=np.asarray(initial,dtype=float).copy()
    g=np.asarray(conductance,dtype=float)
    if guess.ndim!=1 or g.shape!=guess.shape or not np.isfinite(guess).all() or not np.isfinite(g).all() or np.any(g<=0):
        raise ValueError('Iterace povrchů vyžaduje konečné teploty a kladné vodivosti stejného rozměru.')
    for iteration in range(1,control.maximum_iterations+1):
        current,payload=evaluate(guess.copy())
        current=np.asarray(current,dtype=float)
        if current.shape!=guess.shape or not np.isfinite(current).all():
            raise ArithmeticError('Iterace sousedních povrchů vrátila neplatný stav.')
        defect=current-guess
        temperature=float(np.max(abs(defect),initial=0.))
        power=float(np.max(abs(defect)*g,initial=0.))
        if temperature<=control.maximum_surface_mismatch_k and power<=control.maximum_boundary_mismatch_w:
            return payload,dict(iterations=iteration,maximum_surface_mismatch_k=temperature,
                maximum_boundary_mismatch_w=power,relaxation=control.relaxation,
                solver_accuracy_is_normative_acceptance_tolerance=False)
        guess+=control.relaxation*defect
    raise ArithmeticError('D.2: iterace silně propojených zón nekonvergovala; neuzavřený výsledek se nesmí použít pro PENB.')
