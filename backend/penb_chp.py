"""Source-bound EN15316-4-4 load-diagram components.

CSN EN15316-4-4:2018 (505872), readable Eq2-4 and11-19/25-29.
The legacy calculator retains its originally source-prescribed ports.
The demand calculator additionally consumes the repaired, directly read
printed18/20 for Eq1 and5-10, with explicit gross/NET product boundaries.
Neither calculator establishes service/export/reference or storage allocation.
"""
import math
import sys
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .models import Model
from .penb_normative import Basis

METHOD = 'CSN-EN15316-4-4:2018-selected-controller-test-point-ports'
SOURCE_SHA256 = '4e030062e260e32783e5788ab4707aed16ce4b7b1e2d1129d36160c264fabedb'
CURRENT_SOURCE_SHA256 = 'bf7b4a4409de33b2628df2e0033303a08d583915d905ca350570bbedc532442c'
DEMAND_METHOD = 'CSN-EN15316-4-4:2018-repaired-load-diagram-demand-v1'
Role = Literal['actual', 'classification_reference', 'requirement_reference']


def _close(a, b, label):
    # Floating-point consistency only, not a normative acceptance tolerance.
    if not math.isfinite(a) or not math.isfinite(b):
        raise ValueError('Non-finite source test-point consistency operand: ' + label)
    if abs(a - b) > 512 * sys.float_info.epsilon * max(1., abs(a), abs(b)):
        raise ValueError('Inconsistent source test-point data: ' + label)


class TestPoint(Model):
    source_basis: Basis
    thermal_output_kw: float = Field(gt=0, le=70)
    gross_electric_output_kw: float = Field(ge=0, le=50)
    # Explicit tested operand. Unread Eq9/10 do not predict this value here.
    fuel_input_kw: float = Field(gt=0, le=1e6)
    thermal_efficiency: float = Field(gt=0, le=1)
    gross_electric_efficiency: float = Field(ge=0, le=.5)
    test_auxiliary_power_kw: float = Field(ge=0, le=20)
    overall_net_efficiency: float = Field(ge=0, le=1.2)

    @model_validator(mode='after')
    def consistency(self):
        _close(self.thermal_output_kw / self.fuel_input_kw, self.thermal_efficiency, 'thermal efficiency definition3.2.3')
        _close(self.gross_electric_output_kw / self.fuel_input_kw, self.gross_electric_efficiency, 'gross electric efficiency definition3.2.1')
        _close((self.thermal_output_kw + self.gross_electric_output_kw - self.test_auxiliary_power_kw)
               / self.fuel_input_kw, self.overall_net_efficiency, 'overall NET efficiency definition3.2.2; no AnnexB2 normalization')
        if math.fsum((self.thermal_efficiency, self.gross_electric_efficiency)) > 1:
            raise ValueError('Selected nonnegative-generation-loss scope exceeded; no negative loss is clipped.')
        return self

    def generation_loss_kw(self):
        """Readable Eq11/12; uses an independently supplied tested fuel input."""
        return (1 - math.fsum((self.thermal_efficiency, self.gross_electric_efficiency))) * self.fuel_input_kw


class Standby(Model):
    source_basis: Basis
    thermal_output_kw: Literal[0.]
    gross_electric_output_kw: Literal[0.]
    # Total standby generation loss is explicit; unread Eq8 is not inferred.
    generation_loss_kw: float = Field(ge=0, le=20)
    recoverable_standby_loss_kw: float = Field(ge=0, le=20)

    @model_validator(mode='after')
    def physical(self):
        if self.recoverable_standby_loss_kw > self.generation_loss_kw:
            raise ValueError('Recoverable standby heat cannot exceed the supplied standby generation loss.')
        return self


