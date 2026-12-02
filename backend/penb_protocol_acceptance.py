"""Source-bound presentation data for the unsigned PENB protocol.

This module completes arithmetic and presentation mappings, not calculation
method approval.  In particular an hourly active-mode sum is not silently
renamed to ISO monthly gain utilization, and a zero is never a missing input.
The renderer and the specialist's identity/signature remain separate.
"""
from copy import deepcopy
import math

from .penb_normative import CZ_CLASS_LIMITS
from . import penb_equipment_metadata

VERSION = 'penb-protocol-presentation-1'
PROTOCOL_URL = 'https://e-sbirka.gov.cz/sbr-cache/souborove-dokumenty/874753/ORIGINAL/ZOBRAZ/sbcr2020c098z0264p004u002'
GRAPHIC_URL = 'https://e-sbirka.gov.cz/sbr-cache/souborove-dokumenty/874751/ORIGINAL/ZOBRAZ/sbcr2020c098z0264p004u001'
MODE_SOURCE_URL = 'https://deksoft.eu/technicke-forum/technicka-knihovna/story-204'
END_USES = ('heating', 'cooling', 'ventilation', 'humidity', 'dhw', 'lighting')
MODE_KEYS = ('transmission_loss_kwh', 'ventilation_loss_kwh',
             'thermal_bridges_loss_kwh', 'internal_gains_kwh', 'solar_gains_kwh',
             'air_furniture_storage_kwh', 'heating_kwh', 'cooling_kwh')
MONTH_HOURS = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)


def _finite(value, path):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('Chybí konečná číselná hodnota: ' + path)
    return float(value)


def _same(actual, expected, path):
    # Floating summation check, not an acceptance tolerance for physics.
    if not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-7):
        raise ValueError('Nesouhlasí součet vykazovaných energií: ' + path)


def _matrix(raw, path):
    if not isinstance(raw, dict) or not raw:
        raise ValueError('Chybí matice energonositelů a účelů: ' + path)
    result = {}
    for carrier, row in raw.items():
        if not isinstance(row, dict) or set(END_USES) - row.keys():
            raise ValueError('Chybí účel v matici: ' + path + '.' + carrier)
        # Auxiliary energy is already included in the service it supports.
        # It cannot be added again as the statutory "other" column.
        if _finite(row.get('auxiliary', 0), path + '.' + carrier + '.auxiliary') != 0:
            raise ValueError('Samostatná pomocná energie by se započetla dvakrát: ' + path)
        if set(row) - set(END_USES) - {'auxiliary', 'other'}:
            raise ValueError('Neznámý účel v matici: ' + path)
        result[carrier] = {use: _finite(row[use], path + '.' + carrier + '.' + use)
                           for use in END_USES}
        if 'other' in row:
            result[carrier]['other'] = _finite(row['other'], path + '.' + carrier + '.other')
    return result


def _table(matrix, area):
    uses = tuple(END_USES) + (('other',) if any('other' in r for r in matrix.values()) else ())
    by_carrier = {k: math.fsum(r.values()) for k, r in matrix.items()}
    by_use = {u: math.fsum(r.get(u, 0.) for r in matrix.values()) for u in uses}
    total = math.fsum(by_carrier.values())
    return dict(unit='MWh/year', matrix_mwh={k: {u: r.get(u, 0.) / 1000 for u in uses}
                for k, r in matrix.items()}, carrier_mwh={k: v / 1000 for k, v in by_carrier.items()},
                end_use_mwh={k: v / 1000 for k, v in by_use.items()}, total_mwh=total / 1000,
                total_kwh_m2_year=total / area,
                carrier_percent={k: 100 * v / total if total else None for k, v in by_carrier.items()},
                end_use_percent={k: 100 * v / total if total else None for k, v in by_use.items()},
                zero_total_percentages_defined=False if total == 0 else True)


def energy_tables(result, *, hourly_archive=None):
    """Build B/C/D from the existing energy ledger without another simulation.

    C retains export credit explicitly.  Until a source-backed carrier/use
    allocation for that credit exists, a nonzero credit is not hidden inside
    the raw primary matrix or its pie charts.
    """
    area = _finite(result.get('energy_reference_area_m2'), 'energy_reference_area_m2')
    if area <= 0:
        raise ValueError('Energeticky vztažná plocha musí být kladná.')
    s = result['cases']['actual']['systems']
    delivered = _matrix(s.get('carrier_end_uses_kwh'), 'carrier_end_uses_kwh')
    primary = _matrix(s.get('primary_carrier_end_uses_kwh'), 'primary_carrier_end_uses_kwh')
    if set(delivered) != set(primary):
        raise ValueError('Matice dodané a primární energie mají různé energonositele.')
    b, c = _table(delivered, area), _table(primary, area)
    _same(b['total_mwh'] * 1000, _finite(s.get('annual_delivered_kwh'), 'annual_delivered_kwh'), 'B.total')
    for carrier, value in b['carrier_mwh'].items():
        _same(value * 1000, _finite(s['carriers'].get(carrier), 'carriers.' + carrier), 'B.' + carrier)
    for use, value in b['end_use_mwh'].items():
        _same(value * 1000, _finite(s['end_uses'].get(use), 'end_uses.' + use), 'B.' + use)
    credit = _finite(s.get('export_credit_kwh'), 'export_credit_kwh')
    before = _finite(s.get('annual_primary_before_export_kwh'), 'annual_primary_before_export_kwh')
    net = _finite(s.get('annual_nonrenewable_primary_kwh'), 'annual_nonrenewable_primary_kwh')
    _same(c['total_mwh'] * 1000, before, 'C.before_export')
    _same(before - credit, net, 'C.net')
    c.update(matrix_scope='primary_before_export_credit', export_credit_mwh=credit / 1000,
             net_total_mwh=net / 1000, net_total_kwh_m2_year=net / area,
             matrix_is_net_total=credit == 0,
             net_carrier_and_use_allocation_required=credit != 0,
             net_pie_charts_available=credit == 0 and net > 0)
    net_matrix=s.get('net_primary_carrier_end_uses_kwh')
    net_allocation_available=False
    if net_matrix is not None:
        chp=s.get('CHP_annual_physical');national=s.get('CHP_national_accounting');joint=s.get('CHP_PV_composition')
        chp_source=False
        if chp and national and joint:
            from .penb_chp_annual import digest
            chp_source=(joint.get('method')=='source-bound-CHP-first-residual-PV-composition-1'
                and national.get('physical_result_sha256')==digest(chp)
                and chp.get('role')==national.get('role')=='actual')
        new_source=False
        if s.get('renewable_dispatch') is not None:
            from .penb_renewable_project import validate_output
            new_source=validate_output(s)
        elif s.get('stored_photovoltaic_grid_export') is not None:
            from .penb_stored_pv_export import validate_output
            new_source=validate_output(s,hourly_archive=hourly_archive)
        if not s.get('photovoltaic_grid_export') and not chp_source and not new_source:
            raise ValueError('Čistá matice nemá vlastní zdrojově přezkoumanou cestu přetoku.')
        selected=_matrix(net_matrix,'net_primary_carrier_end_uses_kwh')
        if set(selected)!=set(primary) or before==0 and net!=0:
            raise ValueError('Čistá matice nemá přípustnou roční základnu rozdělení E13/E14.')
        ratio=net/before if before else 1.
        for carrier,row in primary.items():
            for use,value in row.items():
                _same(selected[carrier][use],value*ratio,'C.net_allocation.'+carrier+'.'+use)
        gross=deepcopy(c)
        c.update(_table(selected,area))
        _same(c['total_mwh']*1000,net,'C.net_allocated_total')
        c.update(matrix_scope='annual_net_services_AnnexE_proportional_carrier_presentation',
            gross_before_export=gross,matrix_is_net_total=True,
            net_carrier_and_use_allocation_required=False,net_pie_charts_available=net>0,
            annual_net_allocation_ratio=ratio,monthly_net_service_allocation_claimed=False,
            carrier_breakdown_is_proportional_presentation_not_new_weighting_factors=True)
        net_allocation_available=True
    months = s.get('monthly')
    if not isinstance(months, list) or [m.get('month') for m in months] != list(range(1, 13)):
        raise ValueError('Část D vyžaduje všech dvanáct měsíců právě jednou v pořadí.')
    d = []
    summed = {k: {u: 0. for u in row} for k, row in delivered.items()}
    for m in months:
        matrix = _matrix(m.get('carrier_end_uses_kwh'), 'monthly.' + str(m['month']))
        if set(matrix) != set(delivered) or any(set(matrix[k]) != set(delivered[k]) for k in matrix):
            raise ValueError('Měsíční matice nemá stejné položky jako roční matice.')
        row = _table(matrix, area)
        _same(row['total_mwh'] * 1000, _finite(m.get('delivered_kwh'), 'monthly.delivered_kwh'), 'D.total')
        for k, values in matrix.items():
            _same(math.fsum(values.values()), _finite(m['carriers'].get(k), 'monthly.carriers.' + k), 'D.' + k)
            for u, v in values.items():
                summed[k][u] += v
        for u, v in row['end_use_mwh'].items():
            _same(v * 1000, _finite(m['end_uses'].get(u), 'monthly.end_uses.' + u), 'D.' + u)
        d.append(dict(month=m['month'], carrier_mwh=row['carrier_mwh'],
                      end_use_mwh=row['end_use_mwh'], total_mwh=row['total_mwh']))
    for k, row in delivered.items():
        for u, value in row.items():
            _same(summed[k][u], value, 'D.annual.' + k + '.' + u)
    return dict(version=VERSION, source_url=PROTOCOL_URL, source_pages=[2, 3, 4], B=b, C=c,
                D=dict(unit='MWh/month', monthly=d, annual_carrier_mwh=b['carrier_mwh'],
                       annual_end_use_mwh=b['end_use_mwh'], annual_total_mwh=b['total_mwh']),
                data_available=dict(B=True, C=credit == 0 or net_allocation_available, D=True),
                rendered=False, calculation_methods_accepted=False, can_issue=False)


