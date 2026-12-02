"""Selected, source-bound CSN730540-3:2005 material/design operations.

No address is geocoded and no region, condensation or material is guessed.
These outputs do not replace a statutory PENB hourly weather file, alter a
thermostat, or change existing air/ground/reference capacity defaults.
The small A1 subset below records reviewed numerical operands, not a copy
of the full material catalogue or text of the standard.
"""
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

VERSION = 'csn730540-3-selected-design-properties-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE_SHA256 = '0064f75c49fd7d2a9d2d4825bdd48dc958c4dac2b8b1c2aba20fbb25e90a58d0'

# Printed31/PDF66, A.1 columns2(density),3,7,8. Values are exact source rows;
# no density interpolation, substitute product identity or temperature default.
_CONCRETE_ROWS = {
    'concrete_2100': (2100., 1020., 1.05, 1.23, 'A.1/1.1.1'),
    'concrete_2200': (2200., 1020., 1.10, 1.30, 'A.1/1.1.2'),
    'concrete_2300': (2300., 1020., 1.16, 1.36, 'A.1/1.1.3'),
    'reinforced_concrete_2300': (2300., 1020., 1.22, 1.43, 'A.1/1.2.1'),
    'reinforced_concrete_2400': (2400., 1020., 1.34, 1.58, 'A.1/1.2.2'),
    'reinforced_concrete_2500': (2500., 1020., 1.48, 1.74, 'A.1/1.2.3'),
}


def _rounded(value, places):
    return float(Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _meta(locator):
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        standard='CSN730540-3:2005', source_pdf_sha256=SOURCE_SHA256, source_locator=locator,
        whole_standard_implemented=False, hourly_weather_or_control_changed=False, can_issue=False)


class ConcreteSelection(Model):
    row: Literal['concrete_2100','concrete_2200','concrete_2300','reinforced_concrete_2300',
                 'reinforced_concrete_2400','reinforced_concrete_2500']
    actual_material_identification_basis: Basis
    use: Literal['catalogue_row_only', 'direct_A1_design', 'internal_noncondensing_characteristic']
    interior_vapour_partial_pressure_pa: float | None = Field(default=None, ge=0, le=100000)
    no_condensation_in_internal_component: bool | None = None

    @model_validator(mode='after')
    def applied_row_conditions(self):
        if self.use == 'catalogue_row_only':
            return self
        # Section5.2.1.2 also bounds the direct column8 design application,
        # independently of the extra internal noncondensation test in Eq1.
        if self.interior_vapour_partial_pressure_pa is None or self.interior_vapour_partial_pressure_pa > 1491:
            raise ValueError('Applying A1 design or Eq1 needs explicit interior pvi<=1491Pa; use catalogue_row_only for unapplied facts.')
        if self.use == 'internal_noncondensing_characteristic' and self.no_condensation_in_internal_component is not True:
            raise ValueError('Eq1 requires an explicitly noncondensing internal component.')
        return self


def concrete_material(case: ConcreteSelection):
    case = ConcreteSelection.model_validate(case.model_dump(mode='json') if isinstance(case, Model) else case)
    rho, cp, lk, lu, row = _CONCRETE_ROWS[case.row]
    selected = None if case.use == 'catalogue_row_only' else (lk if case.use == 'internal_noncondensing_characteristic' else lu)
    return dict(**_meta('5.2.1.2-3,5.2.2.1,5.2.4.1; printed13-16; '+row+' printed31/PDF66'),
        row_id=case.row, source_row=row, conductivity_w_mk=selected,
        use=case.use, applied_conductivity_selected=selected is not None,
        applicability_status='catalogue_facts_only_not_applied' if selected is None else 'selected_source_conditions_explicitly_satisfied',
        characteristic_conductivity_w_mk=lk, A1_design_conductivity_w_mk=lu,
        density_kg_m3=rho, specific_heat_j_kgk=cp,
        volumetric_capacity_j_m3k=rho*cp, material_identification_basis=case.actual_material_identification_basis.model_dump(mode='json'),
        direct_design_row_is_not_manufacturer_declaration=True, moisture_correction_applied_again=False)


