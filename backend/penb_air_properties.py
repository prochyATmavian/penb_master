"""Explicit site air properties for the ISO 52016 thermal heat balance.

The altitude is a documented building-site input, never a weather-station
proxy. This /288 convention does not modify the separate EN 16798 pressure
network or convert supplied volumetric airflows a second time.
"""
from typing import Literal

from pydantic import Field

from .models import Model
from .penb_normative import Basis


METHOD = 'ISO52016-1:2017-table20-altitude'
LEGACY_AIR_CAPACITY_WH_M3K = .3364511111111111
SOURCE_LOCATOR = 'CSN EN ISO52016-1:2019 (CAS508210), clause6.3.6 Table20 p56 footnote b; ISO52016-1:2017'
SOURCE_REVIEW = 'artifacts/penb-seasonal-completion-2026-10-25/thermal/primary-national-air-review-2026-10-25.json'


class SiteAirProperties(Model):
    method: Literal['ISO52016-1:2017-table20-altitude']
    altitude_m: float = Field(strict=True,ge=-500,le=9000,
        description='Documented building-site elevation. -500..9000m is an implementation bound, not a normative limit. Never substitute weather-station elevation.')
    source_basis: Basis


def calculate(value: SiteAirProperties | None):
    """Return scalar thermal properties and their source/compatibility audit."""
    if value is not None:
        # The public helper also rejects invalid direct in-process mutations.
        value=SiteAirProperties.model_validate_json(value.model_dump_json())
    altitude=value.altitude_m if value is not None else None
    density=1.204*(1-.00651*altitude/288)**4.255 if altitude is not None else 1.204
    capacity=density*1006/3600 if altitude is not None else LEGACY_AIR_CAPACITY_WH_M3K
    return dict(method=METHOD if value is not None else 'legacy-sea-level-coefficient-site-altitude-unknown',
        site_altitude_declared=value is not None,altitude_m=altitude,
        source_basis=value.source_basis.model_dump(mode='json') if value is not None else None,
        density_kg_m3=density,specific_heat_j_kgk=1006.,air_capacity_wh_m3k=capacity,
        density_temperature_basis_c=20.,
        density_equation='rho(h)=1.204*(1-0.00651*h/288)**4.255',
        source_locator=SOURCE_LOCATOR,source_review=SOURCE_REVIEW,
        implementation_altitude_bounds_m=[-500,9000],bounds_are_normative=False,
        volumetric_flows_rescaled=False,weather_station_altitude_used=False,
        reference_policy='Inherit the actual building-site thermal coefficient independently in both reference cases; no second airflow correction.',
        pressure_network_altitude_combination_supported=False,
        limitation=('The site altitude is not established; the historical sea-level coefficient is preserved, not evidence of a 0m site.'
            if value is None else 'Source-backed thermal coefficient only; no complete Czech PENB or vendor conformity established.'),
        full_normative_acceptance=False)
