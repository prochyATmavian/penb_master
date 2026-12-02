"""Cross-check the actual native partition against independent GEOS overlays."""
import json,subprocess,shutil
import numpy as np
import pytest
from shapely.geometry import Polygon,box
from backend.native_shadow import CPP


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    compiler=shutil.which('c++')
    if not compiler:pytest.skip('C++ toolchain needed')
    root=tmp_path_factory.mktemp('native-partition');source=root/'test.cc';binary=root/'test'
    main=r'''
#include <algorithm>
#include <array>
#include <cmath>
#include <vector>
#include <iostream>
#include <iomanip>
#include <limits>
'''+CPP+r'''
int main(){
 int count;std::cin>>count;
 std::vector<RebuildShadow::Region> regions{{{{0,0},{10,0},{10,10},{0,10}},1.0}};
 for(int i=0;i<count;++i){int n;double t;std::cin>>n>>t;RebuildShadow::Poly p;for(int k=0;k<n;++k){long double x,y;std::cin>>x>>y;p.push_back({x,y});}RebuildShadow::apply(regions,RebuildShadow::clean(p),t);}
 std::cout<<std::setprecision(17)<<"[";bool first=true;
 for(auto const&r:regions){if(!first)std::cout<<",";first=false;std::cout<<"["<<r.t<<",[";bool vertex=true;for(auto p:r.p){if(!vertex)std::cout<<",";vertex=false;std::cout<<"["<<p.x<<","<<p.y<<"]";}std::cout<<"]]";}
 std::cout<<"]";
}
'''
    source.write_text(main);subprocess.run([compiler,'-std=c++20','-O2',str(source),'-o',str(binary)],check=True,capture_output=True)
    return binary


def check(native,shadows):
    lines=[str(len(shadows))]
    for p,t in shadows:
        xy=list(p.exterior.coords)[:-1];lines.append(f'{len(xy)} {t} '+' '.join(f'{x:.15g} {y:.15g}' for x,y in xy))
    output=json.loads(subprocess.check_output([str(native)],input='\n'.join(lines),text=True))
    # Independent GEOS intersection/difference, without shared native clipping.
    reference=[(box(0,0,10,10),1.)]
    for p,t in shadows:
        following=[]
        for r,rt in reference:
            for g,gt in [(r.difference(p),rt),(r.intersection(p),rt*t)]:
                if g.area:following.append((g,gt))
        reference=following
    actual=[(Polygon(p),t) for t,p in output];from shapely.ops import unary_union
    union=unary_union([p for p,t in actual]);assert union.symmetric_difference(box(0,0,10,10)).area<1e-10
    assert abs(sum(p.area for p,t in actual)-100)<1e-10  # no double counting
    for p,t in actual:
        for r,rt in reference:
            if p.intersection(r).area>1e-9:assert t==pytest.approx(rt,abs=1e-14)
    assert sum(p.area*t for p,t in actual)==pytest.approx(sum(p.area*t for p,t in reference),abs=1e-10)
    return actual


@pytest.mark.parametrize('seed',range(12))
def test_native_weighted_shadow_cells_match_independent_geometry(native,seed):
    rng=np.random.default_rng(seed);shadows=[]
    for _ in range(9):
        points=rng.uniform(-2,12,size=(3,2));poly=Polygon(points).convex_hull
        shadows.append((poly,float(rng.choice([0,.15,.7,1]))))
    check(native,shadows)


def test_many_identical_seasonal_layers_do_not_grow_exponentially(native):
    layers=[(box(1,1,9,9),.7)]*100
    cells=check(native,layers)
    assert len(cells)<10
    assert any(t==pytest.approx(.7**100,rel=1e-12,abs=1e-30) for p,t in cells)