class Profile(Model):
    role: Role
    device_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    product_test_basis: Literal['EN50465', 'ISO3046-1']
    technology: Literal['CEG', 'CED', 'MT', 'SE']
    fuel_code: Literal['BF', 'BG', 'BM', 'NG', 'OI']
    fuel_energy_basis: Literal['net_calorific_value', 'gross_calorific_value']
    electrical_output_boundary: Literal['gross_before_separately_supplied_auxiliaries']
    package_scope: Literal['tested_mCHP_with_integrated_supplementary_heat_no_store']
    loss_scope: Literal['nonnegative_generation_loss']
    minimum_continuous_thermal_output_kw: float = Field(gt=0, le=70)
    standby: Standby
    chp100_sup0: TestPoint
    chp100_sup100: TestPoint
    location: Literal['INT', 'UNH', 'CGN', 'EXT']
    recoverable_zone_id: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode='after')
    def ordered(self):
        a, b = self.chp100_sup0, self.chp100_sup100
        if not self.minimum_continuous_thermal_output_kw <= a.thermal_output_kw < b.thermal_output_kw:
            raise ValueError('Require ordered standby, CHP100+Sup0 and CHP100+Sup100 points and a documented minimum.')
        if (self.location == 'INT') != (self.recoverable_zone_id is not None):
            raise ValueError('Only INT placement has an explicit receiving recoverable-heat zone.')
        # Narrow physically consistent subset; do not reinterpret Eq16's t.
        if self.location == 'INT' and any(self.standby.recoverable_standby_loss_kw > p.generation_loss_kw()
                                         for p in (a, b)):
            raise ValueError('Selected recoverable-loss scope exceeds the supplied generation-loss endpoints.')
        return self


class Interval(Model):
    id: str = Field(min_length=1, max_length=100)
    duration_hours: float = Field(ge=1, le=8760)
    controller_thermal_output_kw: float = Field(ge=0, le=70)
    controller_source_basis: Basis
    auxiliary_electricity_kwh: float = Field(ge=0, le=1e9)
    auxiliary_source_basis: Basis
    auxiliary_boundary: Literal['source_prescribed_separate_input_not_already_subtracted_from_gross_output']


class Request(Model):
    method: Literal['CSN-EN15316-4-4:2018-selected-controller-test-point-ports']
    role: Role
    profile: Profile
    intervals: list[Interval] = Field(min_length=1, max_length=8760)

    @model_validator(mode='after')
    def boundaries(self):
        if self.role != self.profile.role:
            raise ValueError('Each actual/reference role needs its own source-bound CHP profile.')
        if len({r.id for r in self.intervals}) != len(self.intervals):
            raise ValueError('CHP intervals must have distinct clock identities.')
        for row in self.intervals:
            p = row.controller_thermal_output_kw
            if p and not self.profile.minimum_continuous_thermal_output_kw <= p <= self.profile.chp100_sup100.thermal_output_kw:
                raise ValueError('Controller power is outside the documented continuous range; no capacity clamp or cycling is inferred.')
        return self


def _interpolate(power, profile, field):
    a, b = profile.chp100_sup0, profile.chp100_sup100
    if field == 'electricity':
        y0, y1, y2 = 0., a.gross_electric_output_kw, b.gross_electric_output_kw
    else:
        y0, y1, y2 = profile.standby.generation_loss_kw, a.generation_loss_kw(), b.generation_loss_kw()
    if power <= a.thermal_output_kw:
        return y0 + (y1 - y0) * power / a.thermal_output_kw
    return y1 + (y2 - y1) * (power - a.thermal_output_kw) / (b.thermal_output_kw - a.thermal_output_kw)


