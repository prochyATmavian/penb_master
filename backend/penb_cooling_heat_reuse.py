"""Same-hour condenser heat to the DHW header, before backup generation.

EN 16798-13 Eq16/17 supplies the physical rejected-heat port. The selected
DEKSOFT energy-accounting convention supplies the bounded same-hour use and
the separate on-site waste-heat carrier; it is not a temperature-lift model.
"""
import math
from typing import Annotated, Literal

from pydantic import Field

from .models import Model
from .penb_normative import Basis
from .penb_cooling_network import Energy, Fraction

METHOD = 'DEKSOFT-same-hour-cooling-heat-to-DHW-v1'
SOURCE = dict(
    physical='ČSN EN 16798-13:2022, 6.4.3, Eq16/17',
    use_and_accounting='https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/chlazeni/story-181',
    current_same_hour_rule='https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/chlazeni/story-239',
    note='Vendor energy-only convention; product temperature applicability must be evidenced separately.')
Vector = Annotated[list[Energy],Field(min_length=8760,max_length=8760)]


class Design(Model):
    method: Literal['DEKSOFT-same-hour-cooling-heat-to-DHW-v1']
    source_system_id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    applicability_basis: Basis
    recipient: Literal['building_DHW_header']
    boundary: Literal['same_hour_no_reuse_storage_or_compressor_operating_point_change']
    available_fraction: Fraction | Annotated[list[Fraction],Field(min_length=8760,max_length=8760)]
    utilization_efficiency: Fraction
    auxiliary_boundary: Literal['additional_reuse_electricity_excludes_compressor_and_existing_controls']
    auxiliary_electricity_kwh: Vector
    transfer_losses_boundary: Literal['outside_conditioned_zones']


def interval(design, *, hour, rejected_kwh, dhw_header_need_kwh):
    """No heat or water stock: all non-used rejection leaves this interval."""
    c = design if isinstance(design,Design) else Design.model_validate(design)
    if isinstance(hour,bool) or not isinstance(hour,int) or not 0 <= hour < 8760:
        raise ValueError('Využití tepla potřebuje hodinu stejného ročního kalendáře.')
    for value in (rejected_kwh,dhw_header_need_kwh):
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value < 0.:
            raise ValueError('Tok odpadního tepla i potřeba TV musí být konečné a nezáporné.')
    fraction = c.available_fraction[hour] if isinstance(c.available_fraction,list) else c.available_fraction
    assigned = rejected_kwh*fraction
    useful = min(dhw_header_need_kwh,assigned*c.utilization_efficiency)
    withdrawn = useful/c.utilization_efficiency if c.utilization_efficiency else 0.
    loss = withdrawn-useful
    unused = rejected_kwh-withdrawn
    residual = rejected_kwh-useful-loss-unused
    return dict(rejected_heat_kwh=rejected_kwh,assigned_before_transfer_kwh=assigned,
        withdrawn_from_condenser_kwh=withdrawn,transfer_loss_kwh=loss,
        useful_DHW_heat_kwh=useful,unused_rejected_heat_kwh=unused,
        remaining_DHW_header_need_kwh=dhw_header_need_kwh-useful,
        additional_reuse_electricity_kwh=c.auxiliary_electricity_kwh[hour],
        physical_heat_balance_residual_kwh=residual)


def year(design, cooling_result, dhw_header_needs):
    c = Design.model_validate(design)
    if (cooling_result['role'] != 'actual' or c.source_system_id != cooling_result['system_id']
            or len(cooling_result['hourly']) != 8760 or len(dhw_header_needs) != 8760):
        raise ValueError('Využití tepla vyžaduje stejný hodnocený zdroj a úplný společný kalendář.')
    rows=[]
    for k,(source,need) in enumerate(zip(cooling_result['hourly'],dhw_header_needs,strict=True)):
        if source['hour_of_year'] != k+1:
            raise ValueError('Pořadí zdrojových hodin využití tepla se změnilo.')
        rows.append(dict(hour_of_year=k+1,**interval(c,hour=k,
            rejected_kwh=source['rejected_heat_kwh'],dhw_header_need_kwh=float(need))))
    keys=[key for key in rows[0] if key.endswith('_kwh')]
    return dict(method=METHOD,source=SOURCE,design=c.model_dump(mode='json'),hourly=rows,
        annual={key:math.fsum(row[key] for row in rows) for key in keys},
        maximum_heat_balance_error_kwh=max(abs(row['physical_heat_balance_residual_kwh']) for row in rows),
        heat_carrier='waste_heat_onsite',heat_carrier_boundary='useful_heat_at_DHW_header_after_transfer',
        compressor_operation_unchanged=True,
        no_heat_carried_to_following_hour=True,
        temperature_gradient_calculated=False,
        accounting='Useful recovered heat is reported in delivered DHW energy; it reduces backup output before generator conversion. Compressor electricity remains in cooling.')


def physical_rejection_book(source_system_id, source_ports):
    """Read a physical source once; controls are not condenser heat."""
    from . import penb_cooling_generation as generation
    from .penb_active_ahu_models import digest

    records = source_ports.get('detailed_device_source_records',{}).get(source_system_id)
    if records is None or len(records) != 8760:
        raise ValueError('Využití tepla potřebuje jediný úplný účet vlastní podrobné chladicí soustavy.')

    def source_heat(row, hour, identities):
        children = row.get('source_records')
        if children is not None:
            if not isinstance(children,dict) or not children:
                raise ValueError('Společný chladič nemá doložené fyzické kompresory.')
            values=[source_heat(child,hour,identities) for child in children.values()]
            if (not math.isclose(row['removed_heat_kwh'],math.fsum(c['removed_heat_kwh'] for c in children.values()),abs_tol=1e-9,rel_tol=1e-10)
                    or not math.isclose(row['total_electricity_kwh'],math.fsum(c['total_electricity_kwh'] for c in children.values()),abs_tol=1e-9,rel_tol=1e-10)):
                raise ValueError('Společný účet chladiče nesouhlasí se svými fyzickými zdroji.')
            return math.fsum(values)
        context=row.get('context',{})
        identity=context.get('system_id')
        if (row.get('method') != generation.METHOD or context.get('role') != 'actual'
                or context.get('hour_of_year') != hour or not identity or identity in identities):
            raise ValueError('Odpadní teplo potřebuje jedinečný hodnocený kompresor ve stejné hodině; reference ani zásobník jej nenahrazují.')
        identities.add(identity)
        rejected=row['rejected_heat_kwh']
        if not math.isclose(rejected,row['removed_heat_kwh']+row['compressor_electricity_kwh'],abs_tol=1e-9,rel_tol=1e-10):
            raise ValueError('Odmítnuté teplo chladiče neuzavírá rovnici 16.')
        return rejected

    rows=[dict(hour_of_year=k+1,rejected_heat_kwh=source_heat(row,k+1,set())) for k,row in enumerate(records)]
    return dict(role='actual',system_id=source_system_id,hourly=rows,
        existing_physical_source_book_sha256=digest(records))


def active_year(design, source_ports, dhw_header_needs):
    """Consume an existing physical source book, never recompute a source."""
    c = Design.model_validate(design)
    source = physical_rejection_book(c.source_system_id, source_ports)
    result=year(c,source,dhw_header_needs)
    result['existing_physical_source_book_sha256']=source['existing_physical_source_book_sha256']
    result['source_generation_calculated_again']=False
    return result
