"""Pinned local EnergyPlus build: unused detached receiver filter and true IDs.

Disjoint convex transmission cells replace exponential overlap enumeration.
No SUNIO files are edited. Public source, exact patch, build flags and all
runtime file hashes are retained. The filter requires an explicit per-child
environment flag and is forbidden for reflections, PV, collectors or daylight.
"""
import hashlib,json,os,subprocess,threading,zipfile
from pathlib import Path
from . import store

ROOT=Path(__file__).resolve().parents[1]
COMMIT='6f2e40d10250a105b49966baa24d843711e61048'
PATCH='REBUILD-context-receivers-7'
LOCK=threading.Lock()
_cache=None


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def folder():return store.DATA/'energyplus-runtime'


def available():
    global _cache
    path=folder()/'runtime.json'
    if not path.is_file():return None
    result=json.loads(path.read_text());base=folder()/'build/Products'
    if result.get('source_commit')!=COMMIT or result.get('patch')!=PATCH:return None
    patch=folder()/'native.patch'
    paths=[path,patch,*[base/n for n in result['files']]]
    fingerprint=tuple((str(p.resolve()),p.stat().st_size,p.stat().st_mtime_ns,p.stat().st_ino) for p in paths)
    if _cache and _cache[0]==fingerprint:return _cache[1]
    if sha(patch)!=result['patch_sha256']:raise ValueError('Native patch hash mismatch')
    if 'energyplus' not in result['files']:raise ValueError('Runtime manifest omits executable')
    for name,digest in result['files'].items():
        p=(base/name).resolve()
        if not p.is_relative_to(base.resolve()) or not p.is_file() or sha(p)!=digest:raise ValueError('Compiled EnergyPlus runtime hash mismatch: '+name)
    _cache=(fingerprint,result)
    return result


def binary():return folder()/'build/Products/energyplus'