def graphic_data(result):
    """Map actual computed indicators; preserve an unclassified value as such.

    Thresholds use the same classification reference as the existing result,
    not the distinct requirement reference.  Metadata stays in DocumentData;
    no specialist, evidence number, photograph or postal code is synthesized.
    """
    area = _finite(result.get('energy_reference_area_m2'), 'energy_reference_area_m2')
    if area <= 0:
        raise ValueError('Energeticky vztažná plocha musí být kladná.')
    indicators = result['indicators']['actual']
    rows = {}
    for name in ('nonrenewable_primary', 'mean_u', 'delivered') + END_USES:
        row = indicators[name]
        actual = _finite(row.get('actual'), 'indicators.actual.' + name)
        ref = _finite(row.get('reference'), 'indicators.reference.' + name)
        group = {'heating': 'heating_cooling', 'cooling': 'heating_cooling',
                 'dhw': 'dhw_humidity', 'humidity': 'dhw_humidity',
                 'lighting': 'lighting_ventilation', 'ventilation': 'lighting_ventilation'}.get(name, name)
        energy_class = row.get('energy_class')
        if energy_class is not None and energy_class not in tuple('ABCDEFG'):
            raise ValueError('Neznámá klasifikační třída: ' + name)
        rows[name] = dict(value=actual, unit='W/(m2 K)' if name == 'mean_u' else 'kWh/(m2 year)',
                          energy_class=energy_class, reason=row.get('reason'),
                          upper_bounds={letter: limit * ref for letter, limit in
                                        zip('ABCDEF', CZ_CLASS_LIMITS[group])} if ref > 0 else None)
    s = result['cases']['actual']['systems']
    carriers = {k: _finite(v, 'carriers.' + k) for k, v in s['carriers'].items()}
    total = _finite(s.get('annual_delivered_kwh'), 'annual_delivered_kwh')
    _same(math.fsum(carriers.values()), total, 'graphic.delivered')
    rows['heating_need'] = dict(value=_finite(result['cases']['actual']['thermal'].get(
        'annual_heating_need_kwh'), 'annual_heating_need_kwh') / area,
        unit='kWh/(m2 year)', energy_class=None, reason='This indicator has no class scale in the template.')
    return dict(version=VERSION, source_url=GRAPHIC_URL, source_pages=[1], page_format='A4_portrait',
                energy_reference_area_m2=area, indicators=rows,
                carrier_mwh={k: v / 1000 for k, v in carriers.items()},
                carrier_percent={k: 100 * v / total if total else None for k, v in carriers.items()},
                requirement_assessment=deepcopy(result.get('protocol', {}).get('requirement_assessment')),
                metadata_source='protocol.metadata', photograph_required_only_if_available=True,
                specialist_fields_to_leave_blank=['specialist', 'authorization_number', 'contact',
                                                 'enex_record_number', 'issue_date', 'signature'],
                rendered=False, calculation_methods_accepted=False, can_issue=False)


def active_mode_balance(thermal, energy_reference_area_m2):
    """Replay monthly sums of *actual active hours*, retaining signed storage.

    DEK's documented EVO1 reporting convention supports selecting active
    hours.  This is not its EVO2 counterfactual, monthly ISO utilization, or
    proof that aggregated internal/airflow terms supply all template columns.
    """
    area = _finite(energy_reference_area_m2, 'energy_reference_area_m2')
    if area <= 0:
        raise ValueError('Energeticky vztažná plocha musí být kladná.')
    reports = thermal.get('monthly_zone_balance', {}).get('zones')
    if not isinstance(reports, dict) or not reports:
        raise ValueError('Chybí režimové měsíční bilance z hodinového výpočtu.')
    output = {mode: [dict(month=m, zone_hours=0, **{k: 0. for k in MODE_KEYS})
                     for m in range(1, 13)] for mode in ('heating', 'cooling', 'free')}
    maximum_error = 0.
    for zid, months in reports.items():
        if [m.get('month') for m in months] != list(range(1, 13)):
            raise ValueError('Neúplný nebo duplicitní rok režimové bilance zóny: ' + zid)
        for i, m in enumerate(months):
            if m.get('hours') != MONTH_HOURS[i]:
                raise ValueError('Neúplný počet hodin režimové bilance zóny: ' + zid)
            modes = m.get('modes', {})
            if set(modes) != {'heating', 'cooling', 'free'}:
                raise ValueError('Chybí přesné rozlišení vytápění/chlazení/volného režimu.')
            if any(isinstance(v.get('hours'), bool) or not isinstance(v.get('hours'), int) or v['hours'] < 0 for v in modes.values()):
                raise ValueError('Neplatný počet hodin režimu.')
            if sum(v['hours'] for v in modes.values()) != m['hours']:
                raise ValueError('Režimy nepokrývají hodiny měsíce právě jednou.')
            for mode, source in modes.items():
                target = output[mode][i]
                target['zone_hours'] += source['hours']
                for key in MODE_KEYS:
                    target[key] += _finite(source.get(key), zid + '.' + mode + '.' + key)
                error = (source['heating_kwh'] - source['cooling_kwh']
                         + source['internal_gains_kwh'] + source['solar_gains_kwh']
                         - source['transmission_loss_kwh'] - source['ventilation_loss_kwh']
                         - source['thermal_bridges_loss_kwh'] - source['air_furniture_storage_kwh'])
                maximum_error = max(maximum_error, abs(error))
                _same(error, 0., 'E.' + zid + '.' + mode + '.storage_balance')
            for key in MODE_KEYS:
                _same(math.fsum(v[key] for v in modes.values()), _finite(m.get(key), zid + '.' + key), 'E.month.' + key)
    annual = {mode: {key: math.fsum(m[key] for m in rows) for key in MODE_KEYS}
              for mode, rows in output.items()}
    for key in ('heating', 'cooling'):
        full = math.fsum(a[key + '_kwh'] for a in annual.values())
        _same(full, _finite(thermal.get('annual_' + key + '_need_kwh'), 'annual_' + key + '_need_kwh'), 'E.annual.' + key)
    return dict(version=VERSION, source_url=MODE_SOURCE_URL,
                reporting_method='actual_hourly_active_modes_aggregated_by_month',
                monthly=output, annual=annual, unit='kWh',
                heating_need_kwh_m2_year=thermal['annual_heating_need_kwh'] / area,
                cooling_need_kwh_m2_year=thermal['annual_cooling_need_kwh'] / area,
                maximum_storage_balance_error_kwh=maximum_error,
                source_zone_ids=sorted(reports), zone_hours_are_not_building_elapsed_hours=True,
                negative_values_preserved=True, storage_reassigned_to_gains=False,
                utilized_gain_factors_computed=False, counterfactual_run_required_by_this_helper=False,
                missing_template_breakdowns=['heating.people_vs_lighting_and_equipment',
                    'heating.ventilation_vs_infiltration', 'heating.losses_by_envelope_category',
                    'cooling.gross_gains_vs_useful_precooling_losses'],
                template_complete=False, calculation_methods_accepted=False, can_issue=False)


