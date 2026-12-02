"""Real selected PV allocation over the physical residual of the CHP source."""
from copy import deepcopy
from types import SimpleNamespace
import math
import pytest

from backend import penb_active_chp_bridge as bridge,penb_pv_accounting,penb_iso52000
from backend.penb_normative import CZ_NREN
from test_penb_chp_annual import native,vector
from test_penb_chp_national import source,policy
from test_penb_chp import BASIS


def prepare(native,**kwargs):
    _,before,profile,args=source(native,return_profile=True,**kwargs)
    active=SimpleNamespace(chp={'actual':profile},chp_national={'actual':policy()})
    ctx=bridge.prepare(active,'actual',native[0],native[1],native[2],args['generator_heat_by_service'],before,args['non_epb_load_kwh'])
    return ctx


def PV_result(ctx,production):
    raw=ctx['pv_input_ledger']
    request=penb_pv_accounting.Request(method=penb_pv_accounting.METHOD,source_basis=BASIS,
        epb_electricity_kwh=raw['electricity'],non_epb_electricity_kwh=ctx['residual_nonEPB_load_kwh'],
        pv_net_production_kwh=vector(production),other_carriers_kwh={k:v for k,v in raw.items() if k not in {'electricity','onsite_solar'}})
    answer=penb_pv_accounting.calculate(request)
    # Current PV component performs actual allocation; the following forms
    # its ordinary generic result shape for testing the composition boundary.
    output=deepcopy(raw)
    output['electricity']=answer['service_grid_kwh'];output['onsite_solar']=answer['service_pv_kwh']
    weighted=penb_iso52000.weighted_ledger(output,{k:CZ_NREN[k] for k in output})
    delivery=[math.fsum(output[k][u][i] for k in output for u in bridge.ORDER) for i in range(8760)]
    P=weighted['series']['weighted_net_kwh']
    partial=dict(annual_delivered_kwh=math.fsum(delivery),annual_nonrenewable_primary_kwh=float(sum(P)),
        annual_primary_before_export_kwh=float(sum(P)),export_credit_kwh=0.,
        hourly=[dict(hour_of_year=i+1,delivered_kwh=delivery[i],nonrenewable_primary_kwh=float(P[i]),
            export_kwh=answer['series']['grid_export_kwh'][i]) for i in range(8760)],
        iso52000_accounting_audit={'method':penb_pv_accounting.METHOD})
    return partial,output


def test_real_PV_chain_is_evaluated_on_CHP_residual_not_original_demand(native):
    ctx=prepare(native);base=ctx['national']
    assert sum(ctx['pv_input_ledger']['electricity']['lighting'])==pytest.approx(.2)
    partial,after=PV_result(ctx,.1)
    r=bridge.finalize(partial,ctx,ctx['pv_input_ledger'],after)
    assert r['annual_delivered_kwh']==pytest.approx(8.55)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(7.46)
    assert r['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(7.25)
    assert r['carrier_end_uses_kwh']['electricity']['lighting']==pytest.approx(1.2)
    assert r['carrier_end_uses_kwh']['onsite_solar']['lighting']==pytest.approx(.1)
    assert r['end_uses']['lighting']==pytest.approx(1.3)
    assert r['CHP_PV_composition']['CHP_fuel_is_not_onsite_solar']
    assert r['CHP_PV_composition']['electric_primary_pool_reallocated_by_common_ISO_E12']
    assert r['monthly'][0]['delivered_kwh']==pytest.approx(8.55)
    assert sum(m['nonrenewable_primary_kwh'] for m in r['monthly'])==pytest.approx(r['annual_nonrenewable_primary_kwh'])
    assert sum(h['delivered_kwh'] for h in r['hourly'])==pytest.approx(r['annual_delivered_kwh'])


def test_zero_PV_preserves_complete_national_baseline(native):
    ctx=prepare(native);partial,after=PV_result(ctx,0.)
    r=bridge.finalize(partial,ctx,ctx['pv_input_ledger'],after)
    assert r['annual_delivered_kwh']==pytest.approx(ctx['national']['annual_delivered_kwh'])
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(ctx['national']['annual_nonrenewable_primary_kwh'])
    assert r['end_uses']==pytest.approx(ctx['national']['end_uses'])


def test_CHP_export_is_separate_from_PV_and_not_absorbed_as_PV_storage(native):
    ctx=prepare(native,load=.5);partial,after=PV_result(ctx,.2)
    r=bridge.finalize(partial,ctx,ctx['pv_input_ledger'],after)
    assert ctx['physical']['series']['physical_grid_export_kwh'][0]==pytest.approx(.6)
    assert partial['hourly'][0]['export_kwh']==pytest.approx(.2)
    assert r['hourly'][0]['CHP_physical_grid_export_kwh']==pytest.approx(.6)
    assert r['hourly'][0]['total_physical_grid_export_kwh']==pytest.approx(.8)
    assert r['hourly'][0]['export_kwh']==pytest.approx(.2) # original PV-specific port retained
    assert r['CHP_PV_composition']['source_order']=='CHP_NET_before_PV_then_PV_only_battery'


def test_common_E12_mix_not_physical_end_use_priority_after_PV(native):
    _,before,p,args=source(native,load=0.,return_profile=True)
    args['electrical_load_by_service']['lighting'][0]=.5
    args['electrical_load_by_service']['cooling'][0]=.8
    for u,values in args['electrical_load_by_service'].items():before['electricity'][u]=values
    active=SimpleNamespace(chp={'actual':p},chp_national={'actual':policy()})
    ctx=bridge.prepare(active,'actual',native[0],native[1],native[2],args['generator_heat_by_service'],before,args['non_epb_load_kwh'])
    # Source priority covers lighting, leaves only cooling on the grid. A
    # naive per-cell PV delta would make the cooling StepA cost negative.
    partial,after=PV_result(ctx,.2)
    r=bridge.finalize(partial,ctx,ctx['pv_input_ledger'],after)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(7.25)
    assert all(v>=0 for row in r['primary_carrier_end_uses_kwh'].values() for v in row.values())
    assert r['primary_carrier_end_uses_kwh']['electricity']['cooling']==pytest.approx(0.)
    assert r['primary_carrier_end_uses_kwh']['electricity']['lighting']==pytest.approx(0.)


@pytest.mark.parametrize('change',['context','input','fuel_after','clock','partial_DEL','partial_PE','nan_output'])
def test_composition_source_and_energy_guards(native,change):
    ctx=prepare(native);partial,after=PV_result(ctx,.1);before=deepcopy(ctx['pv_input_ledger'])
    if change=='context':ctx['physical']['annual']['fuel_input_lhv_kwh']+=1.
    elif change=='input':before['electricity']['lighting'][0]+=.1
    elif change=='fuel_after':after['gas']['heating'][0]+=.1
    elif change=='clock':partial['hourly'][0]['hour_of_year']=2
    elif change=='partial_DEL':partial['hourly'][0]['delivered_kwh']+=1.
    elif change=='partial_PE':partial['annual_nonrenewable_primary_kwh']+=1.
    else:after['electricity']['lighting'][0]=float('nan')
    with pytest.raises(ValueError):bridge.finalize(partial,ctx,before,after)


def test_absent_CHP_path_remains_identity():
    partial={'untouched':'existing supported PV result'}
    assert bridge.prepare(None,'actual',None,None,None,None,None,None) is None
    assert bridge.finalize(partial,None,None,None) is partial
