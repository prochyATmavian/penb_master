"""Integrity/context receipt, explicitly not a signature or method approval."""
from typing import Literal
from pydantic import Field
from .models import Model


class Receipt(Model):
    method:Literal['EN15193-1+A1:2021-native-Radiance-project-preparation-v1']
    geometry_source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    source_zone_id:str
    source_control_region_id:str | None=Field(default=None,exclude_if=lambda v:v is None)
    source_region_layout_sha256:str | None=Field(default=None,pattern=r'^[a-f0-9]{64}$',exclude_if=lambda v:v is None)
    profile_id:str
    resolved_profile_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    source_request_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    actual_factors_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    reference_factors_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    native_result_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    preparation_implementation_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    raytracer_implementation_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    source_input:dict
    runtime:dict
    interpretation:Literal['hourly_bounded_relative_luminous_exposure_at_actual_control_point']
    source_checksum_is_not_authentication:Literal[True]
    independent_normative_validation_complete:Literal[False]
    can_issue:Literal[False]
