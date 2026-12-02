"""Read-only projections used to inspect source-derived building planes."""
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
from sys import path
path.insert(0,str(ROOT))
from backend import store

def load(path):
    with path.open() as f:
        for line in f:
            if line.strip()=='end_header':break
        return np.array([[float(v) for v in line.split()[:3]] for line in f if line.strip()])

doc=store.get('9fa36967-7b2d-4117-98fa-a312f713ad73')
fig,axs=plt.subplots(2,3,figsize=(15,9))
for row,role in enumerate(['interior','reconstructed-exterior']):
    a=next(e for e in doc.evidence if e.get('benchmark_role')==role)
    p=load(store.DATA/'evidence'/doc.id/a['id']/a['filename'])
    low,high=np.quantile(p,[.01,.99],axis=0)
    p=p[np.all((p>low-.2)&(p<high+.2),axis=1)]
    print(role,len(p),np.quantile(p,[.001,.01,.5,.99,.999],axis=0))
    for col,(i,j) in enumerate([(0,1),(0,2),(1,2)]):
        axs[row,col].hist2d(p[:,i],p[:,j],bins=160,cmap='magma',norm=matplotlib.colors.LogNorm())
        axs[row,col].set(xlabel='XYZ'[i],ylabel='XYZ'[j],title=role);axs[row,col].set_aspect('equal')
fig.tight_layout();fig.savefig(ROOT/'artifacts/graham-projections.png',dpi=140)
