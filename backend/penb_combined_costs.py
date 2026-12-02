"""Physical whole-building prices for a sourced recommendation and its actual baseline."""
from math import fsum

from . import penb_alternative_cashflow as cash, penb_chp_alternative, penb_systems
from .penb_energy_carriers import DISTRICT


def physical_book(configuration, services, case, economics, owner, *, solar_system=None):
    systems = case['systems']
    if 'CHP_annual_physical' in systems:
        book = penb_chp_alternative.hourly_cost_book(systems, owner, services['other_electricity_kwh'])
        ports = {(row.direction, row.port_id, row.energy_basis): row.hourly_kwh for row in book.ports}
        clock = book.hour_of_year
    else:
        if configuration.pv.thermal_preheater is not None or configuration.heating_emission is not None:
            raise ValueError('Combined costing requires a replayable physical services route.')
        if solar_system is None:
            if 'solar_thermal' in systems:
                raise ValueError('Combined costing needs the sourced solar configuration for this case.')
            fresh = penb_systems.calculate(case['thermal'], services, configuration, include_hourly_carriers=True)
        else:
            from . import penb_solar_thermal_main, penb_solar_thermal_services
            context = penb_solar_thermal_main.context(configuration, solar_system)
            fresh = penb_solar_thermal_services.calculate(case['thermal'], services, configuration,
                solar_context=context, include_hourly_carriers=True)
            if fresh['solar_thermal'] != systems.get('solar_thermal'):
                raise ValueError('Combined costing does not reproduce the native solar source book.')
        for field in ('hourly', 'carriers', 'annual_delivered_kwh', 'annual_nonrenewable_primary_kwh'):
            if fresh[field] != systems[field]:
                raise ValueError('Combined costing does not reproduce native ' + field)
        carriers = fresh['hourly_carriers_kwh']
        for key, series in carriers.items():
            if key not in DISTRICT | {'gas', 'electricity', 'ambient', 'onsite_solar', 'onsite_solar_thermal'} and any(series):
                raise ValueError('Combined costing lacks a physical price port for ' + key)
        rows = fresh['hourly']
        clock = [row['hour_of_year'] for row in rows]
        district = [carriers[k] for k in sorted(DISTRICT & carriers.keys())]
        ports = {
            ('import', 'gas', 'fuel_LHV'): carriers.get('gas', [0.] * cash.YEAR),
            ('import', 'district_heat', 'delivered_heat'): [fsum(v) for v in zip(*district)] if district else [0.] * cash.YEAR,
            ('import', 'grid', 'electricity_AC'): [row['grid_all_kwh'] for row in rows],
            ('actual_export', 'grid', 'electricity_AC'): [row['export_kwh'] for row in rows],
        }
    district_port = ('import', 'district_heat', 'delivered_heat')
    allowed = {('import', 'gas', 'fuel_LHV'), ('import', 'grid', 'electricity_AC'),
               ('actual_export', 'grid', 'electricity_AC'), district_port}
    tariffs = {(row.direction, row.port_id, row.energy_basis) for row in economics.tariffs}
    if tariffs - allowed or any(any(series) for key, series in ports.items() if key not in tariffs):
        raise ValueError('Combined prices must cover every nonzero physical port at the correct basis.')
    return cash.PhysicalBook(book_type=cash.BOOK_TYPE, scope='whole_building_including_other_load',
        ownership_id=owner, hour_of_year=clock, other_load_profile_kwh=services['other_electricity_kwh'],
        ports=[dict(direction=d, port_id=p, energy_basis=b, hourly_kwh=ports.get((d, p, b), [0.] * cash.YEAR))
               for d, p, b in sorted(tariffs)])


def evaluate(before, after, economics, owner, *, solar_systems=(None, None)):
    books = [physical_book(*row, economics, owner, solar_system=solar)
             for row, solar in zip((before, after), solar_systems, strict=True)]
    costs = cash.compare(*books, economics)
    saving = costs['annual_saving_czk']
    payback = economics.investment_czk / saving if saving > 0 else None
    from math import isfinite
    return dict(annual_czk=saving, simple_payback_years=payback if payback is not None and isfinite(payback) else None,
        physical_cost_boundary=costs['costing_boundary'], before_book_sha256=costs['before_book_sha256'],
        after_book_sha256=costs['after_book_sha256'], economics_sha256=costs['economics_sha256'],
        independent_savings_added=False)
