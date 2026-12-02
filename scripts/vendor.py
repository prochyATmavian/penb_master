"""Copy pinned browser distributions. No CDN or frontend server required."""
from pathlib import Path
import shutil

root=Path(__file__).resolve().parents[1]
modules=root/'node_modules'
if not modules.is_dir():
    raise SystemExit('Nejprve spusťte npm install --ignore-scripts.')
target=root/'web/vendor'; target.mkdir(parents=True,exist_ok=True)
shutil.copy2(modules/'vue/dist/vue.esm-browser.prod.js',target/'vue.js')
shutil.copy2(modules/'vue/LICENSE',target/'VUE-LICENSE')
for relative in ['build/three.core.js','build/three.module.js','LICENSE','examples/jsm/controls/OrbitControls.js','examples/jsm/loaders/GLTFLoader.js','examples/jsm/loaders/OBJLoader.js','examples/jsm/loaders/PLYLoader.js','examples/jsm/utils/BufferGeometryUtils.js','examples/jsm/utils/SkeletonUtils.js']:
    output=target/'three'/relative.replace('build/','').replace('examples/jsm/','addons/')
    output.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(modules/'three'/relative,output)
print('Lokální Vue a Three.js připraveny v web/vendor.')