def envelope_table(result):
    """F rows joined by physical element ID; no inferred design temperature.

    Construction U and ground-coupled equivalent U are different quantities.
    A reference ground equivalent is never presented as the construction's
    reference U. The explicit reference construction limit is retained apart
    from the subsequently recomputed equivalent ground U.
    """
    cfg=result['configuration'];actual=result['envelope_actual']
    refs={e['id']:e for e in result.get('envelope_reference',{}).get('elements',[])}
    design=actual.get('design_conditions') or cfg.get('envelope_design') or {}
    from . import penb_report_design_conditions
    temperatures=penb_report_design_conditions.temperatures(result,cfg)
    rows=[]
    curtain_groups={}
    for e in actual.get('elements',[]):
        cid=e.get('construction');construction=cfg['constructions'].get(cid,{})
        selected=result.get('reference_value_audit',{}).get(e['id'],{})
        required=selected.get('required_un20_w_m2k')
        origin='source_checked_selection' if required is not None else 'declared_candidate'
        if required is None:required=cfg.get('reference_un20',{}).get(cid)
        physical=construction.get('u_w_m2k')
        if 'projected_skylight' in e:physical=e['projected_skylight']['u_on_heat_transfer_area_w_m2k']
        if 'curtain_wall' in e:physical=e['curtain_wall']['part_u_w_m2k']
        if physical is None and e['boundary']!='Ground':physical=e.get('u_assessed_w_m2k')
        reference=(refs.get(e['id'],{}).get('u_assessed_w_m2k') if e['boundary']!='Ground' else
            refs.get(e['id'],{}).get('reference_construction_u_w_m2k'))
        missing=[]
        if temperatures.get(e['zone_id']) is None:missing.append('design_indoor_temperature_c')
        if required is None:missing.append('required_un20_w_m2k')
        if reference is None:missing.append('reference_construction_u_w_m2k')
        if physical is None:missing.append('construction_u_w_m2k')
        row=dict(id=e['id'],zone_id=e['zone_id'],construction_id=cid,
            kind=e.get('construction_kind') or construction.get('kind') or cid,
            boundary=e['boundary'],area_m2=e['area_m2'],design_indoor_temperature_c=temperatures.get(e['zone_id']),
            construction_u_w_m2k=physical,required_un20_w_m2k=required,required_value_origin=origin,
            reference_construction_u_w_m2k=reference,ratio_actual_to_reference=physical/reference if physical is not None and reference else None,
            coupled_equivalent_u_w_m2k=e.get('u_assessed_w_m2k') if e['boundary']=='Ground' else None,
            **(dict(projected_skylight=e['projected_skylight']) if 'projected_skylight' in e else {}),
            reduction_b=e.get('reduction_b'),source_ids=e.get('source_ids',[]),missing_fields=missing)
        if 'curtain_wall' in e:
            info=e['curtain_wall'];group=curtain_groups.get(info['id'])
            if 'mixed_door_areas_m2' in info:
                row['mixed_door_areas_m2']=info['mixed_door_areas_m2']
            if group is None:
                section=info.get('section')
                group=dict(id=info['id'],zone_id=e['zone_id'],construction_id=info['id'],kind='curtain_wall',
                    boundary='Outdoors',design_indoor_temperature_c=row['design_indoor_temperature_c'],
                    construction_u_w_m2k=section['u_w_m2k'] if section else info['whole_u_w_m2k'],
                    required_un20_w_m2k=info['technical_limits']['required_un20_w_m2k'],
                    required_value_origin='curtain_wall_CSN_73_0540_2_table_1a',
                    reduction_b=1.,coupled_equivalent_u_w_m2k=None,curtain_wall_parts=[],
                    module_source_basis=info['module_source_basis'],technical_limits=info['technical_limits'])
                if 'u_calculation' in info:
                    group['u_calculation']=info['u_calculation']
                if section:
                    group['curtain_wall_section']=section
                curtain_groups[info['id']]=group
                rows.append(group)
            group['curtain_wall_parts'].append(row)
        else:
            rows.append(row)
    for group in curtain_groups.values():
        parts=group['curtain_wall_parts']
        area=math.fsum(part['area_m2'] for part in parts)
        reference=(math.fsum(part['area_m2']*part['reference_construction_u_w_m2k'] for part in parts)/area
            if all(part['reference_construction_u_w_m2k'] is not None for part in parts) else None)
        group.update(area_m2=area,reference_construction_u_w_m2k=reference,
            ratio_actual_to_reference=group['construction_u_w_m2k']/reference if reference else None,
            source_ids=[ident for part in parts for ident in part['source_ids']],
            missing_fields=sorted(set().union(*(part['missing_fields'] for part in parts))))
    return dict(version=VERSION,source_url=PROTOCOL_URL,source_pages=[6],rows=rows,
        area_m2=actual.get('area_m2'),mean_u_w_m2k=actual.get('mean_u_w_m2k'),
        thermal_bridge_delta_u=actual.get('thermal_bridge_delta_u',cfg.get('thermal_bridge_delta_u')),
        thermal_bridges_w_k=actual.get('thermal_bridges_w_k'),
        **(dict(coupled_thermal_bridge_paths=actual['coupled_thermal_bridge_paths'],
            reference_thermal_bridges_w_k_by_purpose={role:envelope['thermal_bridges_w_k']
                for role,envelope in result['envelope_references_by_purpose'].items()})
            if 'coupled_thermal_bridge_paths' in actual else {}),
        **(dict(thermal_bridge_omission_audit=actual['thermal_bridge_omission_audit'])
            if 'thermal_bridge_omission_audit' in actual else {}),
        complete_row_data=bool(rows) and not any(r['missing_fields'] for r in rows),
        calculation_methods_accepted=False,can_issue=False)


def lighting_rows(result):
    """Report the active lighting inputs without reviving ignored legacy ones.

    ProjectLighting replaces the legacy constant daylight/source branch in
    compile_project. A daylight factor in percent is not that branch's
    dimensionless constant multiplier and must retain its actual meaning.
    """
    from .penb_lighting import Parameters, ReferenceOnlyParameters, reference_parameters
    from .penb_lighting_basis import ReferenceLightingBasis
    from .penb_future_fitout import LAW, raw_reference

    def reporting_parameters(spec, use_reference, residential):
        raw=spec['parameters']
        if not use_reference:
            return deepcopy(raw)
        model=ReferenceOnlyParameters if raw.get('mode')=='assessed_as_reference' else Parameters
        return reference_parameters(model.model_validate(raw),residential).model_dump(mode='json')

    rows=[]
    documentary=penb_equipment_metadata.reporting_records(result['configuration']).get('lighting',{})
    for zid,use in result['configuration']['zones'].items():
        explicit=use.get('lighting_hourly')
        user_decision=use.get('lighting_user_decision_basis')
        new_building_no_spec=use.get('lighting_new_building_no_spec_basis')
        future_lighting=raw_reference(use,'lighting')
        use_reference_lighting=user_decision is not None or new_building_no_spec is not None or future_lighting is not None
        reference_residential=use['residential'] if use_reference_lighting else False
        record=documentary.get(zid)
        row=dict(zone_id=zid,hourly_method_audit=deepcopy(result.get('lighting_audit',{}).get(zid)),
            **{key:record.get(key) if record else None for key in penb_equipment_metadata.LIGHTING_FIELDS},
            equipment_source_basis=deepcopy(record['source_basis']) if record else None,
            optional_reporting_fields=dict(installed_input_kw=dict(required_by_reviewed_G_template=False,
                available=record is not None and record.get('installed_input_kw') is not None)),
            metadata_changes_lighting_calculation=False,
            average_required_illuminance_origin='explicit_documentary_value' if record and record.get('average_required_illuminance_lx') is not None else 'missing_not_inferred_from_hourly_profile',
            not_compared_to_model_full_load_where_unknown=True)
        if use.get('lighting_regions')is not None:
            from shapely.geometry import Polygon
            regions=use['lighting_regions'];areas=[Polygon(r['polygon_xy_m'],r['holes_xy_m']).area for r in regions]
            params=[reporting_parameters(r['lighting'],use_reference_lighting,reference_residential) for r in regions]
            row.update(active_choice='source_control_regions',
                lighting_w_m2_lx=sum(a*p['specific_power_w_m2_lx']for a,p in zip(areas,params))/sum(areas),
                source_factor=None,daylight_factor=None,daylight_method='separate_actual_control_regions_before_energy_sum',
                unshaded_daylight_factor_percent=None,shading_multiplier=None,absence_method=None,constant_absence_factor=None,
                occupancy_dependency=None,occupancy_control_factor=None,maintenance_factor=None,constant_illuminance_factor=None,
                controls_standby_power_w=sum(p['controls_standby_power_w']for p in params),
                emergency_charging_power_w=sum(p['emergency_charging_power_w']for p in params),
                source_basis=None,daylight_basis=None,
                control_regions=[dict(id=r['id'],area_m2=a,source_basis=deepcopy(r['source_basis']),
                    parameters=p)for r,a,p in zip(regions,areas,params)],
                ignored_legacy_inputs={key:use[key]for key in ['lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor']})
        elif explicit is None:
            row.update(active_choice='legacy_constant',lighting_w_m2_lx=use['lighting_w_m2_lx'],
                source_factor=use['lighting_source_factor'],daylight_factor=use['lighting_daylight_factor'],
                daylight_method='constant_multiplier',unshaded_daylight_factor_percent=None,
                shading_multiplier=None,absence_method=None,constant_absence_factor=None,
                occupancy_dependency=None,occupancy_control_factor=None,maintenance_factor=None,
                constant_illuminance_factor=None,controls_standby_power_w=None,emergency_charging_power_w=None,
                source_basis=None,daylight_basis=None,ignored_legacy_inputs=None)
        else:
            p=reporting_parameters(explicit,use_reference_lighting,reference_residential)
            row.update(active_choice='explicit_hourly',lighting_w_m2_lx=p['specific_power_w_m2_lx'],
                source_factor=p['light_source_factor'],daylight_factor=None,
                daylight_method=p['daylight_method'],
                unshaded_daylight_factor_percent=explicit.get('unshaded_daylight_factor_percent'),
                shading_multiplier=deepcopy(explicit.get('shading_multiplier')),
                absence_method=explicit['absence_method'],constant_absence_factor=explicit['constant_absence_factor'],
                occupancy_dependency=p['occupancy_dependency'],occupancy_control_factor=p['occupancy_control_factor'],
                maintenance_factor=p['maintenance_factor'],constant_illuminance_factor=p['constant_illuminance_factor'],
                controls_standby_power_w=p['controls_standby_power_w'],emergency_charging_power_w=p['emergency_charging_power_w'],
                source_basis=deepcopy(p['source_basis']),daylight_basis=deepcopy(explicit['daylight_basis']),
                ignored_legacy_inputs={key:use[key] for key in ['lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor']})
            supplied=explicit.get('reference_daylight_factors' if use_reference_lighting else 'daylight_factors')
            if supplied is not None:
                row['supplied_daylight_factors']={key:deepcopy(value) for key,value in supplied.items() if key!='hours'}
                row['supplied_daylight_factors']['hours_count']=len(supplied['hours'])
                reference_supplied=explicit['reference_daylight_factors']
                row['reference_supplied_daylight_factors']={key:deepcopy(value) for key,value in reference_supplied.items() if key!='hours'}
                row['reference_supplied_daylight_factors']['hours_count']=len(reference_supplied['hours'])
                row['daylight_quantity_definition']='hourly coefficient=t_D×(1−F_D,S×F_D,C)+t_N; t_D/t_N are operating fractions before FD/FO/FC, FDS/FDC dimensionless, not D in percent'
        if use_reference_lighting:
            selection=ReferenceLightingBasis(lighting_user_decision_basis=user_decision,
                lighting_new_building_no_spec_basis=new_building_no_spec)
            row.update(selection.reference_lighting_audit(),lighting_w_m2_lx=.032,
                source_factor=1.7 if reference_residential else 1.1,
                occupancy_control_factor=1.,constant_illuminance_factor=1.)
            if future_lighting:
                row.update(future_fitout_source_basis=deepcopy(future_lighting['source_basis']),source_locator=LAW)
            if row['light_source_type'] is None:
                row['light_source_type']='Referenční osvětlovací soustava dle vyhlášky'
        row['present']=row['lighting_w_m2_lx']>0 or bool(row.get('controls_standby_power_w')or row.get('emergency_charging_power_w'))
        row['not_applicable_reason']=None if row['present'] else 'Active lighting branch explicitly has zero lamp and auxiliary power.'
        row['missing_fields']=[key for key in penb_equipment_metadata.REQUIRED_LIGHTING_FIELDS if row[key] is None] if row['present'] else []
        rows.append(row)
    return rows


