"""Finite source-equivalence proof for the additive temperature selector.

This exact inverse recovers the entire pre-extension source, including all
unchanged equations and input defaults. It cannot approve the air branch or
ignore another code change. The old model serialization omits an absent port.
Reviewed with analytical air circuits and full legacy regression on2026-10-31.
No saved calculation, vendor total or user-supplied PASS is used at runtime.
"""
import hashlib
from pathlib import Path

CONTROL_SOURCE_SHA256 = 'f1cf39cb128dcffd848756ec6000629dfd58f03002e2407bdeabd8fea476e52e'

CHANGES = {'epb_building.py': {'baseline_sha256': 'fc0c4c82fab125f152676b98fcd0262a382719cfd529c2400d0424ecbe07e3cb',
                     'inverse': [('from .penb_temperature_control import operator as '
                                  'control_operator, audit as control_audit\n',
                                  ''),
                                 ('    '
                                  'control=np.array([control_operator(operative[i],z.temperature_control,i) '
                                  'for i,z in enumerate(zones)])\n',
                                  ''),
                                 ('                oh=control@response_h; oc=control@response_c\n',
                                  '                oh=operative@response_h; '
                                  'oc=operative@response_c\n'),
                                 ('                if '
                                  "case.partition_coupling=='annex_d_iterated':surface_operator=penb_surface_iteration.prepare(matrix,owners,partition_interiors,control,gh,gc)\n",
                                  '                if '
                                  "case.partition_coupling=='annex_d_iterated':surface_operator=penb_surface_iteration.prepare(matrix,owners,partition_interiors,operative,gh,gc)\n"),
                                 ('                controlled_temperature=control@actual\n',
                                  '                temperature=operative@actual\n'),
                                 ('                '
                                  'power,controlled_temperature,iterations=thermostat(control@free,oh,oc,lower,upper,available_h,available_c)\n',
                                  '                '
                                  'power,temperature,iterations=thermostat(operative@free,oh,oc,lower,upper,available_h,available_c)\n'),
                                 ('        temperature=(operative@actual if '
                                  'any(z.temperature_control is not None and '
                                  "z.temperature_control.kind=='air' for z in zones) else "
                                  'controlled_temperature)\n',
                                  ''),
                                 ('            '
                                  'shortfall=max(0.,lower[i]-controlled_temperature[i]) if '
                                  'available_h[i]>0 else 0.\n'
                                  '            excess=max(0.,controlled_temperature[i]-upper[i]) '
                                  'if available_c[i]>0 else 0.\n',
                                  '            shortfall=max(0.,lower[i]-temperature[i]) if '
                                  'available_h[i]>0 else 0.\n'
                                  '            excess=max(0.,temperature[i]-upper[i]) if '
                                  'available_c[i]>0 else 0.\n'),
                                 ('                '
                                  '**(dict(controlled_temperature_c=float(controlled_temperature[i])) '
                                  'if z.temperature_control is not None else {}),\n',
                                  ''),
                                 ('        '
                                  '**(dict(temperature_control_audit={z.id:control_audit(z.temperature_control) '
                                  'for z in zones})\n'
                                  '           if any(z.temperature_control is not None for z in '
                                  'zones) else {}),\n',
                                  '')],
                     'reviewed_extended_sha256': '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def'},
 'epb_research.py': {'baseline_sha256': '106b2360c624d05145570100819d7267fe4310a4baed15ecb76e6441c7b56ef6',
                     'inverse': [('from .penb_temperature_control import operator as '
                                  'control_operator, audit as control_audit\n',
                                  ''),
                                 ('    for name in '
                                  "['epb_research.py','epb_ground.py','penb_ground_allocation.py','penb_hourly.py','penb_temperature_control.py','epb_arithmetic.py','models.py'])+json.dumps(RUNTIME,sort_keys=True).encode()).hexdigest()\n",
                                  '    for name in '
                                  "['epb_research.py','epb_ground.py','penb_ground_allocation.py','penb_hourly.py','epb_arithmetic.py','models.py'])+json.dumps(RUNTIME,sort_keys=True).encode()).hexdigest()\n"),
                                 ('    control = control_operator(operative, '
                                  'case.temperature_control)\n'
                                  '\n',
                                  ''),
                                 ('            temperature = float(control @ actual)\n'
                                  '            previous_operative = float(operative @ actual)\n',
                                  '            temperature = float(operative @ actual)\n'
                                  '            previous_operative = temperature\n'),
                                 ('            air_temperature_c=float(actual[0]), '
                                  'radiant_temperature_c=float(2 * operative @ actual - '
                                  'actual[0]),\n'
                                  '            **(dict(controlled_temperature_c=float(control @ '
                                  'actual)) if case.temperature_control is not None else {})))\n',
                                  '            air_temperature_c=float(actual[0]), '
                                  'radiant_temperature_c=float(2 * operative @ actual - '
                                  'actual[0])))\n'),
                                 ('        '
                                  '**(dict(temperature_control_audit=control_audit(case.temperature_control)) '
                                  'if case.temperature_control is not None else {}),\n',
                                  '')],
                     'reviewed_extended_sha256': '2191b1c1235396a56bf314fe5609d3336db92a103306eaf0732603c693697f98'},
 'penb_assessment_models.py': {'baseline_sha256': '6fac6014798dfa84e01eaf2ec02b6905228c90c4283edcca83975cefb93ff0cc',
                               'inverse': [('from .penb_temperature_control import '
                                            'TemperatureControl\n',
                                            ''),
                                           ('    temperature_control: TemperatureControl | None = '
                                            'Field(default=None, exclude_if=lambda v: v is None)\n',
                                            '')],
                               'reviewed_extended_sha256': '6c5acfa5fe992ed0c0364325f391f9dc62aaf592a96c8bd7ed1c91dc2eb15cbd'},
 'penb_hourly.py': {'baseline_sha256': '8cbe068809f5f6945e158f04a6c4bbd46906d45acc80b2bb251f14817448ab91',
                    'inverse': [('from .penb_temperature_control import TemperatureControl, '
                                 'operator as control_operator, audit as control_audit, '
                                 'IMPLEMENTATION_SHA256 as CONTROL_SHA256\n',
                                 ''),
                                ('IMPLEMENTATION_SHA256 = '
                                 'hashlib.sha256(Path(__file__).read_bytes()+ARITHMETIC_SHA256.encode()+TRACE_SHA256.encode()+CONTROL_SHA256.encode()).hexdigest()\n',
                                 'IMPLEMENTATION_SHA256 = '
                                 'hashlib.sha256(Path(__file__).read_bytes()+ARITHMETIC_SHA256.encode()+TRACE_SHA256.encode()).hexdigest()\n'),
                                ('    temperature_control: TemperatureControl | None = '
                                 'Field(default=None, exclude_if=lambda v: v is None)\n',
                                 ''),
                                ('    control = control_operator(operative, '
                                 'case.temperature_control)\n'
                                 '\n',
                                 ''),
                                ('            sensitivity_h = control @ response_h\n'
                                 '            sensitivity_c = control @ response_c\n',
                                 '            sensitivity_h = operative @ response_h\n'
                                 '            sensitivity_c = operative @ response_c\n'),
                                ('        top_free = control @ free\n',
                                 '        top_free = operative @ free\n'),
                                ('        if case.temperature_control is not None:\n'
                                 "            row['controlled_temperature_c'] = float(control @ "
                                 'actual)\n',
                                 ''),
                                ('        '
                                 '**(dict(temperature_control_audit=control_audit(case.temperature_control)) '
                                 'if case.temperature_control is not None else {}),\n',
                                 '')],
                    'reviewed_extended_sha256': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961'},
 'penb_project_adapter.py': {'baseline_sha256': '681a0b691d287c75d05e568291ddc003dcfcf8076ed2186e3e7f944e45e2dbba',
                             'inverse': [('        if use.temperature_control is not None:\n'
                                          "            if use.temperature_control.kind=='air' and "
                                          '(config.heating_emission is not None or '
                                          'config.heating_emission_factor is not None):\n'
                                          "                raise ValueError('Zvolená metoda "
                                          'sdílení používá operativní požadavek; samostatný '
                                          'vzduchový požadavek nelze bez doložené vazby zaměnit za '
                                          "operativní.')\n"
                                          '            '
                                          "raw['temperature_control']=use.temperature_control.model_dump(mode='json')\n"
                                          '            '
                                          "services['zones'][zid]['temperature_control']=use.temperature_control.model_dump(mode='json')\n",
                                          '')],
                             'reviewed_extended_sha256': '8ea59b5a90677e06cc88916faf8b9671a7ff4aa9919db5635d0d72fc46faf5f2'},
 'penb_surface_lag.py': {'baseline_sha256': 'e581c3472bb4afd20eac25f5d8f14234790ac2d286ee6e071866146eeb5f901a',
                         'inverse': [('from .penb_temperature_control import operator as '
                                      'control_operator, audit as control_audit\n',
                                      ''),
                                     ('        '
                                      'internal=internal,radiant=radiant,operative=operative,control=control_operator(operative,z.temperature_control),gain= '
                                      'gain,\n',
                                      '        '
                                      'internal=internal,radiant=radiant,operative=operative,gain= '
                                      'gain,\n'),
                                     ('            '
                                      "free=lu_solve(l['factor'],rhs);top=float(l['control']@free);q=0.;response=l['rh'];gvec=l['gh']\n",
                                      '            '
                                      "free=lu_solve(l['factor'],rhs);top=float(l['operative']@free);q=0.;response=l['rh'];gvec=l['gh']\n"),
                                     ('                '
                                      "q=min(z.heating_capacity_w,(h.heating_setpoint_c-top)/float(l['control']@response))\n",
                                      '                '
                                      "q=min(z.heating_capacity_w,(h.heating_setpoint_c-top)/float(l['operative']@response))\n"),
                                     ('                '
                                      "response=l['rc'];gvec=l['gc'];q=max(-z.cooling_capacity_w,(h.cooling_setpoint_c-top)/float(l['control']@response))\n"
                                      '            '
                                      "actual=free+response*q;current[zid]=actual;rad=float(l['radiant']@actual);top=float(l['operative']@actual);controlled=float(l['control']@actual)\n",
                                      '                '
                                      "response=l['rc'];gvec=l['gc'];q=max(-z.cooling_capacity_w,(h.cooling_setpoint_c-top)/float(l['operative']@response))\n"
                                      '            '
                                      "actual=free+response*q;current[zid]=actual;rad=float(l['radiant']@actual);top=float(l['operative']@actual)\n"),
                                     ('            '
                                      'data[zid]=dict(h=h,q=float(q),top=top,controlled=controlled,rad=rad,ve=float(ve),bridge=float(bridge),external=float(external),\n',
                                      '            '
                                      'data[zid]=dict(h=h,q=float(q),top=top,rad=rad,ve=float(ve),bridge=float(bridge),external=float(external),\n'),
                                     ('                '
                                      "shortfall=max(0.,h.heating_setpoint_c-d['controlled']) if "
                                      'h.heating_enabled and z.heating_capacity_w>0 else 0.\n'
                                      '                '
                                      "excess=max(0.,d['controlled']-h.cooling_setpoint_c) if "
                                      'h.cooling_enabled and z.cooling_capacity_w>0 else 0.\n',
                                      '                '
                                      "shortfall=max(0.,h.heating_setpoint_c-d['top']) if "
                                      'h.heating_enabled and z.heating_capacity_w>0 else 0.\n'
                                      '                '
                                      "excess=max(0.,d['top']-h.cooling_setpoint_c) if "
                                      'h.cooling_enabled and z.cooling_capacity_w>0 else 0.\n'),
                                     ('                    '
                                      "**(dict(controlled_temperature_c=d['controlled']) if "
                                      "locals_[zid]['zone'].temperature_control is not None else "
                                      '{}),\n',
                                      '')],
                         'reviewed_extended_sha256': '8cd805a2001cf13f1698e932ed5872e068d004cd340f5bb4860e1da9590b178a'}}

def legacy_source(name, source):
    source=source.decode() if isinstance(source,bytes) else source
    row=CHANGES.get(name)
    if row is None:return source
    digest=hashlib.sha256(source.encode()).hexdigest()
    if digest==row["baseline_sha256"]:return source
    if digest!=row["reviewed_extended_sha256"]:raise ValueError("unreviewed_temperature_extension:"+name)
    if hashlib.sha256(Path(__file__).with_name("penb_temperature_control.py").read_bytes()).hexdigest()!=CONTROL_SOURCE_SHA256:
        raise ValueError("unreviewed_temperature_operator")
    for new,old in row["inverse"]:
        if source.count(new)!=1:raise ValueError("nonunique_temperature_extension:"+name)
        source=source.replace(new,old,1)
    if hashlib.sha256(source.encode()).hexdigest()!=row["baseline_sha256"]:
        raise ValueError("retained_source_changed:"+name)
    return source
