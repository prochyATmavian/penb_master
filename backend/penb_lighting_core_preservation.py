"""Exact source inverse for additive native-daylight/auxiliary ports.

Recovers the entire already reviewed lighting source, not merely a current
observed hash. calculate/occupancy arithmetic is unchanged; all insertions
are explicitly guarded opt-ins. Selected old acceptance still excludes
nonzero standby and multi-region lighting. This proof does not accept the
new geometry, photometry, controls or complete PENB.
"""
import hashlib
from pathlib import Path

BASELINE_SHA256='ee7165cd4b9192e5968e7ac9b5f13a09c29675f02681b1a9327f1fdce5ab34bb'
INVERSE=[('from .penb_daylight_receipt import Receipt\n', ''),
 ('class ReferenceOnlyParameters(Model):\n'
  "    mode: Literal['assessed_as_reference']\n"
  '    source_basis: Basis\n'
  '    maintenance_factor: float = Field(gt=0,le=1)\n'
  "    occupancy_dependency: Literal['forced_one','standard_piecewise']\n"
  "    daylight_method: Literal['declared_factors','explicit_indoor_lux_shortfall']\n"
  '    controls_standby_power_w: float = Field(ge=0,le=1e6)\n'
  '    emergency_charging_power_w: float = Field(ge=0,le=1e6)\n\n\n', ''),
 ('class ProjectLighting(Model):\n    parameters: Parameters | ReferenceOnlyParameters\n',
  'class ProjectLighting(Model):\n    parameters: Parameters\n'),
 ("            actual=self.daylight_factors\n"
  "            reference=self.reference_daylight_factors\n"
  "            if reference is None or (actual is None and not isinstance(self.parameters,ReferenceOnlyParameters)):\n"
  "                raise ValueError('Deklarované projektové činitele vyžadují vlastní zdrojovou řadu FDS/FDC hodnocené i referenční budovy.')\n"
  "            if (actual is not None and actual.purpose!='actual') or reference.purpose!='reference':\n"
  "                raise ValueError('Hodnocená a referenční řada denního světla mají samostatně přiřazený účel.')\n"
  "            actual=actual or reference\n",
  "            if self.daylight_factors is None or self.reference_daylight_factors is None:\n"
  "                raise ValueError('Deklarované projektové činitele vyžadují vlastní zdrojovou řadu FDS/FDC hodnocené i referenční budovy.')\n"
  "            if self.daylight_factors.purpose!='actual' or self.reference_daylight_factors.purpose!='reference':\n"
  "                raise ValueError('Hodnocená a referenční řada denního světla mají samostatně přiřazený účel.')\n"),
 ('getattr(actual.control_point,key)!=getattr(reference.control_point,key)',
  'getattr(self.daylight_factors.control_point,key)!=getattr(self.reference_daylight_factors.control_point,key)'),
 ('zip(actual.hours,reference.hours)):\n                raise ValueError(\'Hodinová',
  'zip(self.daylight_factors.hours,self.reference_daylight_factors.hours)):\n                raise ValueError(\'Hodinová'),
 ('zip(actual.hours,reference.hours)):\n                raise ValueError(\'Společný',
  'zip(self.daylight_factors.hours,self.reference_daylight_factors.hours)):\n                raise ValueError(\'Společný'),
 ("def reference_parameters(parameters, residential):\n"
  "    prescribed=dict(specific_power_w_m2_lx=.032,\n"
  "        light_source_factor=1.7 if residential else 1.1,\n"
  "        constant_illuminance_factor=1.,occupancy_control_factor=1.)\n"
  "    if isinstance(parameters,ReferenceOnlyParameters):\n"
  "        return Parameters(**parameters.model_dump(exclude={'mode'}),**prescribed)\n"
  "    return parameters.model_copy(update=prescribed)\n"
  "\n\n"
  "def project(c:ProjectLighting,profile,weather,area,heat_fraction,reference=False,residential=False):\n"
  "    if isinstance(c.parameters,ReferenceOnlyParameters) and not reference:\n"
  "        raise ValueError('Hodinové osvětlení bez parametrů svítidel vyžaduje referenční výpočet.')\n"
  "    p=reference_parameters(c.parameters,residential) if reference else c.parameters\n",
  "def project(c:ProjectLighting,profile,weather,area,heat_fraction,reference=False,residential=False):\n"
  "    p=c.parameters\n"
  "    if reference:p=p.model_copy(update=dict(specific_power_w_m2_lx=.032,light_source_factor=1.7 if residential else 1.1,\n"
  "        constant_illuminance_factor=1.,occupancy_control_factor=1.))\n"),
 ('class AuxiliaryCalendar(Model):\n'
  '    source_basis:Basis\n'
  '    controls_standby_fractions:list[float]=Field(min_length=8760,max_length=8760)\n'
  '    emergency_charging_fractions:list[float]=Field(min_length=8760,max_length=8760)\n'
  '\n'
  "    @model_validator(mode='after')\n"
  '    def fractions(self):\n'
  '        if any(not 0<=v<=1 for v in self.controls_standby_fractions+self.emergency_charging_fractions):\n'
  "            raise ValueError('Standby/emergency charging calendars require physical fractions0..1 for "
  "every hour.')\n"
  '        return self\n'
  '\n'
  '\n',
  ''),
 ('    auxiliary_calendar: AuxiliaryCalendar | None = Field(default=None,exclude_if=lambda value:value is '
  'None)\n'
  '    native_daylight_preparation: Receipt | None = Field(default=None,\n'
  '        exclude_if=lambda value:value is None,\n'
  "        description='Optional source/context integrity receipt of native F9 geometry preparation; not a "
  "certification or independent acceptance.')\n",
  ''),
 ('        if self.native_daylight_preparation is not None:\n'
  '            from .penb_daylight_radiance import digest\n'
  '            receipt=self.native_daylight_preparation\n'
  "            if self.parameters.daylight_method!='declared_factors' or self.daylight_factors is None or "
  'self.reference_daylight_factors is None:\n'
  "                raise ValueError('Native daylight geometry needs its own actual/reference hourly FDS/FDC "
  "operands.')\n"
  '            if digest(self.daylight_factors)!=receipt.actual_factors_sha256 or '
  'digest(self.reference_daylight_factors)!=receipt.reference_factors_sha256:\n'
  "                raise ValueError('Native daylight operands were modified after geometric calculation.')\n",
  ''),
 ('        if (self.parameters.controls_standby_power_w or self.parameters.emergency_charging_power_w) and '
  'self.auxiliary_calendar is None:\n'
  "            raise ValueError('Nenulové pohotovostní/nouzové příkony vyžadují zdrojové hodinové kalendáře "
  "v auxiliary_calendar.')\n",
  '        if self.parameters.controls_standby_power_w or self.parameters.emergency_charging_power_w:\n'
  "            raise ValueError('Projektový převod zatím nemá provozní kalendáře pohotovostních příkonů; "
  "nenulové příkony vyžadují explicitní samostatnou řadu.')\n"),
 ('        if c.auxiliary_calendar is not None:\n'
  '            '
  'operands.update(controls_standby_fraction=c.auxiliary_calendar.controls_standby_fractions[n],\n'
  '                emergency_charging_fraction=c.auxiliary_calendar.emergency_charging_fractions[n])\n',
  ''),
 ('    if c.auxiliary_calendar is not None:\n'
  "        r['auxiliary_calendar_source_basis']=c.auxiliary_calendar.source_basis.model_dump(mode='json')\n"
  '        '
  "r['auxiliary_reference_policy']='inherit_unlisted_physical_auxiliary_power_and_source_calendar_under_264_Annex1_2'\n",
  ''),
 ('        if c.native_daylight_preparation is not None:\n'
  "            r['native_daylight_preparation']=dict(method=c.native_daylight_preparation.method,\n"
  '                '
  "receipt_sha256=__import__('backend.penb_daylight_radiance',fromlist=['digest']).digest(c.native_daylight_preparation),\n"
  '                '
  'upstream_native_ray_tracing_executed=True,ray_tracing_reexecuted_by_energy_accounting=False,\n'
  '                '
  'source_checksum_is_not_authentication=True,external_daylight_result_physical_accuracy_verified=False)\n',
  '')]


def review(source=None):
    text=(Path(__file__).with_name('penb_lighting.py').read_text() if source is None else source)
    reconstructed=text;counts=[]
    for extended,baseline in INVERSE:
        count=reconstructed.count(extended);counts.append(count)
        if count!=1:return dict(matched=False,reason='additive_source_hunk_changed',hunk_occurrences=counts)
        reconstructed=reconstructed.replace(extended,baseline,1)
    observed=hashlib.sha256(reconstructed.encode()).hexdigest()
    return dict(matched=observed==BASELINE_SHA256,reconstructed_baseline_sha256=observed,
        expected_baseline_sha256=BASELINE_SHA256,hunk_occurrences=counts,
        new_native_or_auxiliary_method_accepted=False,whole_PENB_accepted=False)
