"""Proportional origin accounting for one perfectly mixed sensible store."""

import numpy as np


def stock_transfer(row):
    before = row['stored_cooling_before_kwh']
    exchange = row['environmental_heat_gain_kwh']
    after_loss = max(0.,before-max(0.,exchange))
    natural = max(0.,-exchange)
    eligible = after_loss+natural
    stock_fraction = after_loss/before if before else 0.
    draw = row['storage_supplied_cooling_kwh']
    draw_fraction = min(1.,draw/eligible) if eligible else 0.
    return stock_fraction*(1.-draw_fraction),stock_fraction*draw_fraction,natural,draw_fraction


def deliveries(rows, source_ids):
    count = len(source_ids)+1  # the final component is heat exchange with surroundings
    transfers = []
    carried = 1.
    offset = np.zeros(count)
    for row in rows:
        before = row['stored_cooling_before_kwh']
        exchange = row['environmental_heat_gain_kwh']
        retention, discharge, natural, draw_fraction = stock_transfer(row)

        source = row['generation_by_source']
        charged = row['extra_charging_heat_removed_kwh']
        # Excess heat gain above the pre-existing stock is paid from
        # this interval's charge before new cold inventory is created.
        charge_fraction = max(0.,charged-max(0.,exchange-before))/charged if charged else 0.
        addition = np.array([source[sid]['charge_kwh']*charge_fraction for sid in source_ids]
            + [natural*(1.-draw_fraction)])
        direct = np.array([source[sid]['direct_kwh'] for sid in source_ids]+[natural*draw_fraction])
        transfers.append((retention,discharge,addition,direct))
        carried *= retention
        offset = retention*offset+addition

    opening = rows[0]['stored_cooling_before_kwh']
    if 1.-carried > 1e-12:
        stock = offset/(1.-carried)
    else:
        stock = np.zeros(count)
        stock[-1] = opening
    if not np.isclose(stock.sum(),opening,rtol=1e-9,atol=1e-8):
        raise ArithmeticError('The periodic provenance does not match the physical cold stock.')
    initial = stock.copy()
    header = []
    for row, (retain, discharge, addition, direct) in zip(rows,transfers,strict=True):
        drawn = direct+discharge*stock
        stock = retain*stock+addition
        if (not np.isclose(drawn.sum(),row['delivered_cooling_kwh'],rtol=1e-9,atol=1e-8)
                or not np.isclose(stock.sum(),row['stored_cooling_after_kwh'],rtol=1e-9,atol=1e-8)):
            raise ArithmeticError(f"Cold stock origins do not close at hour {row['hour']}.")
        header.append(drawn)
    if not np.allclose(initial,stock,rtol=1e-9,atol=1e-8):
        raise ArithmeticError('Cold-stock origins are not periodic.')
    return header