def calculate(value: Request):
    c = Request.model_validate_json(value.model_dump_json())
    p = c.profile
    rows = []
    for hour in c.intervals:
        heat_power = hour.controller_thermal_output_kw
        electric_power = _interpolate(heat_power, p, 'electricity')
        loss_power = _interpolate(heat_power, p, 'loss')
        fuel_power = heat_power + electric_power + loss_power  # Readable Eq18.
        t = hour.duration_hours
        heat, gross, loss, fuel = [v * t for v in (heat_power, electric_power, loss_power, fuel_power)]
        aux = hour.auxiliary_electricity_kwh
        net = gross - aux
        recoverable = p.standby.recoverable_standby_loss_kw * t if p.location == 'INT' else 0.
        residual = fuel - heat - gross - loss
        rows.append(dict(id=hour.id, duration_hours=t, controller_thermal_output_kw=heat_power,
            useful_heat_output_kwh=heat, gross_electric_output_kwh=gross,
            generation_loss_kwh=loss, fuel_input_kwh=fuel, auxiliary_electricity_kwh=aux,
            net_electric_terminal_kwh=net, positive_net_terminal_kwh=max(net, 0.),
            negative_net_terminal_input_kwh=max(-net, 0.), recoverable_generation_loss_kwh=recoverable,
            fuel_generation_balance_residual_kwh=residual,
            quality=dict(gross_electric_efficiency=gross / fuel if fuel else None,
                thermal_efficiency=heat / fuel if fuel else None,
                equivalent_full_load_hours=min(1., heat / (p.chp100_sup100.thermal_output_kw * t)) * t,
                expenditure_factor=fuel / (heat + gross) if heat + gross else None,
                net_power_heat_ratio=net / heat if heat else None)))
    keys=[key for key in rows[0] if key.endswith('_kwh')]
    return dict(method=METHOD, role=c.role, device_id=p.device_id,
        scope='Readable test-point/controller-prescribed mCHP component; no full generation or PENB allocation acceptance',
        source=dict(catalogue='505872', source_sha256=SOURCE_SHA256,
            implemented_equations=['2-4','11-19','25-29'],
            source_input_ports_instead_of_unread_equations=['Eq1 controller power','Eq5-7 interval auxiliary energy','Eq8 standby loss','Eq9-10 tested fuel-input powers']),
        fuel_code=p.fuel_code, fuel_energy_basis=p.fuel_energy_basis,
        fuel_carrier_conversion='not performed; original source energy basis retained',
        total={key:math.fsum(row[key] for row in rows) for key in keys}, intervals=rows,
        recoverable_zone_id=p.recoverable_zone_id,
        recoverable_heat_boundary='EN15316-1/M2-2 port; not automatically posted as zone gain or useful generator heat',
        electrical_boundary='gross production and explicit auxiliary input retained; signed terminal net is not grid export/import allocation',
        PENB_carrier_service_allocation=None,
        unresolved_source_requests=[],
        legacy_source_ports_retained=True,
        source_revision=dict(original_sha256=SOURCE_SHA256,current_repaired_sha256=CURRENT_SOURCE_SHA256,
            current_predictor='calculate_demand',legacy_arithmetic_not_retargeted=True),
        unimplemented=['M10-8 controller/dispatch','cycling/startup','storage and room heat coupling',
            'source/heat/electricity fuel allocation','national reference source selection','PV/battery/export/carrier-book composition'])


class ProductPoint(Model):
    """Product outputs and efficiencies; fuel is calculated by Eq9/10."""
    source_basis: Basis
    thermal_output_kw: float = Field(strict=True, gt=0, le=70)
    electric_output_kw: float = Field(strict=True, ge=0, le=50)
    thermal_efficiency: float = Field(strict=True, gt=0, le=1)
    electric_efficiency: float = Field(strict=True, ge=0, le=.5)
    auxiliary_power_kw: float | None = Field(default=None, strict=True, ge=0, le=20)
    overall_net_efficiency: float | None = Field(default=None, strict=True, ge=0, le=1.2)

    def fuel_power_kw(self):
        value=self.thermal_output_kw/self.thermal_efficiency
        if not math.isfinite(value):raise ValueError('Nonfinite fuel power from Eq9/10.')
        return value


class ProductStandby(Model):
    source_basis: Basis
    thermal_output_kw: Literal[0.]
    electric_output_kw: Literal[0.]
    standing_heat_loss_kw: float = Field(strict=True, ge=0, le=20)
    pilot_thermal_input_kw: float = Field(strict=True, ge=0, le=20)
    auxiliary_power_kw: float = Field(strict=True, ge=0, le=20)

    @field_validator('thermal_output_kw','electric_output_kw',mode='before')
    @classmethod
    def actual_zero(cls,value):
        if isinstance(value,bool) or not isinstance(value,(int,float)) or value!=0:
            raise ValueError('The selected standby point requires numerical zero, not a boolean or text.')
        return float(value)