class ConductivityConversion(Model):
    source_basis: Basis
    method: Literal['internal_noncondensing_Eq1','coefficients_Eq2','known_moisture_Eq3_4']
    characteristic_lambda_w_mk: float = Field(gt=0, le=1000)
    interior_vapour_partial_pressure_pa: float = Field(ge=0, le=100000)
    no_condensation_in_internal_component: bool
    z1: float | None = Field(default=None, ge=0, le=100)
    moisture_coefficient_Zu: float | None = Field(default=None, ge=0, le=100)
    z2: float | None = Field(default=None, ge=0, le=100)
    z3: float | None = Field(default=None, ge=0, le=100)
    characteristic_moisture_mass_percent: float | None = Field(default=None, ge=0, le=1000)
    design_moisture_mass_percent: float | None = Field(default=None, ge=0, le=1000)
    coefficients_or_moisture_basis: Basis | None = None


def design_conductivity(case: ConductivityConversion):
    case = ConductivityConversion.model_validate(case.model_dump(mode='json') if isinstance(case, Model) else case)
    if case.method == 'internal_noncondensing_Eq1':
        if not case.no_condensation_in_internal_component or case.interior_vapour_partial_pressure_pa > 1491:
            raise ValueError('Eq1 only applies to the sourced noncondensing internal case pvi<=1491Pa.')
        if any(v is not None for v in [case.z1, case.moisture_coefficient_Zu, case.z2, case.z3,
                                      case.characteristic_moisture_mass_percent, case.design_moisture_mass_percent,
                                      case.coefficients_or_moisture_basis]):
            raise ValueError('Eq1 cannot silently ignore a conflicting moisture correction.')
        factor, z23 = 1., None
    else:
        if any(v is None for v in [case.z1, case.moisture_coefficient_Zu, case.coefficients_or_moisture_basis]):
            raise ValueError('The moisture route needs explicit source-bound z1 and Zu.')
        if case.method == 'coefficients_Eq2':
            if case.z2 is None or case.z3 is None or case.characteristic_moisture_mass_percent is not None or case.design_moisture_mass_percent is not None:
                raise ValueError('Eq2 requires exactly sourced z2+z3, not an additional moisture route.')
            z23 = case.z2+case.z3
        else:
            if case.characteristic_moisture_mass_percent is None or case.design_moisture_mass_percent is None or case.z2 is not None or case.z3 is not None:
                raise ValueError('Eq3/4 requires exactly the sourced characteristic and design moisture percentages.')
            z23 = case.design_moisture_mass_percent-case.characteristic_moisture_mass_percent
        factor = 1+case.z1*case.moisture_coefficient_Zu*z23
    raw = case.characteristic_lambda_w_mk*factor
    if raw <= 0:
        raise ValueError('The sourced moisture operands produce nonpositive conductivity; no clipping is permitted.')
    return dict(**_meta('5.2.1.3-7; Eq1-4; printed14/PDF83'), method=case.method,
        unrounded_design_lambda_w_mk=raw, design_lambda_w_mk=_rounded(raw,3),
        multiplier=factor, combined_moisture_coefficient_z23=z23,
        rounding='Computed lambda rounded to0.001W/(mK); Decimal half-up tie convention stated explicitly.',
        source_basis=case.source_basis.model_dump(mode='json'),
        coefficients_basis=(case.coefficients_or_moisture_basis.model_dump(mode='json') if case.coefficients_or_moisture_basis else None),
        does_not_apply_additional_PENB_insulation_uplift=True)


class MaterialHeatStorage(Model):
    source_basis: Basis
    dry_density_kg_m3: float = Field(gt=0, le=100000)
    dry_specific_heat_j_kgk: float = Field(gt=0, le=100000)
    method: Literal['dry_approximation_Eq5_9','hygroscopic_known_moisture_Eq6_10']
    design_moisture_mass_percent: float | None = Field(default=None, ge=0, le=1000)
    hygroscopic_material_confirmed: bool