def ventilation_rows(result, *, records=None):
    """Report the selected actual ventilation operand, never an unused scalar.

    A nominal passive-core efficiency is distinct from the legal annual
    reference parameter. An externally prescribed supply series has no
    implied scalar efficiency; absence of that input must remain None.
    """
    from .penb_passive_heat_recovery import PassiveBalancedHeatRecovery
    from .penb_supply_air import PrescribedPassiveSupplyProfile
    from .penb_future_fitout import raw_reference
    cfg=result['configuration']
    if records is None:records=penb_equipment_metadata.reporting_records(cfg)
    rows=[]
    for zid,use in cfg['zones'].items():
        passive=use.get('passive_balanced_heat_recovery')
        prescribed=use.get('ventilation_supply_profile')
        if passive is not None and prescribed is not None:
            raise ValueError('Vykázání ZZT nesmí sloučit prediktivní komponentu a předepsaný přívod.')
        scalar=_finite(use['heat_recovery_efficiency'],'zones.'+zid+'.heat_recovery_efficiency')
        if not 0<=scalar<=1:raise ValueError('Deklarovaná skalární účinnost ZZT musí být0 až1.')
        choice='legacy_scalar';label='Deklarovaná skalární účinnost ZZT'
        nominal=None;legacy=scalar;source=None;applicability=None;ignored=None
        limitation=None
        future=raw_reference(use,'ventilation')
        fan=future['fan_design'] if future else records.get('ventilation',{}).get(zid,{})
        if future:
            choice='assessed_fitout_reference';label='Referenční roční účinnost ZZT pro budoucí soustavu'
            legacy=0. if use['residential'] else .3
            ignored=scalar;source=future['source_basis']
        elif passive is not None:
            component=PassiveBalancedHeatRecovery.model_validate(passive)
            choice='predictive_passive_component';label='Jmenovitá/návrhová η pasivní komponenty'
            nominal=component.design_temperature_efficiency;legacy=None;ignored=scalar
            source=component.source_basis.model_dump(mode='json')
            applicability=component.applicability_basis.model_dump(mode='json')
            limitation='Návrhová účinnost komponenty v doloženém omezeném režimu; nejde o roční referenční ηH ani o přijetí celé metody M5-6.'
        elif prescribed is not None:
            profile=PrescribedPassiveSupplyProfile.model_validate(prescribed)
            if profile.role!='actual' or profile.zone_id!=zid:
                raise ValueError('Vykázání předepsaného přívodu vyžaduje skutečnou zónu a její ID.')
            choice='externally_prescribed_supply';label='Předepsaná teplota přívodu; η nezadána'
            legacy=None;ignored=scalar
            source=profile.source_basis.model_dump(mode='json')
            applicability=profile.applicability_basis.model_dump(mode='json')
            limitation='Z předepsané hodinové teploty přívodu se jmenovitá ani roční účinnost ZZT neodvozuje.'
        rows.append(dict(zone_id=zid,present=use['mechanical_ventilation'],
            sfp_ws_m3=1500. if future else use['fan_sfp_ws_m3'],
            fan_count=fan['fan_count'] if future else use['fan_count'],
            declared_heat_recovery_efficiency=legacy,
            heat_recovery_active_choice=choice,heat_recovery_parameter_label=label,
            nominal_component_heat_recovery_efficiency=nominal,
            heat_recovery_source_basis=deepcopy(source),heat_recovery_applicability_basis=deepcopy(applicability),
            ignored_legacy_heat_recovery_efficiency=ignored,heat_recovery_limitation=limitation,
            nominal_flow_m3_h=fan.get('nominal_flow_m3_h'),
            equipment_source_basis=deepcopy(fan.get('source_basis')),
            missing_fields=['nominal_flow_m3_h'] if use['mechanical_ventilation'] and not fan else []))
    return rows


