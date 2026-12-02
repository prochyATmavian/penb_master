"""Block-Newton solution of current-hour surfaces with ONE physical wall.

Wall interior nodes are eliminated exactly by a Schur complement. Each zone
solves its own surface boundary values, seeded from the previous hour; damped
Jacobi iteration closes the simultaneous physical equations. The previous
hour supplies an initial guess, not D.2's prescribed delayed boundary for a
solid partition. The legacy input name remains for compatibility. Wall storage
and capacity are never duplicated. Numerical residual limits are solver
accuracy, not normative test tolerances; method acceptance remains separate.
"""
import numpy as np
from scipy.linalg import lu_factor,lu_solve

SOURCE='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210'


def prepare(matrix,owners,partition_interiors,operative,gh,gc):
    a=matrix.toarray() if hasattr(matrix,'toarray') else np.asarray(matrix)
    inside=np.array(sorted(partition_interiors),dtype=int)
    kept=np.array([i for i in range(len(a)) if i not in set(inside)],dtype=int)
    inner=lu_factor(a[np.ix_(inside,inside)]) if len(inside) else None
    lift=lu_solve(inner,a[np.ix_(inside,kept)]) if len(inside) else np.zeros((0,len(kept)))
    reduced=a[np.ix_(kept,kept)]-a[np.ix_(kept,inside)]@lift
    gain_h=gh[kept]-a[np.ix_(kept,inside)]@lu_solve(inner,gh[inside]) if len(inside) else gh[kept]
    gain_c=gc[kept]-a[np.ix_(kept,inside)]@lu_solve(inner,gc[inside]) if len(inside) else gc[kept]
    # Radiant gains inside a wall are attached to its two faces, not its interior.
    if np.any(gh[inside]) or np.any(gc[inside]):raise ValueError('Iterace hranic vyžaduje zisky sdílených příček pouze na fyzických površích.')
    blocks=[];cross=reduced.copy()
    for zone in range(len(operative)):
        idx=np.array([j for j,k in enumerate(kept) if owners[k]==zone],dtype=int)
        if not len(idx):raise ValueError('Prázdný blok tepelné zóny.')
        factor=lu_factor(reduced[np.ix_(idx,idx)])
        h=lu_solve(factor,gain_h[idx,zone]);c=lu_solve(factor,gain_c[idx,zone])
        op=operative[zone,kept[idx]]
        if np.any(operative[zone,inside]) or np.any(operative[zone,kept[np.setdiff1d(np.arange(len(kept)),idx)]]):raise ValueError('Operativní teplota odkazuje na povrchy mimo vlastní zónu.')
        cross[np.ix_(idx,idx)]=0
        blocks.append((idx,factor,h,c,op,lu_solve(factor,np.eye(len(idx)))))
    return dict(newton_cache={},a=a,inside=inside,kept=kept,inner=inner,lift=lift,cross=cross,blocks=blocks,gh=gh,gc=gc)


def solve(p,rhs,old,lower,upper,heat,cool,*,relaxation=.5,maximum_iterations=1000,residual_w=1e-7):
    inside,kept=p['inside'],p['kept']
    inner_rhs=lu_solve(p['inner'],rhs[inside]) if len(inside) else np.zeros(0)
    b=rhs[kept]-p['a'][np.ix_(kept,inside)]@inner_rhs
    guess=old[kept].copy();power=np.zeros(len(p['blocks']))
    for iteration in range(1,maximum_iterations+1):
        effective=b-p['cross']@guess;current=np.empty_like(guess)
        modes=[];derivatives=[]
        for i,(idx,factor,h,c,op,inverse) in enumerate(p['blocks']):
            free=lu_solve(factor,effective[idx]);t=op@free;q=0.;response=h
            if t<lower[i]:q=min(heat[i],(lower[i]-t)/(op@h))
            elif t>upper[i]:q=max(-cool[i],(upper[i]-t)/(op@c));response=c
            power[i]=q;current[idx]=free+response*q
            pinned=(0<q<heat[i]) or (-cool[i]<q<0)
            mode=1 if pinned and q>0 else -1 if pinned else 0
            modes.append(mode)
            derivatives.append(inverse-np.outer(response,op@inverse)/(op@response) if pinned else inverse)
        actual=np.empty_like(old);actual[kept]=current
        actual[inside]=inner_rhs-p['lift']@current
        gains=p['gh']@np.maximum(power,0)+p['gc']@np.minimum(power,0)
        error=float(np.max(abs(p['a']@actual-rhs-gains)))
        if not np.isfinite(error):raise ArithmeticError('Nekonečná iterace hraničních povrchů.')
        if error<=residual_w:return actual,power,iteration,error
        signature=tuple(modes)
        # Semismooth block Newton acceleration solves the SAME surface fixed
        # point; it changes neither capacities nor physical balance equations.
        cache=p['newton_cache']
        if signature not in cache:
            jacobian=np.eye(len(kept))
            for (idx,*_),derivative in zip(p['blocks'],derivatives):jacobian[idx]+=derivative@p['cross'][idx]
            if len(cache)>=16:cache.clear()
            cache[signature]=lu_factor(jacobian)
        correction=lu_solve(cache[signature],current-guess)
        # A repeated piecewise mode can occur across a thermostat switch;
        # retain a bounded damped step instead of silently accepting a cycle.
        if iteration>2 and signature==previous_signature and error>=previous_error:
            guess+=relaxation*(current-guess)
        else:guess+=correction
        previous_signature=signature;previous_error=error
    raise ArithmeticError('Iterace sousedních povrchů nekonvergovala; výsledek se nesmí vydat jako uzavřená tepelná bilance.')