def material_heat_storage(case: MaterialHeatStorage):
    case = MaterialHeatStorage.model_validate(case.model_dump(mode='json') if isinstance(case, Model) else case)
    cd, rd = case.dry_specific_heat_j_kgk, case.dry_density_kg_m3
    if case.method == 'dry_approximation_Eq5_9':
        if case.design_moisture_mass_percent is not None:
            raise ValueError('Dry approximation does not silently discard a supplied defined moisture state.')
        cp, rho = cd, rd
    else:
        if case.design_moisture_mass_percent is None or not case.hygroscopic_material_confirmed:
            raise ValueError('Eq6 requires a confirmed hygroscopic material and a sourced moisture percentage.')
        u = case.design_moisture_mass_percent
        cp = ((2.2e-4*cd*rd-1)*(cd+35*u))/(2.2e-6*cd*rd*(100+u))
        rho = rd*(100+u)/100
        if cp <= 0 or not math.isfinite(cp):
            raise ValueError('The explicit Eq6 operands are outside a positive finite heat-capacity domain.')
    rounded_cp, rounded_rho = _rounded(cp,0), _rounded(rho,0)
    if rounded_cp <= 0 or rounded_rho <= 0:
        raise ValueError('Rounded design heat capacity and density must remain positive.')
    return dict(**_meta('5.2.2 Eq5/6;5.2.4 Eq9/10; printed15-16/PDF82-81'),
        method=case.method, unrounded_specific_heat_j_kgk=cp, unrounded_density_kg_m3=rho,
        specific_heat_j_kgk=rounded_cp, density_kg_m3=rounded_rho,
        volumetric_capacity_j_m3k=rounded_cp*rounded_rho,
        source_basis=case.source_basis.model_dump(mode='json'),
        whole_unit_rounding=True, internal_aggregate_or_boundary_capacity_modified=False)


class WinterDesignTemperature(Model):
    method: Literal['CSN730540-3:2005-region-altitude-Eq30_31']
    source_basis: Basis
    temperature_region: Literal[1,2,3,4]
    region_identification_basis: Basis
    altitude_m: float = Field(ge=100, le=3000)
    altitude_basis: Basis


def winter_design_temperature(case: WinterDesignTemperature):
    case = WinterDesignTemperature.model_validate(case.model_dump(mode='json') if isinstance(case, Model) else case)
    base, gradient = {1:(-12.,-.5),2:(-14.,-.3),3:(-16.,-.2),4:(-18.,-.2)}[case.temperature_region]
    shift = gradient*(case.altitude_m-100)/100
    unrounded = base+shift
    # Decimal floor prevents binary1ULP errors at exact integer boundaries.
    from decimal import ROUND_FLOOR
    exact = Decimal(str(base))+Decimal(str(gradient))*(Decimal(str(case.altitude_m))-100)/100
    result = int(exact.to_integral_value(rounding=ROUND_FLOOR))
    return dict(**_meta('7.1.1 Eq30/31,Table1; printed24-25/PDF73-72'),
        temperature_region=case.temperature_region, altitude_m=case.altitude_m,
        base_temperature_at_100m_c=base, gradient_k_per_100m=gradient,
        altitude_temperature_correction_k=shift, unrounded_temperature_c=unrounded,
        winter_design_outdoor_temperature_c=result,
        rounding='Downward to the next colder integer Celsius per7.1.1.',
        source_basis=case.source_basis.model_dump(mode='json'),
        region_identification_basis=case.region_identification_basis.model_dump(mode='json'),
        altitude_basis=case.altitude_basis.model_dump(mode='json'),
        not_an_hourly_weather_or_ground_boundary=True, automatic_address_or_region_inference=False)


def schema():
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        available_operations=['concrete_material','design_conductivity','material_heat_storage','winter_design_temperature'],
        catalogue_scope='Only six individually read A.1 concrete/reinforced-concrete rows, not the full standard catalogue.',
        excluded=['Unreviewed material/window/cavity tables','Whole hygrothermal building calculation','Automatic region geocoding','Replacement of statutory hourly climate'],
        request_schemas={k:v.model_json_schema() for k,v in dict(concrete=ConcreteSelection,
            conductivity=ConductivityConversion, storage=MaterialHeatStorage, winter_design=WinterDesignTemperature).items()})