def systems_table(result):
    """G's available inputs/results, with explicit absent nameplate fields.

    A declared seasonal factor is a legitimate input. It does not require
    reconstructing a compressor map. Installed power is not inferred from
    a thermal peak, annual energy, source share or available capacity.
    """
    from .penb_future_fitout import LocalSupplementalHeating, cooling_parameters, raw_reference
    cfg=result['configuration'];s=result['cases']['actual']['systems']
    thermal=result['cases']['actual']['thermal'];rows=[]
    records=penb_equipment_metadata.reporting_records(cfg)
    equipment=penb_equipment_metadata.source_rows(cfg,records)
    if cfg.get('renewable_hub')is not None:
        from .penb_renewable_project import equipment_rows,validate_output
        validate_output(s)
        equipment=equipment_rows(cfg,s,equipment)
    fitout_heat_water=s.get('fitout_heat_water_by_zone',{})
    solar_book=s.get('solar_thermal') or {}
    solar_fitout=solar_book.get('future_service_ports',{})
    solar_connections=solar_book.get('input',{}).get('project_connections') or {}
    shared_fitout_heat=s.get('fitout_shared_ahu_heating_plant')
    shared_config=cfg.get('shared_heating_dhw_supply') or {}
    primary_shared=next(iter(shared_config.get('sources',[])),{})
    joint_design=primary_shared.get('simultaneous_heat_pump')
    curve_pump=joint_design or primary_shared.get('alternating_heat_pump')
    if curve_pump is not None:
        sid=primary_shared['id']
        dispatch=s.get('shared_heating_dhw_dispatch') or {}
        source_audit=next((item for item in dispatch.get('sources',[]) if item['id']==sid),None)
        if (source_audit is None or dispatch.get('service_priority')!='dhw_first'
                or not dispatch.get('shared_device_time_counted_once') or source_audit['maximum_hourly_runtime'] > 1.+1e-9):
            raise ValueError('Část G vyžaduje doložený společný časový rozpočet TČ.')
        if joint_design is not None:
            from .penb_shared_supply import Source

            joint_evidence = Source.model_validate(primary_shared).simultaneous_heat_pump.joint_evidence()
            joint=source_audit.get('joint_operation',{})
            if (joint.get('method')!=joint_design['method'] or any(joint.get(key)!=value for key,value in joint_evidence.items())
                    or not math.isclose(joint['electricity_kwh'],math.fsum(joint['electricity_by_service_kwh'].values()),
                        rel_tol=1e-10,abs_tol=1e-8)
                    or not math.isclose(source_audit['active_hours'],joint['hours']+math.fsum(
                        row['active_hours'] for row in source_audit['services'].values()),rel_tol=1e-10,abs_tol=1e-8)):
                raise ValueError('Část G vyžaduje společný zkušební režim a jediný účet času a elektřiny kompresoru.')
        equipment_row=next(row for row in equipment if row['branch']=='shared_heating_dhw_supply' and row['source_id']==sid)
        for use in ('heating','dhw'):
            profile=curve_pump[use]
            calculated=source_audit['services'][use]
            detail=calculated.get('equipment_calculation') or {}
            output, electric=calculated['useful_output_kwh'],calculated['carrier_input_kwh']
            factor=output/electric if electric else None
            if (detail.get('method')!=curve_pump['method']
                    or detail.get('performance_map_basis')!=profile['performance_map']['source_basis']
                    or detail.get('operating_conditions_basis')!=profile['performance_at_actual_conditions_basis']
                    or calculated['performance']!=factor):
                raise ValueError(f'Část G neodpovídá výkonovým podkladům společného TČ pro {use}.')
            equipment_row['generation_factors'][use]=factor
            equipment_row['generation_factor_origins'][use]=('hourly_simultaneous_heat_pump_annual_balance'
                if joint_design else 'hourly_alternating_heat_pump_annual_balance')
    local_heating=s.get('fitout_local_supplemental_heating', {})
    local_designs={zid: {item['id']: LocalSupplementalHeating.model_validate(item)
        for item in future['local_supplemental_heating']} for zid, zone in cfg['zones'].items()
        if (future:=raw_reference(zone,'heating')) and future.get('local_supplemental_heating')}
    if local_heating.keys() != local_designs.keys():
        raise ValueError('Chybí soustavový účet lokálního doplňkového vytápění.')
    local_equipment=[]
    local_water_by_zone={}
    for zid, designs in local_designs.items():
        if local_heating[zid].keys() != designs.keys():
            raise ValueError(f'{zid}: lokální zdroje tepla v části G neodpovídají doloženému seznamu.')
        for sid, design in designs.items():
            row=local_heating[zid][sid]
            basis=design.source_basis.model_dump(mode='json')
            exchanger=design.water_exchanger
            nominal=design.nominal_room_output_kw
            generation=design.seasonal_efficiency_lhv
            origin='documented_seasonal_direct_heat_LHV'
            source_path=f'zones.{zid}.future_fitout.services.heating.local_supplemental_heating[{sid}]'
            if exchanger is None:
                produced=row['useful_need_kwh']
                recipients={zid:row}
                kind='local_room_heater'
                source_path+='.nominal_room_output_kw'
            else:
                nominal+=exchanger.nominal_water_output_kw
                generation=exchanger.combustion_efficiency_lhv
                origin='EN15316_4_8_Eq77_total_air_and_water_LHV'
                produced=row['generator_output_kwh']
                recipients=row['by_zone']
                kind='local_hydronic_stove'
                source_path+=' (jmenovitý výkon do místnosti a vody)'
                if (set(recipients)!={zid,*exchanger.water_fraction_by_zone}
                        or row['water_exchanger_basis']!=exchanger.source_basis.model_dump(mode='json')
                        or row['method']!=exchanger.method
                        or not math.isclose(row['water_generator_output_kwh'],
                            row['room_heat_kwh'] * exchanger.nominal_water_output_kw / design.nominal_room_output_kw,
                            rel_tol=1e-10, abs_tol=1e-8)
                        or not math.isclose(produced,row['room_heat_kwh']+row['water_generator_output_kwh'],rel_tol=1e-10,abs_tol=1e-8)
                        or not math.isclose(row['useful_need_kwh'],math.fsum(v['useful_need_kwh'] for v in recipients.values()),
                            rel_tol=1e-10,abs_tol=1e-8)):
                    raise ValueError(f'{zid}/{sid}: část G vyžaduje uzavřenou bilanci výměníku po zónách.')
                for receiver, item in recipients.items():
                    water_heat=item['water_generator_output_kwh']
                    room_heat=row['room_heat_kwh'] if receiver==zid else 0.
                    terminal=raw_reference(cfg['zones'][receiver],'heating')
                    distribution=1. if terminal['heating_design']['distribution_boundary']=='outside' else .9
                    expected_useful=room_heat+water_heat*distribution*.88
                    if (not math.isclose(item['room_heat_kwh'],room_heat,rel_tol=1e-10,abs_tol=1e-8)
                            or not math.isclose(item['useful_need_kwh'],expected_useful,rel_tol=1e-10,abs_tol=1e-8)
                            or water_heat<0. or receiver not in exchanger.water_fraction_by_zone and water_heat!=0.):
                        raise ValueError(f'{receiver}/{sid}: užitečné teplo výměníku neodpovídá předání a ztrátám větve.')
                    if receiver in exchanger.water_fraction_by_zone:
                        local_water_by_zone[receiver]=local_water_by_zone.get(receiver,0.)+water_heat
                terminal_water = math.fsum(v['water_generator_output_kwh'] for v in recipients.values())
                buffer = exchanger.buffer
                if buffer is None:
                    if not math.isclose(row['water_generator_output_kwh'],terminal_water,rel_tol=1e-10,abs_tol=1e-8):
                        raise ValueError(f'{zid}/{sid}: výstup výměníku se neshoduje s vodou předanou koncovým větvím.')
                else:
                    book = row.get('water_buffer',{})
                    if (book.get('design_sha256')!=buffer.digest() or book.get('hours')!=8760
                            or book.get('storage_id')!=buffer.layout.store.physical_store_id
                            or book.get('ambient_temperature_mode')!=buffer.ambient_temperature_mode
                            or book.get('charge_control_resolution')!=buffer.charge_control_resolution
                            or book.get('method')!=buffer.layout.method or book.get('surplus_control')!=buffer.surplus_control):
                        raise ValueError(f'{zid}/{sid}: část G vyžaduje doložený zásobník kamen a jeho celý roční účet.')
                    charged, rejected, withdrawn, loss, stock_change = (book[key] for key in (
                        'charged_water_kwh','rejected_water_kwh','delivered_water_kwh','signed_storage_loss_kwh','stored_energy_change_kwh'))
                    close = lambda x,y:math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-8)
                    expected_pumps = dict(charge=charged/exchanger.nominal_water_output_kw*buffer.charge_pump_kw,
                        delivery=withdrawn/buffer.delivery_power_kw*buffer.delivery_pump_kw,
                        rejection=rejected/buffer.external_rejection_kw*buffer.external_rejection_auxiliary_kw
                            if buffer.external_rejection_kw else 0.)
                    initial = book['initial_layer_temperatures_c']; final = book['final_layer_temperatures_c']
                    if (len(initial)!=len(buffer.layout.store.layers_bottom_to_top) or len(final)!=len(initial)
                            or any(not math.isclose(a,b,rel_tol=0.,abs_tol=1e-8) for a,b in zip(initial,final,strict=True))
                            or not close(stock_change,math.fsum(c*(b-a) for c,a,b in zip(buffer.layout.store.capacities(),initial,final,strict=True)))
                            or not close(charged+rejected,row['water_generator_output_kwh']) or not close(withdrawn,terminal_water)
                            or not close(charged,withdrawn+loss+stock_change) or min(charged,rejected,withdrawn)<0.
                            or not close(book['recoverable_loss_kwh'],loss*buffer.layout.store.recoverable_fraction)
                            or (buffer.external_rejection_kw==0. and rejected!=0.)
                            or any(not close(book['auxiliary_by_port_kwh'][key],value) for key,value in expected_pumps.items())):
                        raise ValueError(f'{zid}/{sid}: ztráty, odvedený přebytek a pomocná energie zásobníku neuzavírají část G.')
            if ((row['source_basis'], row['category'], row['carrier'], row['nominal_output_kw'],
                    row['generation_efficiency'], row['maximum_annual_fraction']) !=
                    (basis, design.category, design.carrier, nominal, generation, design.maximum_annual_fraction)
                    or not math.isclose(row['generator_input_kwh'] * generation, produced, rel_tol=1e-10, abs_tol=1e-8)
                    or any(not 0. <= v['useful_need_kwh'] <= design.maximum_annual_fraction * v['zone_terminal_need_kwh'] + 1e-8
                        for v in recipients.values())):
                raise ValueError(f'{zid}/{sid}: bilance lokálního zdroje neodpovídá doloženým vstupům a tabulce A.1.')
            local_equipment.append(dict(branch='fitout_local_supplemental_heating',source_id=sid,
                binding_id=f'fitout_local_supplemental_heating:{zid}/{sid}',services=['heating'],
                kind=kind,carrier=design.carrier,nominal_output_kw=nominal,
                nominal_output_origin='explicit_documentary_record',source_basis=basis,
                nominal_output_source_path=source_path,generation_factors=dict(heating=generation),
                generation_factor_origins=dict(heating=origin),missing_fields=[]))
    terminal_water={zid: row['local_water_generator_output_kwh'] for zid, row in
        (shared_fitout_heat or {}).get('terminals_by_zone',{}).items() if 'local_water_generator_output_kwh' in row}
    if terminal_water.keys()!=local_water_by_zone.keys() or any(not math.isclose(terminal_water[zid],heat,
            rel_tol=1e-10,abs_tol=1e-8) for zid,heat in local_water_by_zone.items()):
        raise ValueError('Teplo z výměníků se neshoduje s odběrem společných koncových větví v části G.')
    shared_cold=s.get('fitout_shared_ahu_cooling_plants',{})
    expected_cold={zid: future['shared_ahu_cooling'] for zid,zone in cfg['zones'].items()
        if (future:=raw_reference(zone,'cooling')) and future.get('shared_ahu_cooling')}
    consumed_cold={zid: (sid,row['source_basis']) for sid,plant in shared_cold.items()
        for zid,row in plant['terminals_by_zone'].items()}
    if consumed_cold != {zid: (design['source_ids']['actual'],design['source_basis']) for zid,design in expected_cold.items()}:
        raise ValueError('Chybí vypočtená bilance koncových zařízení připojených ke společnému zdroji chladu VZT.')
    shared_cooling_rows=[];total_cooling_useful=None
    shared_storage_humidity=[]
    if shared_cold:
        from .penb_fitout_shared_cooling import report_rows
        ports=s['active_systems_source_ports']['active_AHU']['zones']
        total_cooling_useful=thermal['annual_cooling_need_kwh']+math.fsum(
            row['annual']['coil_cooling_by_service_kwh']['cooling'] for row in ports.values())
        shared_cooling_rows=report_rows(shared_cold,total_cooling_useful)
        nameplates = {}
        for group_id, plant in shared_cold.items():
            declarations = [design for design in expected_cold.values() if design['source_ids']['actual'] == group_id]
            storage = plant.get('storage_dispatch')
            storage_design = declarations[0].get('actual_storage')
            if storage is not None or storage_design is not None:
                from .penb_fitout_cold_storage import digest, SharedColdWaterStorage

                if storage is None or storage_design is None or any(
                        design.get('actual_storage') != storage_design for design in declarations):
                    raise ValueError('Chybí shodný doklad a roční výpočet společného zásobníku chladu.')
                declared = SharedColdWaterStorage.model_validate(storage_design)
                actual_generation = declarations[0].get('actual_generation')
                declared_ids = ([unit['source_id'] for unit in actual_generation['sources_in_priority_order']]
                    if actual_generation else [declared.compressor_id])
                if actual_generation and (storage.get('source_ids')!=declared_ids
                        or storage.get('source_attribution_basis')!=storage_design['source_attribution_basis']
                        or storage.get('generation_method')!=actual_generation['method']
                        or 'generation_sources' not in plant):
                    raise ValueError('Roční účet zásobníku nedokládá pořadí a původ chladu všech kompresorů.')
                if (storage['storage_design_sha256'] != digest(declared)
                        or storage['source_basis'] != storage_design['source_basis']
                        or storage['storage_id'] != declared.product.id or storage['compressor_id'] != declared.compressor_id
                        or storage['method'] != declared.method or plant['method'] != declared.method
                        or plant['source_count'] != len(declared_ids) or storage['cyclic_state_closed'] is not True
                        or not math.isclose(storage['initial_cooling_stock_kwh'], storage['terminal_cooling_stock_kwh'], abs_tol=1e-8)
                        or not math.isclose(plant['generator_extraction_kwh'], storage['totals']['delivered_cooling_kwh'], abs_tol=1e-8)
                        or not math.isclose(plant['electricity_kwh'], math.fsum(storage['annual_electricity_by_port_kwh'].values()), abs_tol=1e-8)):
                    raise ValueError('Bilance společného zásobníku chladu v části G neodpovídá doložené soustavě.')
                split = storage.get('service_allocation')
                if split is not None or declared.mixed_service_basis is not None:
                    from .penb_cold_storage_services import METHOD

                    if (split is None or declared.mixed_service_basis is None or split['method']!=METHOD or split['hours']!=8760
                            or split['source_basis']!=declared.mixed_service_basis.model_dump(mode='json')
                            or not math.isclose(split['humidity_input_kwh'],plant['ahu_input_kwh']-plant['ahu_cooling_input_kwh'],abs_tol=1e-8)
                            or not math.isclose(split['humidity_header_kwh'],plant['ahu_extraction_kwh']-plant['ahu_cooling_extraction_kwh'],abs_tol=1e-8)
                            or not math.isclose(split['humidity_coil_useful_kwh'],plant['ahu_useful_kwh']-plant['ahu_cooling_useful_kwh'],abs_tol=1e-8)
                            or not 0.<=split['humidity_generation_kwh']<=storage['totals']['required_generator_extraction_kwh']+1e-8):
                        raise ValueError('Část G nemá uzavřený účet elektřiny a tepla pro odvlhčování ze společného zásobníku.')
                    shared_storage_humidity.append(dict(plant_id=group_id,storage_id=storage['storage_id'],
                        source_ids=declared_ids,**deepcopy(split),missing_fields=[]))
            if 'generation_sources' in plant:
                actual = declarations[0]['actual_generation']
                installed = {entry['source_id']: entry.get('nameplate') for entry in actual['sources_in_priority_order']}
                reported = {sid: entry['nameplate'] for sid, entry in plant['generation_sources'].items()}
                if installed != reported or (storage is None and plant['method'] != actual['method']) or plant['source_count'] != len(installed):
                    raise ValueError('Jednotlivé chladicí zdroje v části G neodpovídají doloženému zapojení.')
                if storage is not None:
                    amounts = [*plant['generation_sources'].values(),plant['ambient_storage_delivery']]
                    production_key = 'total_extraction_kwh' if 'total_extraction_kwh' in amounts[0] else 'cooling_extraction_kwh'
                    electricity_key = 'total_electricity_kwh' if 'total_electricity_kwh' in amounts[0] else 'cooling_electricity_kwh'
                    checks = {production_key:storage['totals']['required_generator_extraction_kwh'],
                        'header_delivery_kwh':storage['totals']['delivered_cooling_kwh'],electricity_key:plant['electricity_kwh'],
                        'compressor_electricity_kwh':storage['annual_electricity_by_port_kwh']['compressor'],
                        'source_controls_kwh':storage['annual_electricity_by_port_kwh']['external_controls'],
                        'generation_pump_kwh':storage['annual_electricity_by_port_kwh']['generation_pump'],
                        'distribution_pump_kwh':storage['annual_electricity_by_port_kwh']['distribution_pump']}
                    if any(not math.isclose(math.fsum(row[key] for row in amounts),expected,rel_tol=1e-10,abs_tol=1e-8)
                            for key,expected in checks.items()):
                        raise ValueError('Účet zdrojů a čerpadel v části G neuzavírá společný zásobník chladu.')
                    if split and not math.isclose(math.fsum(row[electricity_key]-row['cooling_electricity_kwh'] for row in amounts),
                            split['humidity_input_kwh'],rel_tol=1e-10,abs_tol=1e-8):
                        raise ValueError('Účet kompresorů v části G nesouhlasí s elektřinou odvlhčování.')
                nameplates.update(installed)
            else:
                nameplate = plant.get('nameplate')
                if nameplate and not any(design.get('nameplate') == nameplate for design in declarations):
                    raise ValueError('Jmenovitý výkon společného zdroje chladu neodpovídá zadanému podkladu.')
                nameplates[storage['compressor_id'] if storage else group_id] = nameplate
        for row in shared_cooling_rows:
            if row['kind']=='ambient_storage_transfer':
                continue
            sid=row['id'];nameplate=nameplates[sid]
            equipment.append(dict(branch='active_systems.shared_cooling',source_id=sid,
                binding_id='active_systems.shared_cooling:'+sid,services=['cooling'],kind=row['kind'],carrier='electricity',
                nominal_output_kw=row['nominal_output_kw'],nominal_output_origin='explicit_documentary_record' if nameplate else 'missing',
                source_basis=deepcopy(nameplate['source_basis']) if nameplate else None,
                generation_factors=dict(cooling=row['generation_factor']),generation_factor_origins=dict(cooling='annual_shared_source_balance'),
                missing_fields=[] if nameplate else ['nominal_output_kw']))
    definitions=[('heating',cfg['heating'],any(z['heating_enabled'] for z in cfg['zones'].values()) and cfg['heating']['kind']!='none'),
        ('dhw',cfg['hot_water']['generator'],cfg['hot_water']['enabled']),
        ('cooling',None,any(z['cooling_enabled'] for z in cfg['zones'].values()))]
    for service,generator,present in definitions:
        fitout_thermal={zid:deepcopy(value[service]) for zid,value in fitout_heat_water.items() if service in value}
        expected={zid for zid,zone in cfg['zones'].items() if raw_reference(zone,service)} if generator is not None else set()
        shared_zones=set()
        if service=='heating':
            shared_zones={zid for zid in expected if raw_reference(cfg['zones'][zid],service).get('shared_ahu_heating_basis')}
            if shared_zones != set((shared_fitout_heat or {}).get('terminals_by_zone', {})):
                raise ValueError('Chybí vypočtená bilance koncových zařízení připojených ke společnému zdroji VZT.')
            for zid in shared_zones:
                design = raw_reference(cfg['zones'][zid], service)
                terminal = shared_fitout_heat['terminals_by_zone'][zid]
                if (terminal.get('source_basis') != design['shared_ahu_heating_basis'] or
                        terminal.get('heating_source_ids') != design.get('shared_ahu_heating_source_ids')):
                    raise ValueError(f'{zid}: vykázaný společný zdroj tepla neodpovídá doloženému zapojení.')
            room_storage = (shared_fitout_heat or {}).get('room_storage')
            solar_zones = set(solar_connections.get('heating',[]))
            if shared_zones & solar_zones and room_storage is None:
                raise ValueError('Chybí výstup zásobníku pro koncová zařízení se společným zdrojem VZT.')
            if room_storage is not None:
                ports=room_storage['by_zone']
                integrated=solar_book['input'].get('method_a_store') is not None
                separate_key='integrated_store_output_kwh' if integrated else 'solar_kwh'
                separate=math.fsum(z['heating'][separate_key] for z in solar_fitout.values() if 'heating' in z)
                source_total=solar_book['annual']['heating_kwh']
                if (room_storage['source_basis'] != solar_connections.get('source_basis')
                        or room_storage['store_output_kind'] != ('integrated_store_output' if integrated else 'solar_only_output')
                        or room_storage['applied_before_AHU_coil'] is not True
                        or not (shared_zones & solar_zones) <= ports.keys() <= solar_zones
                        or not math.isclose(room_storage['store_output_kwh']+separate,source_total,abs_tol=1e-8)
                        or not math.isclose(math.fsum(r['store_output_kwh'] for r in ports.values()),
                            room_storage['store_output_kwh'],abs_tol=1e-8)
                        or not math.isclose(math.fsum(r['useful_heat_from_store_kwh'] for r in ports.values()),
                            room_storage['useful_heat_from_store_kwh'],abs_tol=1e-8)):
                    raise ValueError('Solární účet místností se společným zdrojem VZT není uzavřený.')
                for zid,port in ports.items():
                    terminal=shared_fitout_heat['terminals_by_zone'].get(zid)
                    if (not math.isclose(port['store_output_kwh']+port['central_backup_output_kwh'],
                            port['generator_output_need_kwh'],abs_tol=1e-8)
                            or terminal is not None and (not math.isclose(port['generator_output_need_kwh'],
                                terminal['generator_output_need_kwh'],abs_tol=1e-8)
                                or port['useful_heat_from_store_kwh'] > terminal['useful_need_kwh']+1e-8)):
                        raise ValueError(f'{zid}: výstup zásobníku a společná záloha nesouhlasí s odběrem místnosti.')
                if (source_heat := room_storage.get('central_useful_heat_by_source_kwh')) is not None:
                    residual_useful=shared_fitout_heat['useful_heating_kwh']-room_storage['useful_heat_from_store_kwh']
                    if not math.isclose(math.fsum(source_heat.values()),residual_useful,abs_tol=1e-8):
                        raise ValueError('Užitečná dodávka společných zdrojů po odečtení zásobníku není uzavřená.')
            coverage = cfg.get('shared_ahu_residential_heating')
            if coverage is not None:
                calculated_coverage = (shared_fitout_heat or {}).get('residential_coverage', {})
                if any(calculated_coverage.get(key) != value for key, value in coverage.items()):
                    raise ValueError('Vykázané obytné pokrytí zdrojů neodpovídá doloženému zapojení.')
                if room_storage is not None:
                    for zid, zone in calculated_coverage['by_zone'].items():
                        stored = ports.get(zid, {}).get('useful_heat_from_store_kwh',0.)
                        if (not math.isclose(zone['useful_heat_from_store_kwh'],stored,abs_tol=1e-8)
                                or not math.isclose(zone['total_service_useful_heat_kwh'],
                                    zone['useful_heat_kwh']+stored,abs_tol=1e-8)):
                            raise ValueError(f'{zid}: jmenovatel ročního pokrytí neobsahuje výstup zásobníku.')
                if coverage.get('tabular_bivalent') is not None:
                    from .penb_fitout_heat_water import tabular_bivalent_witness
                    from .penb_future_fitout import ResidentialHeatCoverage

                    design = ResidentialHeatCoverage.model_validate(coverage)
                    if calculated_coverage.get('tabular_bivalent_witness') != tabular_bivalent_witness(design,calculated_coverage['by_zone']):
                        raise ValueError('V části G chybí ověřené roční pokrytí bivalentního TČ podle tabulky A.1.')
                if coverage.get('bivalent_control_basis') is not None:
                    witness = calculated_coverage.get('bivalent_dispatch', {})
                    primary = primary_shared if curve_pump else cfg['heating_supply']['sources'][0]
                    performance_map = (curve_pump['heating'] if curve_pump else primary['heat_pump_profile'])['performance_map']
                    if (witness.get('primary_source_id') != primary['id'] or witness.get('hours_checked') != 8760
                            or witness.get('performance_map_basis') != performance_map['source_basis']
                            or witness.get('control_basis') != coverage['bivalent_control_basis']):
                        raise ValueError('V části G chybí ověřená hodinová vazba bivalentního TČ na jeho výkonovou křivku.')
                    if curve_pump and (witness.get('dhw_performance_map_basis') != curve_pump['dhw']['performance_map']['source_basis']
                            or witness.get('dhw_operating_conditions_basis') != curve_pump['dhw']['performance_at_actual_conditions_basis']
                            or witness.get('dhw_priority') is not True
                            or witness.get('maximum_combined_hourly_runtime',2.) > 1.+1e-9):
                        raise ValueError('V části G chybí ověřené hodinové střídání bivalentního TČ pro vytápění a TV.')
                    if joint_design and (any(witness.get(key)!=value for key,value in joint_evidence.items())
                            or not math.isclose(witness.get('joint_operating_hours',-1.),joint['hours'],rel_tol=1e-10,abs_tol=1e-8)
                            or not math.isclose(witness.get('joint_electricity_kwh',-1.),joint['electricity_kwh'],rel_tol=1e-10,abs_tol=1e-8)):
                        raise ValueError('V části G nesouhlasí roční účet doloženého společného režimu TČ.')
                    source_book = calculated_coverage['sources'][primary['id']]
                    if source_book['generator_input_kwh'] > 0.:
                        for equipment_row in equipment:
                            if equipment_row['branch'] == 'heating_supply' and equipment_row['source_id'] == primary['id']:
                                equipment_row['generation_factors']['heating'] = (
                                    source_book['generator_output_kwh'] / source_book['generator_input_kwh'])
                                equipment_row['generation_factor_origins']['heating'] = 'hourly_bivalent_curve_annual_balance'
                if (water_coverage := coverage.get('shared_dhw')) is not None:
                    calculated_water = shared_fitout_heat.get('residential_dhw_coverage', {})
                    if any(calculated_water.get(key) != value for key, value in water_coverage.items()):
                        raise ValueError('Vykázané pokrytí přípravy TV neodpovídá doloženému zapojení.')
                    if solar_connections.get('dhw'):
                        mixed = solar_book['input'].get('method_a_store')
                        water_store = calculated_water.get('integrated_store' if mixed else 'solar_store',{})
                        by_zone = calculated_water['by_zone']
                        stored = water_store.get('useful_heat_kwh',-1.)
                        stored_output = water_store.get('thermal_output_kwh',-1.) if mixed else stored
                        separate_key = 'integrated_store_output_kwh' if mixed else 'solar_kwh'
                        separate = math.fsum(z['dhw'][separate_key] for z in solar_fitout.values() if 'dhw' in z)
                        if (water_store.get('source_basis') != solar_connections['source_basis']
                                or not 0. <= stored <= stored_output+1e-8
                                or not math.isclose(stored_output+separate,solar_book['annual']['dhw_kwh'],abs_tol=1e-8)
                                or not math.isclose(stored,math.fsum(zone['useful_heat_from_store_kwh'] for zone in by_zone.values()),abs_tol=1e-8)):
                            raise ValueError('Roční podíl zásobníku TV neodpovídá doložené soustavě.')
                        if mixed:
                            store_id = mixed['layout']['store']['physical_store_id']
                            physical_ports = water_store.get('thermal_output_by_zone_kwh',{})
                            ordinary_zones = set(solar_connections['dhw'])-{zid for zid,ports in solar_fitout.items() if 'dhw' in ports}
                            if (water_store.get('physical_store_id') != store_id or physical_ports.keys() != ordinary_zones
                                    or not math.isclose(math.fsum(physical_ports.values()),stored_output,abs_tol=1e-8)
                                    or any(not 0. <= by_zone[zid]['useful_heat_from_store_kwh'] <= output+1e-8
                                           for zid,output in physical_ports.items())):
                                raise ValueError('Užitečný odběr smíšené TV neodpovídá fyzickým výstupům zásobníku.')
                        for zid, zone in by_zone.items():
                            if (zone['useful_heat_from_store_kwh'] > 1e-8 and zid not in solar_connections['dhw']
                                    or not math.isclose(zone['total_service_useful_heat_kwh'],
                                        zone['useful_heat_kwh']+zone['useful_heat_from_store_kwh'],abs_tol=1e-8)):
                                raise ValueError(f'{zid}: solární a běžný odběr neuzavírají užitečnou potřebu TV.')
            expected-=shared_zones
        if expected!=set(fitout_thermal):
            raise ValueError('Chybí vypočtená bilance budoucí soustavy pro část G.')
        connected = {zid for zid,ports in solar_fitout.items() if service in ports}
        if connected != expected.intersection(solar_connections.get(service,[])):
            raise ValueError(f'Část G neobsahuje doložené solární odběry budoucí služby {service}.')
        for zid in sorted(connected):
            entry = fitout_thermal[zid]
            port = solar_fitout[zid][service]
            integrated = solar_book['input'].get('method_a_store') is not None
            output_key = 'integrated_store_output_kwh' if integrated else 'solar_kwh'
            entry_key = output_key if integrated else 'solar_covered_kwh'
            if (entry.get('solar_connection_basis') != solar_connections.get('source_basis')
                    or entry.get(entry_key) != port[output_key]
                    or entry.get('generator_output_need_kwh') != port['required_kwh']
                    or entry.get('external_backup_output_kwh') != port['backup_output_kwh']
                    or not math.isclose(port['required_kwh'],port[output_key]+port['backup_output_kwh'],abs_tol=1e-8)
                    or not math.isclose(port['backup_output_kwh'],
                        entry['generator_input_kwh']*entry['generation_efficiency'],abs_tol=1e-8)):
                raise ValueError(f'{zid}: část G nemá uzavřený solární odběr a dohřev budoucí služby {service}.')
        present=present or bool(fitout_thermal)
        if not present:
            rows.append(dict(service=service,present=False,not_applicable_reason='System explicitly disabled in configuration.'))
            continue
        fitout_cooling={}
        if generator is None:
            factor=cfg['cooling_eer'];kind='cooling';carrier='electricity'
            distribution=cfg['cooling_distribution'];emission=cfg['cooling_emission'];nominal=None
            factor_origin='declared_seasonal_cooling_factor'
            if shared_cold:
                fitout_cooling=deepcopy(s.get('fitout_independent_cooling_by_zone',{}))
            for zid,zone in (cfg['zones'].items() if not shared_cold else ()):
                future=raw_reference(zone,'cooling')
                if future:
                    eer,cd,ce=cooling_parameters(future['cooling_distribution_boundary'])
                    delivered=s['zones'][zid]['cooling_kwh']
                    fitout_cooling[zid]=dict(source_basis=deepcopy(future['source_basis']),generation_factor=eer,
                        distribution_efficiency=cd,emission_efficiency=ce,delivered_kwh=delivered,
                        useful_need_kwh=delivered*eer*cd*ce)
        else:
            kind=generator['kind'];carrier=generator['carrier'];nominal=None
            distribution=generator['distribution_efficiency'];emission=generator['emission_efficiency']
            if shared_zones:
                distribution=shared_fitout_heat['distribution_efficiency']
                emission=shared_fitout_heat['emission_efficiency']
            factor=generator['performance']
            factor_origin='declared_aggregate_generator_input'
        detailed_emission=s.get('heating_emission_audit') if service=='heating' else None
        typical_emission=cfg.get('heating_emission_factor') if service=='heating' else None
        if detailed_emission is not None and detailed_emission.get('role')=='actual':
            original=detailed_emission['original_need_kwh']
            required=detailed_emission['required_emission_input_kwh']
            emission=original/required if required else None
        dispatch=s.get('heating_source_dispatch' if service=='heating' else 'dhw_source_dispatch') if service in ['heating','dhw'] else None
        sources=[r for r in equipment if service in r['services']]
        if len(sources)==1:
            nominal=sources[0]['nominal_output_kw']
            kind=sources[0]['kind'];carrier=sources[0]['carrier']
            if kind=='shared_hydronic_cooling_plant':
                factor=shared_cooling_rows[0]['generation_factor'];factor_origin='annual_shared_source_balance'
                distribution=shared_cooling_rows[0]['distribution_storage_efficiency']
                emission=shared_cooling_rows[0]['emission_efficiency']
        elif len(sources)>1:
            kind='multiple_sources';carrier='multiple_sources'
        # A selected source list replaces the legacy aggregate even if a
        # serialized result omits its dispatch audit. Never revive its factor.
        if any(r['branch'] in penb_equipment_metadata.SOURCE_BRANCHES for r in sources):
            factor=sources[0]['generation_factors'].get(service) if len(sources)==1 else None
            factor_origin='individual_source_declared_factor' if len(sources)==1 else 'see_individual_dispatched_sources'
        seasonal_audit_status='not_used_as_factor_source'
        if generator is not None and generator.get('seasonal_heat_pump') is not None and len(sources)==1 and sources[0]['branch'] not in penb_equipment_metadata.SOURCE_BRANCHES:
            # Configured seasonal profiles replace performance=1. The audit
            # is an optional corroborating result, never an independent input.
            factor=sources[0]['generation_factors'][service]
            factor_origin='source_bound_seasonal_heat_pump_configuration'
            audits=s.get('seasonal_heat_pump_audit')
            if audits is not None and not isinstance(audits,dict):
                raise ValueError('Neplatný audit sezonního TČ pro vykázání služby '+service+'.')
            seasonal=(audits or {}).get(service)
            seasonal_audit_status='absent_configuration_factor_retained'
            if seasonal is not None:
                if not isinstance(seasonal,dict):
                    raise ValueError('Neplatný audit sezonního TČ pro vykázání služby '+service+'.')
                audited=_finite(seasonal.get('seasonal_operating_factor'),'seasonal_heat_pump_audit.'+service+'.seasonal_operating_factor')
                # Arithmetic identity check, not a normative acceptance limit.
                if not math.isclose(audited,factor,rel_tol=1e-12,abs_tol=1e-12):
                    raise ValueError('Sezonní faktor v auditu nesouhlasí s aktivním doloženým profilem konfigurace pro '+service+'.')
                seasonal_audit_status='matches_active_configuration'
        unit_input=math.fsum(z.get(service+'_generator_input_kwh',0.) for z in s['zones'].values()) if service in ['heating','dhw'] else None
        missing=[]
        fitout_only=bool(fitout_cooling or fitout_thermal) and not sources
        if not fitout_only and (any(r['nominal_output_kw'] is None for r in sources) or not sources):missing.append('nominal_output_kw')
        if fitout_only:
            kind='assessed_fitout_reference'
            if fitout_thermal:
                carriers={entry['carrier'] for entry in fitout_thermal.values()}
                carrier=next(iter(carriers)) if len(carriers)==1 else 'multiple_sources'
            factor=distribution=emission=None
            factor_origin='reference_factors_reported_per_zone'
        if factor is None and not fitout_only and (not sources or any(r['generation_factors'].get(service) is None for r in sources)):
            missing.append('generation_factor')
        rows.append(dict(service=service,present=True,kind=kind,carrier=carrier,nominal_output_kw=nominal,
            nominal_output_origin='individual_unsummed_sources' if len(sources)>1 else sources[0]['nominal_output_origin'] if sources else 'not_a_physical_system' if fitout_only else 'missing',
            equipment_binding_ids=[r['binding_id'] for r in sources],
            generation_factor=factor,generation_factor_origin=factor_origin,
            seasonal_factor_audit_consistency=seasonal_audit_status,
            distribution_efficiency=distribution,emission_efficiency=emission,
            **(dict(fitout_cooling_by_zone=fitout_cooling) if fitout_cooling else {}),
            **(dict(fitout_shared_ahu_cooling_rows=shared_cooling_rows,total_useful_cooling_with_ahu_kwh=total_cooling_useful)
                if service=='cooling' and shared_cooling_rows else {}),
            **(dict(fitout_thermal_by_zone=fitout_thermal) if fitout_thermal else {}),
            **(dict(fitout_shared_ahu_heating_plant=deepcopy(shared_fitout_heat)) if shared_zones else {}),
            **(dict(fitout_local_supplemental_heating=deepcopy(local_heating)) if service=='heating' and local_heating else {}),
            **(dict(emission_method=typical_emission['method'],
                emission_efficiency_origin='CSN730331-1:2020_A24_typical_wet_floor_reference_room',
                emission_factor_evidence=deepcopy(typical_emission)) if typical_emission is not None else {}),
            **(dict(emission_method=detailed_emission['method'],
                emission_efficiency_origin=('EN15316-2_Eq12_inverse_annual_demand_factor'
                    if detailed_emission.get('calculation_interval')=='calendar_month'
                    else 'EN15316-2_Eq26_inverse_annual_demand_factor'),
                **(dict(emission_calculation_interval='calendar_month',
                    emission_hourly_allocation_is_not_physical_prediction=True)
                    if detailed_emission.get('calculation_interval')=='calendar_month' else {}),
                neutral_aggregate_emission_efficiency_not_reported=True,
                emission_service_audit=deepcopy(detailed_emission))
                if detailed_emission is not None and detailed_emission.get('role')=='actual' else {}),
            unit_input_allocated_to_zones_mwh=unit_input/1000 if unit_input is not None else None,
            end_use_delivered_mwh=s['end_uses'][service]/1000,
            heat_need_mwh=thermal['annual_'+service+'_need_kwh']/1000 if service in ['heating','cooling'] else None,
            external_auxiliary_mwh=s.get('auxiliary_by_end_use_kwh',{}).get(service,0.)/1000,
            source_dispatch=deepcopy(dispatch),missing_fields=missing))
    ventilation=ventilation_rows(result,records=records)
    lighting=lighting_rows(result)
    equipment.extend(local_equipment)
    complete_metadata=not any(r['missing_fields'] for r in equipment+ventilation+lighting)
    table=dict(version=VERSION,source_url=PROTOCOL_URL,source_pages=[7,8,9],services=rows,
        equipment_sources=equipment,equipment_metadata_version=penb_equipment_metadata.VERSION,
        complete_metadata_scope=complete_metadata,
        complete_row_data=complete_metadata and not any(r.get('missing_fields') for r in rows),
        completion_scope='Relevant supported G reporting branches only; documentary completeness does not accept calculation methods, unsupported equipment families, or ENEX codebooks.',
        reporting_metadata_changes_energy_calculation=False,measurement_assumed=False,
        not_compared_to_model_full_load_where_unknown=True,
        ventilation=ventilation,annual_mechanical_ventilation_mwh=s['end_uses']['ventilation']/1000,
        lighting=lighting,annual_lighting_mwh=s['end_uses']['lighting']/1000,
        pv=dict(present=cfg['pv']['capacity_kwp']>0,declared_input=deepcopy(cfg['pv']),
                annual_generation_kwh=s.get('storage',{}).get('totals',{}).get('pv_kwh')),
        humidity_declared_method_available=False,solar_thermal_declared_method_available=False,
        cogeneration_declared_method_available=False,calculation_methods_accepted=False,can_issue=False)
    if shared_storage_humidity:
        table['shared_cold_storage_humidity']=shared_storage_humidity
    if s.get('renewable_dispatch')is not None:
        table['renewable_dispatch']=dict(producers=deepcopy(s['renewable_dispatch']['source_summary']),
            thermal_service_coverage=deepcopy(s['renewable_dispatch']['thermal_service_coverage']),
            physical_stores=deepcopy(s['renewable_dispatch']['physical']['thermal_stores']),
            electrical_priority=cfg['renewable_hub']['electricity_priority'],
            heat_priority=cfg['renewable_hub']['heat_priority'],
            independent_TVsys=deepcopy(s.get('independent_renewable_TVsys',{})))
        table['pv'].update(present=any(p['kind']=='pv'for p in cfg['renewable_hub']['producers']),
            annual_generation_kwh=math.fsum(p['totals']['production_native_kwh']for p in s['renewable_dispatch']['source_summary'].values()if p['kind']=='pv'))
    from . import penb_fitout_humidity
    future_humidity=penb_fitout_humidity.reporting_rows(cfg,s)
    if future_humidity:
        table['humidity']=deepcopy(future_humidity)
        table['humidity_declared_method_available']=True
    if s.get('solar_thermal') is not None:
        from . import penb_solar_reporting
        try:table['solar_thermal']=penb_solar_reporting.installation(s)
        except (ValueError,KeyError,TypeError) as error:
            table['solar_thermal']=dict(present=True,missing_fields=[str(error)])
            table['complete_row_data']=False
    if s.get('active_systems_design') is not None:
        from . import penb_active_reporting
        return penb_active_reporting.systems_table(result,table)
    if s.get('local_cold_source_ports') is not None:
        from . import penb_local_cold_main
        return penb_local_cold_main.systems_table(result,table)
    return table