def environment(model):
    mode=next(iter(model.get('Building',{}).values()),{}).get('solar_distribution')
    safe=mode=='FullExterior' and not any(k.startswith(('Generator:','SolarCollector:','Daylighting','ShadingProperty:Reflectance')) for k in model)
    return {'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'1' if safe else '0'} if available() else {}


def provenance(executable,model,directory=None):
    """Verify the ACTUAL selected executable; archive its fixed native recipe."""
    manifest=available() if Path(executable).resolve()==binary().resolve() else None
    result=dict(receiver_ids_verified=bool(manifest),environment=environment(model) if manifest else {},manifest=manifest)
    if directory:
        root=Path(directory);(root/'runtime.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
        if manifest:(root/'native.patch').write_bytes((folder()/'native.patch').read_bytes())
    return result


def verify_execution(runtime,model,stdout):
    """Do not silently claim the native filter ran merely because env was set."""
    detached=sum(len(model.get(k,{})) for k in ('Shading:Building:Detailed','Shading:Site:Detailed'))
    expected=bool(detached and runtime.get('manifest') and runtime.get('environment',{}).get('REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS')=='1')
    marker='all thermal casters retained' in stdout
    if expected!=marker:raise ValueError('Native context filter activation differs from the recorded execution recipe.')
    return dict(enabled=marker,all_thermal_casters_retained=True,detached_input_surfaces=detached)


def patch_source(source):
    def original(name):return subprocess.check_output(['git','-C',str(source),'show','HEAD:'+name],text=True)
    name='src/EnergyPlus/SolarShading.cc';old=original(name);new=old.replace('#include <memory>','#include <memory>\n#include <cstdlib>\n#include <string_view>\n#include <iostream>\n#include <limits>',1)
    anchor='    for (GRSNR = 1; GRSNR <= s_surf->TotSurfaces; ++GRSNR) { // Loop through all surfaces (looking for potential receiving surfaces)...'
    assert new.count(anchor)==1
    guard='''    auto const *rebuildFlag = std::getenv("REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS");
    bool rebuildFilter = rebuildFlag && std::string_view(rebuildFlag) == "1" &&
        state.dataHeatBal->SolarDistribution == DataHeatBalance::Shadowing::FullExterior && !s_surf->CalcSolRefl;
    if (rebuildFilter) {
        for (auto const &entry : state.dataInputProcessing->inputProcessor->epJSON.items()) {
            if (entry.value().empty()) continue; // InputProcessor inserts empty object-type maps while reading.
            auto const &key = entry.key();
            if (key.rfind("Generator:", 0) == 0 || key.rfind("SolarCollector:", 0) == 0 ||
                key.rfind("Daylighting", 0) == 0 || key.rfind("ShadingProperty:Reflectance", 0) == 0) rebuildFilter = false;
        }
    }
    int rebuildSkipped = 0;
'''
    new=new.replace(anchor,guard+anchor,1)
    anchor='        ShadowingSurf = s_surf->Surface(GRSNR).IsShadowing;'
    assert new.count(anchor)==1
    new=new.replace(anchor,anchor+'''
        if (rebuildFilter && ShadowingSurf &&
            (s_surf->Surface(GRSNR).Class == DataSurfaces::SurfaceClass::Detached_B ||
             s_surf->Surface(GRSNR).Class == DataSurfaces::SurfaceClass::Detached_F)) {
            ++rebuildSkipped;
            continue; // Receiving flux unused; this surface remains in every thermal caster list.
        }
''',1)
    assert new.count('    GSS.deallocate();')==1
    new=new.replace('    GSS.deallocate();','    if (rebuildSkipped > 0) std::cout << EnergyPlus::format("REBUILD-context-receivers-7: skipped {} unused detached receivers; all thermal casters retained", rebuildSkipped) << std::endl;\n    GSS.deallocate();',1)
    assert new.count('CurrentShadowingSurface = I;')==1 and new.count('CurrentSurfaceBeingShadowed = GSSNR;')==1
    new=new.replace('CurrentShadowingSurface = I;','CurrentShadowingSurface = GSSNR;').replace('CurrentSurfaceBeingShadowed = GSSNR;','CurrentSurfaceBeingShadowed = HTS;')
    anchor='        // Put this into the ShadowComb data structure'
    assert new.count(anchor)==1
    order='        if (rebuildFilter && NGSS > 1) {\n            std::stable_sort(GSS.begin(), GSS.begin() + NGSS, [&](int a, int b) {\n                auto const &sa = s_surf->Surface(a);\n                auto const &sb = s_surf->Surface(b);\n                bool oa = sa.shadowSurfSched == nullptr || sa.shadowSurfSched->getMaxVal(state) == 0.0;\n                bool ob = sb.shadowSurfSched == nullptr || sb.shadowSurfSched->getMaxVal(state) == 0.0;\n                return oa != ob ? oa : sa.Area > sb.Area;\n            });\n        }\n'
    new=new.replace(anchor,order+anchor,1)
    from .native_shadow import patch as partition_patch
    new=partition_patch(new)
    changes={name:(old,new)}
    name='src/EnergyPlus/DataStringGlobals.in.cc';old=original(name);needle='-${CMAKE_VERSION_BUILD}");';assert old.count(needle)==1
    changes[name]=(old,old.replace(needle,'-${CMAKE_VERSION_BUILD}-'+PATCH+'");'))
    # Upstream custom command omits shell quoting; this workspace has spaces
    # and parentheses. VERBATIM affects build arguments, not solver physics.
    name='src/EnergyPlus/CMakeLists.txt';old=original(name)
    needle='  COMMENT "Generating Python API files next to energyplusapi"\n'
    assert old.count(needle)==1
    changes[name]=(old,old.replace(needle,needle+'  VERBATIM\n'))
    changed=subprocess.check_output(['git','-C',str(source),'diff','--name-only'],text=True).splitlines()
    if set(changed)-changes.keys():raise ValueError('Source contains unrelated changes; refusing to overwrite.')
    for name,(old,new) in changes.items():
        p=source/name
        if p.read_text() not in (old,new):raise ValueError('Source patch differs from the recorded implementation: '+name)
        if p.read_text()!=new:p.write_text(new)
    return subprocess.check_output(['git','-C',str(source),'diff','--no-ext-diff'],text=True)


def build(job=None):
    from .solver_runner import run
    with LOCK:
        existing=available()
        if existing:
            if job:job.update(status='complete',progress='Ověřené výpočetní jádro už je připravené',result=existing);store.put_job(job)
            return existing
        out=folder();out.mkdir(parents=True,exist_ok=True);source=store.DATA/'energyplus-source'
        def stage(name,args,max_seconds=7200):
            result=run(args,out/'logs'/name,job,stage='EnergyPlus build · '+name,max_seconds=max_seconds,idle_seconds=600)
            if result['returncode']:raise ValueError('EnergyPlus build failed at '+name+': '+result['stdout'][-5000:])
        if job:job.update(status='running',progress='Kontrola připnutých zdrojů EnergyPlus 26.1');store.put_job(job)
        try:
            if not source.exists():stage('source',['git','clone','--branch','v26.1.0','--depth','1','https://github.com/NatLabRockies/EnergyPlus.git',str(source)])
            actual=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
            if actual!=COMMIT:raise ValueError('Official EnergyPlus source does not match pinned commit.')
            patch=patch_source(source);(out/'native.patch').write_text(patch)
            cmake=ROOT/'.venv/bin/cmake';ninja=ROOT/'.venv/bin/ninja'
            if not cmake.is_file() or not ninja.is_file():stage('tools',[str(ROOT/'.venv/bin/python'),'-m','pip','install','-r',str(ROOT/'requirements-build.txt')])
            args=[str(cmake),'-S',str(source),'-B',str(out/'build'),'-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_OSX_DEPLOYMENT_TARGET=14.0','-DCMAKE_OSX_ARCHITECTURES=arm64','-DOPENGL_REQUIRED=OFF','-DBUILD_TESTING=OFF','-DBUILD_FORTRAN=OFF','-DDOCUMENTATION_BUILD=DoNotBuild','-DENABLE_INSTALL_REMOTE=OFF','-DLINK_WITH_PYTHON=OFF','-DCMAKE_MAKE_PROGRAM='+str(ninja),'-DPython_EXECUTABLE='+str(ROOT/'.venv/bin/python')]
            stage('configure',args,600)
            stage('compile',[str(cmake),'--build',str(out/'build'),'--target','energyplus','--parallel','4'])
            native=binary();version=subprocess.check_output([str(native),'--version'],text=True,timeout=20).strip()
            if PATCH not in version:raise ValueError('Native version does not identify the RE:BUILD patch.')
            base=native.parent;files={}
            for p in sorted(base.rglob('*')):
                if p.is_file() and (p.name=='energyplus' or p.name in ('Energy+.idd','Energy+.schema.epJSON') or p.suffix=='.dylib'):files[str(p.relative_to(base))]=sha(p)
            result=dict(source_url='https://github.com/NatLabRockies/EnergyPlus',source_commit=COMMIT,patch=PATCH,patch_sha256=sha(out/'native.patch'),solver=version,
                receiver_ids_verified=True,filter_environment='REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS',files=files,build_command=args,
                filter_scope='Detached receiving flux only; all thermal casting lists retained. Disabled for reflections, PV/generators, collectors and daylighting.',
                shadow_integration='Disjoint convex cells with products of all native transmittances. Original casting geometry retained; native homogeneous output grid; machine epsilon duplicate cleanup.')
            temp=out/'runtime.json.tmp';temp.write_text(json.dumps(result,ensure_ascii=False,indent=2));temp.replace(out/'runtime.json')
            with zipfile.ZipFile(out/'runtime.zip','w',zipfile.ZIP_DEFLATED) as z:
                for name in files:z.write(base/name,'Products/'+name)
                z.write(out/'native.patch','native.patch');z.write(out/'runtime.json','runtime.json')
            if job:job.update(status='complete',progress='Auditovatelné výpočetní jádro připravené',result=result);store.put_job(job)
            return result
        except Exception as exc:
            from .solver_runner import SolverCancelled
            if job:job.update(status='cancelled' if isinstance(exc,SolverCancelled) else 'failed',progress='Sestavení přerušeno',error=str(exc));store.put_job(job)
            raise


if __name__=='__main__':print(json.dumps(build(),ensure_ascii=False))
