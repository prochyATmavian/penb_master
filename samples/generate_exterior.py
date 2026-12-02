"""A synthetic exterior fixture for testing asset loading and control points."""
import json
import math
from pathlib import Path

angle=.2;scale=1.1
target=[[0,0,0],[10,0,0],[10,7,0],[0,7,0],[0,0,2.7],[10,0,2.7],[10,7,2.7],[0,7,2.7]]
source=[[scale*(math.cos(angle)*x-math.sin(angle)*y)+2,scale*(math.sin(angle)*x+math.cos(angle)*y)-1,scale*z+.2] for x,y,z in target]
text='# SYNTHETIC DEMO. Not a scan or photogrammetry result. XYZ Z-up.\n'
text+='\n'.join('v '+' '.join(f'{v:.8f}' for v in p) for p in source)+'\n'
text+='\n'.join(['f 4 3 2 1','f 5 6 7 8','f 1 2 6 5','f 2 3 7 6','f 3 4 8 7','f 4 1 5 8'])+'\n'
root=Path(__file__).parent
(root/'synthetic-demo-exterior.obj').write_text(text)
(root/'demo-control-points.json').write_text(json.dumps({'note':'Synthetic correspondence fixture; XYZ Z-up in metres','source':source[:4],'target':target[:4]},indent=2))
print('Synthetic exterior and control-point fixtures ready.')
