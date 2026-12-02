"""One same-hour condenser budget for useful heating and DHW recipients.

Physical rejection is read from the existing EN16798-13 source book. DEK's
documented fixed-share and DHW-first conventions select its use. No stock,
temperature lift, second compressor calculation or implicit room gain.
"""
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_cooling_network import Fraction
from .penb_cooling_heat_reuse import SOURCE, Vector, physical_rejection_book

METHOD = 'DEKSOFT-same-hour-cooling-heat-allocation-v1'
Share = Fraction | Annotated[list[Fraction], Field(min_length=8760, max_length=8760)]
Service = Literal['heating', 'dhw']


class Recipient(Model):
    service: Service
    target_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    utilization_efficiency: Fraction
    available_fraction: Share | None = Field(default=None, exclude_if=lambda value: value is None)
    heating_boundary: Literal['common_emission_distribution_header'] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def heating_port(self):
        if self.heating_boundary is not None and self.service != 'heating':
            raise ValueError('Společný otopný rozdělovač není odběrným portem TV.')
        return self

    @property
    def key(self):
        return self.service+':'+self.target_id


class FollowingCHP(Model):
    """Authored source order under EN15316-1 6.7.1.3, not a default."""
    system_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    sequence: Literal['cooling_heat_before_CHP_before_installed_backup']


class Design(Model):
    method: Literal['DEKSOFT-same-hour-cooling-heat-allocation-v1']
    source_system_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    applicability_basis: Basis
    dispatch: Literal['fixed_fractions', 'DHW_first_need_proportional', 'DHW_first_equal_useful_coverage']
    allocation_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    before_local_supplemental_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    recipients: Annotated[list[Recipient], Field(min_length=1, max_length=100)]
    boundary: Literal['same_hour_no_reuse_storage_or_compressor_operating_point_change']
    transfer_losses_boundary: Literal['outside_conditioned_zones']
    auxiliary_boundary: Literal['declared_service_electricity_excludes_compressor_and_existing_controls']
    auxiliary_basis: Basis
    auxiliary_electricity_kwh: dict[Service, Vector]
    following_chp: FollowingCHP | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def one_budget(self):
        if self.dispatch == 'DHW_first_equal_useful_coverage' and self.allocation_basis is None:
            raise ValueError('Stejné užitečné pokrytí při rozdílných účinnostech potřebuje doloženou volbu řízení; není automatickou českou referenční volbou.')
        if len({r.key for r in self.recipients}) != len(self.recipients):
            raise ValueError('Příjemce odpadního tepla nesmí být ve stejném rozpočtu dvakrát.')
        if set(self.auxiliary_electricity_kwh) - {r.service for r in self.recipients}:
            raise ValueError('Pomocná elektřina musí patřit skutečně vybrané službě využití tepla.')
        if self.dispatch == 'fixed_fractions':
            if any(r.available_fraction is None for r in self.recipients):
                raise ValueError('Pevné rozdělení potřebuje podíl každého příjemce.')
            for k in range(8760):
                total = math.fsum(r.available_fraction[k] if isinstance(r.available_fraction, list)
                    else r.available_fraction for r in self.recipients)
                if total > 1.+1e-12:
                    raise ValueError(f'Hodina {k+1}: součet podílů odpadního tepla překročil100%.')
        else:
            if any(r.available_fraction is not None for r in self.recipients):
                raise ValueError('Optimalizace podle potřeb nesmí zároveň obsahovat pevné podíly.')
            for service in ('dhw', 'heating'):
                if (self.dispatch == 'DHW_first_need_proportional'
                        and len({r.utilization_efficiency for r in self.recipients if r.service == service}) > 1):
                    raise ValueError('Rozdílné účinnosti vyžadují doložené stejné užitečné pokrytí nebo pevné podíly.')
        return self


