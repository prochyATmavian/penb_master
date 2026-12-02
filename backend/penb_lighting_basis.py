"""Source-bound reasons for using reference lighting in the assessed case."""
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

NEW_BUILDING_PURPOSE = 'new_building_from_2022'


class ReferenceLightingBasis(Model):
    lighting_user_decision_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doklad o rozhodování uživatele podle § 4 odst. 8 vyhlášky č. 264/2020 Sb.')
    lighting_new_building_no_spec_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doklad, že dokumentace nové budovy neobsahuje projekt ani technickou specifikaci osvětlení podle přílohy 5 části D.')

    @model_validator(mode='after')
    def one_lighting_reason(self):
        if self.lighting_user_decision_basis is not None and self.lighting_new_building_no_spec_basis is not None:
            raise ValueError('Pro převzetí referenčního osvětlení vyberte jediný doložený právní důvod.')
        return self

    def reference_lighting_source(self):
        return self.lighting_user_decision_basis or self.lighting_new_building_no_spec_basis

    def reference_lighting_audit(self):
        if self.lighting_user_decision_basis is not None:
            basis=self.lighting_user_decision_basis.model_dump(mode='json')
            return dict(user_decision_source_basis=basis,source_locator='Vyhláška 264/2020 Sb., § 4 odst. 8')
        if self.lighting_new_building_no_spec_basis is not None:
            basis=self.lighting_new_building_no_spec_basis.model_dump(mode='json')
            return dict(new_building_no_spec_source_basis=basis,source_locator='Vyhláška 264/2020 Sb., příloha 5 část D')
        return {}


def require_new_building_route(route):
    if route is None or route.purpose != NEW_BUILDING_PURPOSE:
        raise ValueError('Referenční osvětlení z důvodu chybějící specifikace vyžaduje doložený účel výstavby nové budovy.')
