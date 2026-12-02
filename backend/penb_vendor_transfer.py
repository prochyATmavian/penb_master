"""Bounded vendor-documentation proxy for missing ISO 13789 review.

Authored equations from Energie 2026.11 help 107 and 111, not a complete
implementation of ISO 13789. Does not infer seasonal ground adjustment or
replace any reviewed hourly ISO 52016 / ISO 13370 equation.
"""
import math
from pydantic import Field
from .models import Model
from .penb_normative import Basis

VERSION = 'energie2026-documented-transfer-proxy-1'


class Network(Model):
    source_basis: Basis
    outdoor_conductance_w_k: float = Field(ge=0, le=1e9)
    ground_conductance_w_k: float = Field(ge=0, le=1e9)
    indoor_buffer_conductance_w_k: float = Field(ge=0, le=1e9)
    buffer_outdoor_conductance_w_k: float = Field(ge=0, le=1e9)


def contract():
    return dict(version=VERSION, status='working_vendor_documentation_proxy',
        evidence='Energie2026.11-help:107,111; bundled manual pp27–28',
        pending_standard='ČSN EN ISO 13789:2019 / ISO 13789:2017',
        equations=dict(reduction_b='Hue / (Hiu + Hue)', buffer_conductance='Hiu * b',
                       total_transmission='Hd + Hg + Hu'),
        standard_review_status='active_method_review_required', development_blocking=False,
        complete_standard_implemented=False, normative_acceptance=False, can_issue=False,
        input_schema=Network.model_json_schema(),
        limitations=['Hiu and Hue are explicit conductances with their own evidence; no default b.',
                    'No derivation of seasonal adjusted ground coupling, effective floor resistance or virtual boundary.',
                    'No gains, dynamic buffer temperature, national choices or whole-building norm acceptance.'])


def calculate(network):
    c = Network.model_validate(network)
    hd, hg, hiu, hue = (c.outdoor_conductance_w_k, c.ground_conductance_w_k,
                        c.indoor_buffer_conductance_w_k, c.buffer_outdoor_conductance_w_k)
    if any(not math.isfinite(v) for v in [hd, hg, hiu, hue]):
        raise ValueError('Měrné tepelné toky musí být konečné.')
    if hiu + hue == 0:
        raise ValueError('Bez vazby nevytápěného prostoru nelze určit činitel b; zadejte skutečné vazby.')
    b = hue / (hiu + hue)
    hu = hiu * b
    return dict(version=VERSION, method_status='working_vendor_documentation_proxy',
        reduction_b=b, buffer_conductance_w_k=hu, total_transmission_w_k=math.fsum([hd, hg, hu]),
        source_basis=c.source_basis.model_dump(mode='json'),
        standard_verification='TODO', development_blocking=False,
        normative_acceptance=False, can_issue=False)
