"""Allocate charged electricity to later services without shifting its hour."""

from math import fsum

from .penb_cold_stock_origins import stock_transfer


METHOD = 'periodic-mixed-cold-storage-future-use-with-annual-common-input-share'


def allocate(rows, humidity_need, electricity):
    flows = [(row,humidity,power) for row,humidity,power in zip(rows,humidity_need,electricity,strict=True)]
    header = fsum(row['delivered_cooling_kwh'] for row,_,_ in flows)
    annual_humidity = fsum(humidity for _,humidity,_ in flows)/header if header else 0.
    steps = []
    retained = 1.
    wet, useful = 0.,0.
    for row,humidity,power in reversed(flows):
        delivery = row['delivered_cooling_kwh']
        if humidity < 0. or humidity > delivery+1e-8:
            raise ValueError('Odvlhčování musí být součástí dodávky téhož rozdělovače chladu.')
        fraction = min(1.,humidity/delivery) if delivery else 0.
        hold,draw,_,_ = stock_transfer(row)
        steps.append((row,power,fraction,hold,draw))
        retained *= hold
        wet, useful = draw*fraction+hold*wet,draw+hold*useful

    # One affine period gives the same service probabilities at January 1
    # as at the end of December. Costs stay at the actual input meter hour.
    wet, useful = (wet/(1.-retained),useful/(1.-retained)) if retained<1. else (0.,0.)
    output = []
    for row,power,fraction,hold,draw in steps:
        future_fraction = min(1.,wet/useful) if useful>0. else annual_humidity
        direct = row['direct_generator_supplied_cooling_kwh']
        charging = row['extra_charging_heat_removed_kwh']
        total = row['required_generator_extraction_kwh']
        generator_humidity = fraction*direct+future_fraction*charging
        production_fraction = min(1.,generator_humidity/total) if total else 0.
        compressor_humidity = production_fraction*row['generator_electricity_kwh']
        if 'generation_by_source' in row:
            compressor_humidity = fsum(unit['compressor_electricity_kwh'] * (
                fraction*unit['direct_kwh']+future_fraction*unit['charge_kwh'])/(unit['direct_kwh']+unit['charge_kwh'])
                for unit in row['generation_by_source'].values() if unit['direct_kwh']+unit['charge_kwh']>0.)
        fixed_controls = power-row['generator_electricity_kwh']-row['pump_electricity_kwh']
        if fixed_controls < -1e-9:
            raise ArithmeticError('Hourly electricity does not cover the physical compressor and pump ports.')
        humidity_electricity = fsum((compressor_humidity,
            production_fraction*row['generation_pump_electricity_kwh'],fraction*row['distribution_pump_electricity_kwh'],
            annual_humidity*max(0.,fixed_controls)))
        output.append(dict(header_humidity_fraction=fraction, charge_humidity_fraction=future_fraction,
            common_humidity_fraction=annual_humidity, humidity_generation_kwh=generator_humidity,
            humidity_electricity_kwh=min(power,humidity_electricity)))
        wet, useful = draw*fraction+hold*wet,draw+hold*useful
    return list(reversed(output))