class DemandProfile(Model):
    role: Role
    device_id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    product_test_basis: Literal['EN50465','ISO3046-1']
    technology: Literal['CEG','CED','MT','SE']
    fuel_code: Literal['BF','BG','BM','NG','OI']
    fuel_energy_basis: Literal['net_calorific_value','gross_calorific_value']
    electrical_output_boundary: Literal['gross_product_output_with_separate_auxiliary',
        'net_product_output_active_aux_already_included']
    package_scope: Literal['tested_mCHP_with_integrated_supplementary_heat_no_store']
    minimum_continuous_thermal_output_kw: float = Field(strict=True,gt=0,le=70)
    operating_domain_basis: Basis
    standby: ProductStandby
    chp100_sup0: ProductPoint
    chp100_sup100: ProductPoint
    location: Literal['INT','UNH','CGN','EXT']
    recoverable_zone_id: str | None = Field(default=None,min_length=1,max_length=100)

    @model_validator(mode='after')
    def product_boundary(self):
        a,b=self.chp100_sup0,self.chp100_sup100
        if not self.minimum_continuous_thermal_output_kw<=a.thermal_output_kw<b.thermal_output_kw:
            raise ValueError('Require ordered continuous minimum, CHP100+Sup0 and CHP100+Sup100 points.')
        if (self.location=='INT')!=(self.recoverable_zone_id is not None):
            raise ValueError('Only an INT profile has an explicitly receiving room.')
        gross=self.electrical_output_boundary=='gross_product_output_with_separate_auxiliary'
        for point in (a,b):
            fuel=point.fuel_power_kw()
            _close(point.electric_output_kw/fuel,point.electric_efficiency,'source electric efficiency')
            if point.thermal_efficiency+point.electric_efficiency>1:
                raise ValueError('Negative generation loss is outside this load-diagram implementation.')
            if gross and point.auxiliary_power_kw is None:
                raise ValueError('Gross product outputs require explicit auxiliary test powers.')
            if not gross and point.auxiliary_power_kw is not None:
                raise ValueError('NET-only product outputs must not add already included active auxiliaries.')
            external_aux=point.auxiliary_power_kw if gross else 0.
            if point.overall_net_efficiency is not None:
                _close((point.thermal_output_kw+point.electric_output_kw-external_aux)/fuel,
                    point.overall_net_efficiency,'overall NET efficiency; no AnnexB2 normalization')
            loss=fuel-point.thermal_output_kw-point.electric_output_kw
            if self.location=='INT' and self.standby.standing_heat_loss_kw>loss+512*sys.float_info.epsilon*max(1.,abs(loss)):
                raise ValueError('Recoverable standing heat exceeds the generation-loss endpoints.')
        return self


class DemandInterval(Model):
    id: str = Field(min_length=1,max_length=100)
    duration_hours: float = Field(strict=True,gt=0,le=8760)
    requested_heat_kwh: float = Field(strict=True,ge=0,le=1e9)
    demand_basis: Basis
    available: bool = Field(strict=True)
    availability_basis: Basis
    standby_hours: float = Field(strict=True,ge=0,le=8760)
    standby_time_basis: Basis

    @model_validator(mode='after')
    def duration(self):
        if self.standby_hours>self.duration_hours:
            raise ValueError('Standby time cannot exceed the same calculation interval.')
        if not self.available and self.standby_hours:
            raise ValueError('A de-energized source cannot have powered standby time.')
        if self.available and self.requested_heat_kwh==0 and self.standby_hours!=self.duration_hours:
            raise ValueError('An available zero-load source is in standby for this whole interval.')
        return self


class DemandRequest(Model):
    method: Literal['CSN-EN15316-4-4:2018-repaired-load-diagram-demand-v1']
    role: Role
    profile: DemandProfile
    intervals: list[DemandInterval] = Field(min_length=1,max_length=8760)

    @model_validator(mode='after')
    def domain(self):
        if self.role!=self.profile.role:
            raise ValueError('CHP role must match its own product profile.')
        if len({r.id for r in self.intervals})!=len(self.intervals):
            raise ValueError('CHP interval identities must be unique.')
        return self


def _piecewise_power(power,profile,y0,y1,y2):
    a,b=profile.chp100_sup0.thermal_output_kw,profile.chp100_sup100.thermal_output_kw
    return (y0+(y1-y0)*power/a if power<=a else y1+(y2-y1)*(power-a)/(b-a))


