"""Explicit synthetic calculations only; never production defaults or real assets."""
from backend.penb_assessment_models import Assessment, Construction, ZoneUse
from backend.geometry import thermal_rooms


def candidate(doc):
    return Assessment(address='SYNTHETIC TEST BUILDING',
        constructions={key:Construction(u_w_m2k=u,capacity_j_m2k=cap) for key,u,cap in [
            ('wall',.8,180000),('roof',.3,35000),('floor',.5,150000),('window',1.1,0),
            ('door',1.4,20000),('internal',2,100000),('attic-ceiling',.6,15000)]},
        zones={r.id:ZoneUse(profile_id='Obyt2',residential=True,heating_enabled=r.thermal_role=='conditioned') for r in thermal_rooms(doc)},
        reference_un20=dict(wall=.30,roof=.24,floor=.45,window=1.5,door=1.7,internal=1.3,**{'attic-ceiling':.6}),
        reference_values_basis='SYNTHETIC 2025 arithmetic fixture; not a verified norm table.',
        source_notes=['SYNTHETIC research scenario with explicit test assumptions.'])
