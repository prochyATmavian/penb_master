"""Explicit one-way sensible-air network, ISO 52016 Annex D.2/D.4.

Outdoor makeup and exhaust are supplied, not invented from pressure guesses.
The existing balanced background ventilation is separate. Directed cycles or
bidirectional doors require resolving thermal zoning before this method.
"""
import math
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis


class Transfer(Model):
    id: str = Field(min_length=1,max_length=100)
    source_zone: str = Field(min_length=1,max_length=100)
    target_zone: str = Field(min_length=1,max_length=100)
    flow_m3_h: float = Field(gt=0,le=1e6)


class DirectedNetwork(Model):
    method: Literal['iso52016_one_way_airflow']
    source_basis: Basis
    air_capacity_wh_m3k: float = Field(gt=0,le=1)
    transfers: list[Transfer] = Field(min_length=1,max_length=100)
    outdoor_supply_m3_h: dict[str,float] = Field(min_length=1,max_length=20)
    outdoor_exhaust_m3_h: dict[str,float] = Field(min_length=1,max_length=20)

    @model_validator(mode='after')
    def values(self):
        if len({x.id for x in self.transfers})!=len(self.transfers):raise ValueError('Přenosy vzduchu mají duplicitní ID.')
        values=[*self.outdoor_supply_m3_h.values(),*self.outdoor_exhaust_m3_h.values()]
        if any(not math.isfinite(v) or v<0 or v>1e6 for v in values):raise ValueError('Venkovní průtoky musí být konečné a nezáporné.')
        self.audit(set(self.outdoor_supply_m3_h))
        return self

    def audit(self,zone_ids):
        ids=set(zone_ids)
        if set(self.outdoor_supply_m3_h)!=ids or set(self.outdoor_exhaust_m3_h)!=ids:
            raise ValueError('Přívod a odvod jednosměrné sítě musí výslovně pokrýt všechny tepelné zóny.')
        incoming=dict(self.outdoor_supply_m3_h);outgoing=dict(self.outdoor_exhaust_m3_h)
        degree=dict.fromkeys(ids,0);children={z:[] for z in ids}
        for link in self.transfers:
            a,b=link.source_zone,link.target_zone
            if a==b or a not in ids or b not in ids:raise ValueError('Jednosměrný přenos musí spojovat dvě různé existující zóny.')
            incoming[b]+=link.flow_m3_h;outgoing[a]+=link.flow_m3_h
            degree[b]+=1;children[a].append(b)
        pending=sorted(z for z in ids if degree[z]==0);order=[]
        while pending:
            z=pending.pop(0);order.append(z)
            for child in children[z]:
                degree[child]-=1
                if degree[child]==0:pending.append(child)
        if len(order)!=len(ids):raise ValueError('Cyklické či obousměrné proudění není jednosměrná metoda D.2; je třeba vyřešit sloučení zón nebo zvolit jiný doložený postup.')
        errors={z:incoming[z]-outgoing[z] for z in ids}
        if max(abs(v) for v in errors.values())>1e-8:
            raise ValueError('Vzduchová bilance zón není uzavřená; doložte skutečný venkovní přívod a odvod místo domyšleného doplnění.')
        return dict(method=self.method,zone_order=order,maximum_volume_balance_error_m3_h=max(abs(v) for v in errors.values()),
            background_balanced_ventilation_is_additional=True,source_basis=self.source_basis.model_dump(mode='json'),
            current_hour_donor_temperature=True,source_locator='ISO 52016-1:2017 Annex D.2 item 1 and D.4; supplied physical airflows, no defaults',
            whole_annex_d_verified=False)