def calculate_demand(value: DemandRequest | dict):
    """Eq1-24 and25-29, for a source-defined continuous mCHP package.

    The requested heat is the allocated generator-side heat requirement;
    this module does not choose which building service receives it.
    """
    c=DemandRequest.model_validate(value.model_dump(mode='python') if isinstance(value,DemandRequest) else value)
    p=c.profile;a,b=p.chp100_sup0,p.chp100_sup100
    gross=p.electrical_output_boundary=='gross_product_output_with_separate_auxiliary'
    fuel_a,fuel_b=a.fuel_power_kw(),b.fuel_power_kw()  # Eq9/10
    ls0=math.fsum([p.standby.standing_heat_loss_kw,p.standby.pilot_thermal_input_kw])  # Eq8
    ls_a=fuel_a-a.thermal_output_kw-a.electric_output_kw
    ls_b=fuel_b-b.thermal_output_kw-b.electric_output_kw
    rows=[]
    for interval in c.intervals:
        t=interval.duration_hours;need=interval.requested_heat_kwh
        power=min(b.thermal_output_kw,need/t) if interval.available else 0.  # Eq1 + external availability
        if interval.available and 0<need<p.minimum_continuous_thermal_output_kw*t:
            raise ValueError('Heat request lies below the documented continuous minimum; source cycling/startup needs its own supported controller.')
        if interval.available:
            electric_power=_piecewise_power(power,p,0.,a.electric_output_kw,b.electric_output_kw)  # Eq2/3
            loss_power=_piecewise_power(power,p,ls0,ls_a,ls_b)  # Eq13/14, Pth,sb=0
            if gross:
                aux=_piecewise_power(power,p,p.standby.auxiliary_power_kw,a.auxiliary_power_kw,b.auxiliary_power_kw)*t  # Eq5/6/7
                aux_route='Eq5/6/7_full_auxiliary_interpolation'
            else:
                aux=p.standby.auxiliary_power_kw*interval.standby_hours  # Eq7a
                aux_route='Eq7a_external_standby_only_active_aux_already_in_NET_product'
            recoverable=p.standby.standing_heat_loss_kw*t if p.location=='INT' else 0.  # Eq16/17
        else:
            electric_power=loss_power=aux=recoverable=0.;aux_route='deenergized_external_availability'
        heat=power*t;electric=electric_power*t;loss=loss_power*t
        fuel=math.fsum([heat,electric,loss])  # Eq18/19
        net=electric-aux
        row=dict(id=interval.id,duration_hours=t,requested_heat_kwh=need,
            actual_thermal_output_kw=power,useful_heat_output_kwh=heat,
            unmet_requested_heat_kwh=max(0.,need-heat),electric_output_kwh=electric,
            generation_loss_kwh=loss,fuel_input_kwh=fuel,auxiliary_electricity_kwh=aux,
            net_electric_terminal_kwh=net,positive_net_terminal_kwh=max(net,0.),
            negative_net_terminal_input_kwh=max(-net,0.),recoverable_generation_loss_kwh=recoverable,
            fuel_generation_balance_residual_kwh=fuel-heat-electric-loss,
            auxiliary_equation=aux_route)
        for key,val in row.items():
            if isinstance(val,(int,float)) and not isinstance(val,bool) and not math.isfinite(val):
                raise ValueError('CHP arithmetic produced a nonfinite result: '+key)
        row['gross_electric_output_kwh']=electric if gross else None
        row['net_product_electric_output_kwh']=None if gross else electric
        row['quality']=dict(electric_efficiency=electric/fuel if fuel else None,
            thermal_efficiency=heat/fuel if fuel else None,
            equivalent_full_load_hours=min(1.,heat/(b.thermal_output_kw*t))*t,
            expenditure_factor=fuel/(heat+electric) if heat+electric else None,
            net_power_heat_ratio=net/heat if heat else None)
        rows.append(row)
    keys=[key for key in rows[0] if key.endswith('_kwh') and key not in ('gross_electric_output_kwh','net_product_electric_output_kwh')]
    totals={key:math.fsum(row[key] for row in rows) for key in keys}
    totals['gross_electric_output_kwh']=totals['electric_output_kwh'] if gross else None
    totals['net_product_electric_output_kwh']=None if gross else totals['electric_output_kwh']
    return dict(method=DEMAND_METHOD,role=c.role,device_id=p.device_id,
        source=dict(catalogue='505872',current_repaired_sha256=CURRENT_SOURCE_SHA256,
            historical_sha256=SOURCE_SHA256,selected_equations=['1-24','25-29'],
            clean_pages18_20_read=True,full_standard_implementation=False),
        fuel_code=p.fuel_code,fuel_energy_basis=p.fuel_energy_basis,
        fuel_carrier_conversion='not performed; original source energy basis retained',
        electrical_output_boundary=p.electrical_output_boundary,
        auxiliary_boundary='External input; active auxiliaries never counted twice for NET product data',
        requested_heat_boundary='allocated_generator_side_requirement_not_room_load_or_dispatch_priority',
        total=totals,intervals=rows,recoverable_zone_id=p.recoverable_zone_id,
        test_fuel_input_kw={'chp100_sup0':fuel_a,'chp100_sup100':fuel_b},
        unresolved_source_requests=[],component_arithmetic_checked=True,
        original_sources_authenticated=False,full_controller_or_storage_verified=False,
        PENB_carrier_service_allocation=None,whole_PENB_verified=False,can_issue=False)
