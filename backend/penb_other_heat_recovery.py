"""Source-owned Table5 OTHER:40-43 temperature and own45b moisture.

A non-rotating product, documented frost-free domain and bounded
manufacturer velocity43 or owned joint controlled air-path function.
No AnnexD coefficient, proposed PLATE_HYG
type, rotor motor, crossleak or attained exterior phase is inferred.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_detailed_heat_recovery as sensible
from . import penb_humidity_path as moisture
from . import penb_other_control_curve as control_curve

METHOD='EN16798-5-1-source-owned-OTHER-recovery45b-v1'
B7_DEFAULT='informative_B7_zero_OTHER_moisture_recovery'
FROST_BOUNDARY='owned_OTHER_34_39_46_49_and_44_at_attained_frost_inlet'


class FactorPoint(Model):
    effective_velocity43_m_s:Annotated[Number,Field(ge=0,le=100)]
    moisture_factor45b:Annotated[Number,Field(ge=0,le=10)]


class MoistureFunction(Model):
    method:Literal['manufacturer_piecewise_linear_fx_other_at_actual_velocity43']
    source_basis:Basis
    argument_boundary:Literal['actual_EN16798_velocity43_same_whole_unit_mean_airflow_no_extrapolation']
    operating_domain_basis:Basis
    applicability:Literal['documented_velocity_only_dependence_for_selected_temperature_humidity_NO_CTRL_frost_free_domain']
    points:list[FactorPoint]=Field(min_length=2,max_length=100)

    @model_validator(mode='after')
    def sorted_domain(self):
        if any(a.effective_velocity43_m_s>=b.effective_velocity43_m_s for a,b in zip(self.points,self.points[1:])):
            raise ValueError('Vlastní výrobková funkce45b potřebuje ostře rostoucí skutečné rychlosti, ne skryté přerovnání bodů.')
        return self


class Source(sensible.Source):
    method:Literal['EN16798-5-1-source-owned-OTHER-recovery45b-v1']
    product_test_standard:Literal['source_documented_OTHER_temperature_and_moisture_product_functions']
    product_test_basis:Basis
    recovery_type:Literal['OTHER_non_rotating_manufacturer_temperature_and_moisture_functions']
    heat_recovery_control:Literal['NO_CTRL','controlled_bypass']
    controlled_moisture_function:control_curve.Source | None=Field(default=None,exclude_if=lambda v:v is None)
    nominal_moisture_effectiveness:sensible.Fraction
    moisture_effectiveness_basis:Basis
    moisture_method:Literal['informative_B7_zero_OTHER_moisture_recovery'] | None=Field(default=None,exclude_if=lambda v:v is None)
    frost_control_boundary:Literal['owned_OTHER_34_39_46_49_and_44_at_attained_frost_inlet'] | None=Field(default=None,exclude_if=lambda v:v is None)
    frost_moisture_function:control_curve.Source | None=Field(default=None,exclude_if=lambda v:v is None)
    national_A7_selection_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    moisture_function:MoistureFunction | None=Field(default=None,exclude_if=lambda v:v is None)
    rotor_factor_boundary:Literal['non_rotating_product_rotary_speed_factor_not_applicable_identity_in40_no_rotor_motor']
    air_boundary:Literal['normative_M5_ports_OTHER_all_outdoor_no_dry_air_cross_leakage_exterior_exhaust_phase_not_claimed']

    @model_validator(mode='after')
    def own_OTHER_scope(self):
        controlled=self.heat_recovery_control=='controlled_bypass'
        frosty=self.frost_protection.method!='source_documented_frost_free_domain'
        b7=self.moisture_method==B7_DEFAULT
        if self.frost_control_boundary is not None and not frosty:
            raise ValueError('Vlastní protimrazová hranice OTHER patří pouze aktivní metodě ochrany.')
        if frosty and self.frost_control_boundary is None and not (b7 and self.frost_protection.method=='DIRECT'):
            raise ValueError('OTHER s protimrazovou ochranou potřebuje vlastní hranici 34/39/44/46–49.')
        own_map=frosty and not b7
        if own_map!=(self.frost_moisture_function is not None) or own_map!=(self.national_A7_selection_basis is not None):
            raise ValueError('Nenulová protimrazová větev OTHER potřebuje vlastní mapu a doklad volby podle A.7.')
        if own_map:
            if self.controlled_moisture_function is not None or self.moisture_function is not None:
                raise ValueError('Protimrazová mapa OTHER se nesmí kombinovat s křivkou pro oblast bez námrazy.')
            curve=self.frost_moisture_function
            if curve.applicability!='documented_nonrotating_product_on_attained_inlet_domain_including_selected_frost_control':
                raise ValueError('Mapa 45b musí výslovně zahrnout dosažené vstupy při zvolené protimrazové ochraně.')
            if any(self.nominal_moisture_effectiveness*p.moisture_factor45b>1 for row in curve.slices for p in row.points):
                raise ValueError('Protimrazová mapa 45b překračuje pasivní vlhkostní účinnost 1.')
            return self
        if b7:
            if self.nominal_moisture_effectiveness!=0. or self.moisture_function is not None or self.controlled_moisture_function is not None:
                raise ValueError('Informativní výchozí volba B.7 pro OTHER vyžaduje nulový přenos vlhkosti a samostatný zdroj bez výrobkové křivky 45b.')
            return self
        if controlled!=(self.controlled_moisture_function is not None):
            raise ValueError('Řízený OTHER potřebuje vlastní společnou výrobkovou funkci obtoku a přenosu vody; NO_CTRL ji nezdědí.')
        if not controlled and self.moisture_function is None:
            raise ValueError('NO_CTRL OTHER potřebuje vlastní plnou výrobkovou funkci45b.')
        if controlled and self.moisture_function is not None:
            full=self.controlled_moisture_function.slices[-1].points
            if [(p.velocity43_m_s,p.moisture_factor45b)for p in full]!=[(p.effective_velocity43_m_s,p.moisture_factor45b)for p in self.moisture_function.points]:
                raise ValueError('Plný bod společné45b musí odpovídat vlastní stejné výrobkové funkci, nikoli jiné nominální charakteristice.')
        if controlled and any(self.nominal_moisture_effectiveness*p.moisture_factor45b>1 for row in self.controlled_moisture_function.slices for p in row.points):
            raise ValueError('Společná výrobková45b překračuje vlastní pasivní vlhkostní účinnost1; nelze ji oříznout.')
        if self.controlled_moisture_function is not None and self.controlled_moisture_function.applicability!='documented_nonrotating_bypass_product_on_declared_state_domain_no_frost':
            raise ValueError('Výrobková mapa bez námrazy musí používat vlastní původní oblast použití.')
        return self


def factor(curve,velocity):
    if not math.isfinite(velocity)or not curve.points[0].effective_velocity43_m_s<=velocity<=curve.points[-1].effective_velocity43_m_s:
        raise ValueError('Skutečná rychlost43 je mimo doloženou výrobkovou funkci45b; nelze extrapolovat ani přidat výchozí koeficient.')
    for a,b in zip(curve.points,curve.points[1:]):
        if velocity<=b.effective_velocity43_m_s:
            t=(velocity-a.effective_velocity43_m_s)/(b.effective_velocity43_m_s-a.effective_velocity43_m_s)
            value=(1.-t)*a.moisture_factor45b+t*b.moisture_factor45b
            if not math.isfinite(value):raise ValueError('Výrobková funkce45b nemá konečný výsledek.')
            return value
    raise AssertionError('Validated source domain must contain a segment.')


def hour(source,**operands):
    # Sensible39/40-43 is unchanged. A dry plate's SUP moisture check would
    # use the WRONG x for OTHER; check actual44 only after its own45b below.
    controlled=source.heat_recovery_control=='controlled_bypass'
    b7_default=source.moisture_method==B7_DEFAULT
    frost_map=source.frost_moisture_function
    r=sensible.hour(source,**operands,_check_supply_moisture_phase=False,
        **(dict(_include_recovery_air_path=True)if controlled or frost_map is not None else {}))
    qs=operands['supply_m3_h'];qe=operands['extract_m3_h'];rho=operands['rho_kg_m3'];before=operands['before_x']
    returned=r.get('extract_before_recovery_humidity_ratio_kg_kg',operands['return_x']);active=bool(qs and qe)
    if b7_default:
        fx=None
    elif (curve:=frost_map or source.controlled_moisture_function) is not None and active:
        actual_inlet=r.get('frost_preheater',{}).get('numeric_after_preheater_temperature_c',operands['before_temperature_c'])
        fx=control_curve.factor(curve,velocity=r['actual_face_velocity43_m_s'],
            air_path=r['actual_recovery_air_path_fraction'],before_supply_temperature_c=actual_inlet,
            actual_extract_inlet_temperature_c=r['extract_before_recovery_temperature_c'],
            before_supply_humidity_ratio_kg_kg=before,actual_extract_inlet_humidity_ratio_kg_kg=returned)
    else:fx=factor(source.moisture_function,r['actual_face_velocity43_m_s'])if active else None
    eta=source.nominal_moisture_effectiveness*fx if active and not b7_default else 0.
    if not math.isfinite(eta)or not 0<=eta<=1:
        raise ValueError('Vlastní45b dává účinnost mimo pasivní oblast0–1; nelze ji oříznout.')
    x=before+eta*(returned-before)if active else before
    water=rho*qs*(x-before);latent=water*moisture.AHU_EVAPORATION_KWH_KG
    exhaust_water=rho*qe*returned-water if qe else 0.
    exhaust_x=exhaust_water/(rho*qe)if qe else None
    if not all(math.isfinite(v)for v in (x,water,latent,exhaust_water)):
        raise ValueError('Vlastní vodní přenos44/45b překročil konečný číselný rozsah.')
    requirements=r['requirements']
    if active and exhaust_water<0:requirements.append('OTHER_recovery_transfer_exceeds_actual_extract_water')
    if qs and x>moisture.humidity_ratio(r['selected_upstream_temperature_c'],100.,101325.)+1e-12:
        requirements.append('OTHER_actual_supply_condensation_or_ice_method_required')
    residual=math.fsum([rho*qs*x,exhaust_water,-rho*qs*before,-rho*qe*returned])if active else 0.
    budget=128*math.ulp(max(1.,abs(rho*qs*x),abs(exhaust_water)))
    if abs(residual)>budget:raise ArithmeticError('Neuzavřená vlastní vodní bilance44/45b.')
    r.update(method=METHOD,selected_upstream_humidity_ratio_kg_kg=x,
        effective_moisture_efficiency45b=eta,manufacturer_moisture_factor45b=fx,
        nominal_moisture_effectiveness=source.nominal_moisture_effectiveness,
        moisture_equation='44/45b_manufacturer_OTHER_not_rotary_AnnexD',
        water_transfer_kg_h=water,signed_recovered_latent_heat_kwh=latent,
        signed_recovered_total_heat77_kwh=math.fsum([r['signed_recovered_sensible_heat_kwh'],latent]),
        normative_total_exhaust_water_ratio_kg_kg_dry=exhaust_x,
        total_M5_water_balance_residual_kg_h=residual,total_M5_water_roundoff_budget_kg_h=budget,
        rotor_motor_or_pump_inferred=False,moisture_already_in_same_supply_no_second_room_water_source=True)
    if b7_default:
        r.update(moisture_equation='44/45b_informative_B7_zero_OTHER_moisture_recovery',
            informative_B7_default_used=True)
    elif frost_map is not None:
        r.update(moisture_equation='44/45b_owned_frost_product_map_with_A7_basis',
            frost_map_uses_attained_inlet=True,humidity44_uses_original_ODApreh=True)
    elif controlled:
        r.update(controlled_moisture_function45b_is_same_actual39_product=True,
            proportional_thermal_to_moisture_bypass_inferred=False)
    return r
