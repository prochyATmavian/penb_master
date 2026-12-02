"""Native convex-cell transmission partition; avoids inclusion/exclusion growth.

Coordinates remain in EnergyPlus homogeneous units. Intersections use long
 double, rounded once at native output. No source facet or schedule is removed.
"""
CPP=r'''
namespace RebuildShadow {
struct Point { long double x, y; };
using Poly = std::vector<Point>;
struct Region { Poly p; double t; };
long double area(Poly const &p) {
    long double a=0;
    for (size_t i=0;i<p.size();++i) { auto q=p[(i+1)%p.size()];a+=p[i].x*q.y-q.x*p[i].y; }
    return a/2;
}
Poly clean(Poly p) {
    Poly out;
    auto close=[](Point a,Point b) {
        auto scale=std::max({1.0L,std::abs(a.x),std::abs(a.y),std::abs(b.x),std::abs(b.y)});
        auto tol=32*std::numeric_limits<long double>::epsilon()*scale;
        return std::abs(a.x-b.x)<=tol && std::abs(a.y-b.y)<=tol;
    };
    for(auto q:p) if(out.empty() || !close(q,out.back())) out.push_back(q);
    if(out.size()>1 && close(out[0],out.back()))out.pop_back();
    if(out.size()<3 || area(out)==0)return {};
    if(area(out)<0)std::reverse(out.begin(),out.end());
    return out;
}
std::pair<Poly,Poly> split(Poly const &p,Point a,Point b) {
    Poly in,out;if(p.empty())return {in,out};
    auto side=[&](Point q){return (b.x-a.x)*(q.y-a.y)-(b.y-a.y)*(q.x-a.x);};
    Point prev=p.back();auto sp=side(prev);
    for(auto q:p) {
        auto sq=side(q);
        if((sp<0 && sq>0)||(sp>0 && sq<0)) {
            long double f=sp/(sp-sq);Point z{prev.x+f*(q.x-prev.x),prev.y+f*(q.y-prev.y)};
            in.push_back(z);out.push_back(z);
        }
        if(sq>=0)in.push_back(q);
        if(sq<=0)out.push_back(q);
        prev=q;sp=sq;
    }
    return {clean(std::move(in)),clean(std::move(out))};
}
bool disjoint(Poly const &a,Poly const &b) {
    auto bounds=[](Poly const &p) {
        std::array<long double,4> r{p[0].x,p[0].y,p[0].x,p[0].y};
        for(auto q:p){r[0]=std::min(r[0],q.x);r[1]=std::min(r[1],q.y);r[2]=std::max(r[2],q.x);r[3]=std::max(r[3],q.y);}return r;
    };
    auto x=bounds(a),y=bounds(b);return x[2]<=y[0]||y[2]<=x[0]||x[3]<=y[1]||y[3]<=x[1];
}
void apply(std::vector<Region> &regions,Poly const &shadow,double t) {
    std::vector<Region> next;next.reserve(regions.size()+8);
    for(auto &r:regions) {
        if(r.t==0 || disjoint(r.p,shadow)) {next.push_back(std::move(r));continue;}
        Poly rest=std::move(r.p);
        for(size_t i=0;i<shadow.size() && !rest.empty();++i) {
            auto pair=split(rest,shadow[i],shadow[(i+1)%shadow.size()]);
            if(!pair.second.empty())next.push_back({std::move(pair.second),r.t});
            rest=std::move(pair.first);
        }
        if(!rest.empty())next.push_back({std::move(rest),r.t*t});
    }
    regions=std::move(next);
}
}
'''


def patch(source):
    anchor='void SHDGSS(EnergyPlusData &state,'
    assert source.count(anchor)==1
    source=source.replace(anchor,CPP+'\n'+anchor,1)
    anchor='    MainOverlapStatus = NoOverlap; // Set to ensure that the value from the last surface is not saved'
    assert source.count(anchor)==1
    init=r'''    auto readRebuildPolygon = [&](int index) {
        RebuildShadow::Poly p;
        for(int k=1;k<=state.dataSolarShading->HCNV(index);++k)
            p.push_back({static_cast<long double>(state.dataSolarShading->HCX(index,k)),static_cast<long double>(state.dataSolarShading->HCY(index,k))});
        return RebuildShadow::clean(std::move(p));
    };
    auto rebuildFlag = std::getenv("REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS");
    bool rebuildPartition = rebuildFlag && std::string_view(rebuildFlag)=="1";
    std::vector<RebuildShadow::Region> rebuildRegions;
    if(rebuildPartition)rebuildRegions.push_back({readRebuildPolygon(1),1.0});
'''
    source=source.replace(anchor,init+anchor,1)
    anchor='                // Determine overlaps with previous shadows.'
    assert source.count(anchor)==1
    source=source.replace(anchor,r'''                if(rebuildPartition) {
                    auto polygon=readRebuildPolygon(NS3);
                    if(!polygon.empty())RebuildShadow::apply(rebuildRegions,polygon,SchValue);
                    ExitLoopStatus=-1;
                    continue; // Disjoint cells represent exact products of all transmissions.
                }
'''+anchor,1)
    anchor='        // Compute sunlit area of surface (excluding effects of subsurfs).'
    assert source.count(anchor)==1
    emit=r'''        if(rebuildPartition && ExitLoopStatus!=FirstSurfWithinSecond && ExitLoopStatus!=TooManyFigures && ExitLoopStatus!=TooManyVertices) {
            state.dataSolarShading->LOCHCA=state.dataSolarShading->FGSSHC-1;
            Real64 sunlit=state.dataSolarShading->HCAREA(1);
            auto emit=[&](RebuildShadow::Poly const &p,double transmission) {
                int index=++state.dataSolarShading->LOCHCA;
                if(index>state.dataSolarShading->MaxHCS)ShowFatalError(state,"REBUILD: disjoint shadow partition exceeds native figure capacity");
                int n=static_cast<int>(p.size());
                for(int k=1;k<=n;++k) {
                    // Clockwise rings, matching native homogeneous polygons.
                    auto q=p[n-k];
                    state.dataSolarShading->HCX(index,k)=std::llround(q.x);
                    state.dataSolarShading->HCY(index,k)=std::llround(q.y);
                }
                HTRANS0(state,index,n);
                state.dataSolarShading->HCAREA(index)=-std::abs(state.dataSolarShading->HCAREA(index));
                state.dataSolarShading->HCT(index)=transmission;
                sunlit+=state.dataSolarShading->HCAREA(index)*(1.0-transmission);
            };
            for(auto const &region:rebuildRegions) {
                if(region.t==1.0)continue;
                if(static_cast<int>(region.p.size())<=state.dataSolarShading->MaxHCV)emit(region.p,region.t);
                else for(size_t k=1;k+1<region.p.size();++k)emit({region.p[0],region.p[k],region.p[k+1]},region.t);
            }
            state.dataSolarShading->SurfSunlitArea(HTS)=std::clamp(sunlit,0.0,state.dataSolarShading->HCAREA(1));
            state.dataSolarShading->NGSSHC=state.dataSolarShading->LOCHCA-state.dataSolarShading->FGSSHC+1;
            return;
        }
'''
    return source.replace(anchor,emit+anchor,1)
