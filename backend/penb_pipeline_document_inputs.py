"""Reporting ports from the exact pre-allocation service inputs, not totals.

This is not a new energy calculation: water volume, air flow and lighting are
the same vectors already consumed by the coupled service calculator.
"""
from copy import deepcopy
import hashlib,json,math
from numbers import Real

VERSION='current-service-document-operands-v1'
FIELDS=('mechanical_flow_m3_h','dhw_l','lighting_kwh')


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _zones(services):
    result={}
    for zid,meta in services['zones'].items():
        result[zid]={key:deepcopy(meta[key]) for key in FIELDS}
        if 'outdoor_flow_m3_h' in meta:result[zid]['outdoor_flow_m3_h']=deepcopy(meta['outdoor_flow_m3_h'])
        for key,values in result[zid].items():
            if not isinstance(values,list) or len(values)!=8760 or any(isinstance(v,bool) or not isinstance(v,Real) or not math.isfinite(v) or v<0 for v in values):
                raise ValueError('Neúplná nebo neplatná zdrojová řada pro dokument '+zid+'.'+key)
    return result


def build(compiled,configuration):
    original=deepcopy(compiled['services'])
    zones=_zones(original)
    if set(zones)!={z.id for z in compiled['actual'].zones} or set(zones)!=set(configuration.zones):raise ValueError('Dokumentové služby neodpovídají aktuálním zónám.')
    compiled['pipeline_document_original_services']=original
    return dict(version=VERSION,configuration_sha256=digest(configuration.model_dump(mode='json')),
        services_input_sha256=digest(original),zones=zones,payload_sha256=digest(zones),
        hot_water=dict(enabled=configuration.hot_water.enabled,hot_c=configuration.hot_water.hot_c,cold_c=configuration.hot_water.cold_c))


def verify(compiled,configuration,port):
    """Independent caller-supplied hashes cannot authenticate forged values."""
    reasons=[]
    try:
        original=compiled['pipeline_document_original_services'];current=compiled['services']
        # The existing orchestrator changes these two reporting-only fields
        # after the thermal solve; all other original service operands stay.
        def without_applied_gain_report(value):
            row=deepcopy(value)
            for z in row['zones'].values():
                z.pop('hourly_gain_sources_w',None);z.pop('gain_sources_stage',None)
            return row
        if without_applied_gain_report(original)!=without_applied_gain_report(current):
            raise ValueError('Výpočtové služby se od původního zdrojového zadání změnily.')
        zones=_zones(current)
        if set(zones)!={z.id for z in compiled['actual'].zones} or set(zones)!=set(configuration.zones):
            raise ValueError('Dokumentové služby neodpovídají aktuálním zónám.')
        expected=dict(version=VERSION,configuration_sha256=digest(configuration.model_dump(mode='json')),
            services_input_sha256=digest(original),zones=zones,payload_sha256=digest(zones),
            hot_water=dict(enabled=configuration.hot_water.enabled,hot_c=configuration.hot_water.hot_c,cold_c=configuration.hot_water.cold_c))
        if port!=expected:raise ValueError('Dokumentové operandové řady neodpovídají skutečně použitým službám.')
    except (ValueError,KeyError,TypeError) as error:reasons.append(str(error))
    return dict(verified=not reasons,reasons=reasons,energy_calculation_changed=False,method_acceptance=False)
