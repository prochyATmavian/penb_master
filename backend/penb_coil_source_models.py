"""Coil-to-source contracts, including the separately accounted shared plant."""
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_cooling_generation as cooling


class CoilSupply(Model):
    zone_id: str=Field(min_length=1,max_length=100)
    source_basis: Basis
    heating_distribution_efficiency: float=Field(gt=0,le=1)
    heating_distribution_basis: Basis
    heating_source: Literal['building_heating_plant']
    cooling_method: Literal['EN16798-13-demand-following-air-compressor','CZ-reference-constant-EER',
        'absent_no_cooling_or_dehumidification','shared_hydronic_generation_dispatch']
    cooling_source: cooling.Compressor | None
    cooling_control: Literal['enabled_interval_request_following_f_op_1_no_heat_reuse']
    cooling_control_basis: Basis
    cooling_distribution_efficiency: float=Field(gt=0,le=1)
    cooling_emission_efficiency: float=Field(gt=0,le=1)
    cooling_network_basis: Basis
    external_cooling_controls: cooling.ExternalControls
    reference_seasonal_eer: float | None=Field(default=None,gt=0)

    @model_validator(mode='after')
    def source_route(self):
        if self.cooling_method == 'shared_hydronic_generation_dispatch':
            if self.cooling_source is not None or self.reference_seasonal_eer is not None:
                raise ValueError('A shared AHU source cannot carry a second product or EER.')
            if any(self.external_cooling_controls.control_powers_kw):
                raise ValueError('A shared AHU source cannot carry separate cooling controls.')
            return self
        if self.cooling_method=='EN16798-13-demand-following-air-compressor':
            if self.cooling_source is None or self.reference_seasonal_eer is not None:
                raise ValueError('Actual coil compression needs its own product, not an inferred seasonal factor.')
        elif self.cooling_method=='absent_no_cooling_or_dehumidification':
            if self.cooling_source is not None or self.reference_seasonal_eer is not None:
                raise ValueError('An absent AHU cooling source cannot carry a product or inferred EER.')
            if any(self.external_cooling_controls.control_powers_kw):
                raise ValueError('An absent cooling system cannot carry installed cooling controls.')
        elif self.cooling_source is not None or self.reference_seasonal_eer!=2.7:
            raise ValueError('The selected Czech reference uses exactly EER2.7 and no actual product curve.')
        return self


