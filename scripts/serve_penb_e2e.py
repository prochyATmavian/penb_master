"""Serve a PENB acceptance sandbox without opening the user's database."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,required=True)
    p.add_argument('--port',type=int,required=True)
    a=p.parse_args()
    data=a.data.resolve()
    if not data.is_relative_to(ROOT/'artifacts') or data==ROOT/'data':
        raise ValueError('E2E smí používat pouze samostatnou testovací databázi v artifacts.')
    from backend import store
    store.DATA=data
    import uvicorn
    uvicorn.run('backend.app:app',host='127.0.0.1',port=a.port,access_log=False)