def _energy(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0.:
        raise ValueError('Odpadní teplo i potřeby příjemců musí být konečné nezáporné energie.')
    return float(value)


def following_chp_evidence(design, chp_profile):
    """Bind the authored thermal order before invoking the residual source."""
    c = design if isinstance(design, Design) else Design.model_validate(design)
    order = c.following_chp
    if chp_profile is None:
        if order is not None:
            raise ValueError('Pořadí využití tepla odkazuje na nepřítomný zdroj CHP.')
        return None
    if order is None or order.system_id != chp_profile.system_id:
        raise ValueError('Využití tepla před kogenerací vyžaduje doložené pořadí a totožnost navazujícího zdroje CHP.')
    return dict(order.model_dump(mode='json'), standard='ČSN EN15316-1:2018 6.7.1.3, rovnice22–24',
        residual_need_before_CHP=True, CHP_product_and_electricity_method_changed=False)


def interval(design, *, hour, rejected_kwh, needs_by_recipient):
    c = design if isinstance(design, Design) else Design.model_validate(design)
    if type(hour) is not int or not 0 <= hour < 8760:
        raise ValueError('Rozdělení tepla potřebuje hodinu stejného ročního kalendáře.')
    rejected = _energy(rejected_kwh)
    if set(needs_by_recipient) != {r.key for r in c.recipients}:
        raise ValueError('Potřeby musí přesně odpovídat vybraným příjemcům odpadního tepla.')
    needs = {key: _energy(value) for key, value in needs_by_recipient.items()}
    rows = {}

    def take(recipient, assigned):
        eta = recipient.utilization_efficiency
        useful = min(needs[recipient.key], assigned*eta)
        withdrawn = useful/eta if eta else 0.
        rows[recipient.key] = dict(service=recipient.service, target_id=recipient.target_id,
            original_need_kwh=needs[recipient.key], assigned_before_transfer_kwh=assigned,
            withdrawn_from_condenser_kwh=withdrawn, useful_heat_kwh=useful,
            transfer_loss_kwh=withdrawn-useful, remaining_need_kwh=needs[recipient.key]-useful)
        return withdrawn

    if c.dispatch == 'fixed_fractions':
        for recipient in c.recipients:
            fraction = recipient.available_fraction[hour] if isinstance(recipient.available_fraction, list) else recipient.available_fraction
            take(recipient, rejected*fraction)
    else:
        remaining = rejected
        for service in ('dhw', 'heating'):
            selected = [r for r in c.recipients if r.service == service]
            offered = remaining
            if c.dispatch == 'DHW_first_equal_useful_coverage':
                # EN15316-1 6.7/6.8: an explicitly authored parallel control.
                # Equal useful coverage requires source withdrawals Q/eta,
                # not equal pre-loss shares. An eta=0 port remains unserved.
                required = {r.key: needs[r.key]/r.utilization_efficiency
                    if r.utilization_efficiency else 0. for r in selected}
                total = math.fsum(required.values())
                coverage = min(1., offered/total) if total else 0.
                withdrawn = [take(r, required[r.key]*coverage) for r in selected]
            else:
                total_need = math.fsum(needs[r.key] for r in selected)
                withdrawn = [take(r, offered*needs[r.key]/total_need if total_need else 0.) for r in selected]
            remaining = max(0., remaining-math.fsum(withdrawn))
    useful = {service: math.fsum(row['useful_heat_kwh'] for row in rows.values() if row['service'] == service)
        for service in ('heating', 'dhw')}
    withdrawn = math.fsum(row['withdrawn_from_condenser_kwh'] for row in rows.values())
    losses = math.fsum(row['transfer_loss_kwh'] for row in rows.values())
    unused = max(0., rejected-withdrawn)
    residual = rejected-math.fsum([*useful.values(), losses, unused])
    if abs(residual) > 1e-9*max(1., rejected):
        raise ArithmeticError('Společný rozpočet odpadního tepla se neuzavřel.')
    return dict(rejected_heat_kwh=rejected, recipients=rows,
        useful_heat_by_service_kwh=useful, transfer_loss_kwh=losses,
        unused_rejected_heat_kwh=unused, physical_heat_balance_residual_kwh=residual,
        additional_reuse_electricity_by_service_kwh={service: c.auxiliary_electricity_kwh[service][hour]
            if service in c.auxiliary_electricity_kwh else 0. for service in ('heating', 'dhw')})


def active_year(design, source_ports, needs_by_recipient):
    c = design if isinstance(design, Design) else Design.model_validate(design)
    if (set(needs_by_recipient) != {r.key for r in c.recipients}
            or any(len(needs) != 8760 for needs in needs_by_recipient.values())):
        raise ValueError('Příjemci využití tepla potřebují vlastní úplný společný kalendář.')
    source = physical_rejection_book(c.source_system_id, source_ports)
    rows = [dict(hour_of_year=k+1, **interval(c, hour=k, rejected_kwh=row['rejected_heat_kwh'],
        needs_by_recipient={key: _energy(needs[k]) for key, needs in needs_by_recipient.items()}))
        for k, row in enumerate(source['hourly'])]
    return dict(method=METHOD, source=SOURCE, design=c.model_dump(mode='json'), hourly=rows,
        annual={key: math.fsum(row[key] for row in rows) for key in
            ('rejected_heat_kwh','transfer_loss_kwh','unused_rejected_heat_kwh')},
        useful_heat_by_service_kwh={service: math.fsum(row['useful_heat_by_service_kwh'][service] for row in rows)
            for service in ('heating', 'dhw')},
        maximum_heat_balance_error_kwh=max(abs(row['physical_heat_balance_residual_kwh']) for row in rows),
        existing_physical_source_book_sha256=source['existing_physical_source_book_sha256'],
        source_generation_calculated_again=False, compressor_operation_unchanged=True,
        no_heat_carried_to_following_hour=True, temperature_gradient_calculated=False,
        heat_carrier='waste_heat_onsite',
        recipient_boundaries=dict(heating='useful_heat_at_room', dhw='useful_heat_at_DHW_header_after_transfer'),
        **(dict(recipient_boundaries_by_id={r.key: (r.heating_boundary or 'useful_heat_at_room')
            if r.service=='heating' else 'useful_heat_at_DHW_header_after_transfer' for r in c.recipients})
            if any(r.heating_boundary for r in c.recipients) else {}))
