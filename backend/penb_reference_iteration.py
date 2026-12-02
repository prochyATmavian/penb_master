"""Reproduce a bounded cached-reference artefact, never a physical model.

The public EPB 2021 mixed ON/OFF example has iterative calculation enabled.
Its 13 temperature discrepancies all encode the previous interval's input
when the input changes by less than Excel's documented default 0.001.
Prediction uses inputs only; expected temperatures are never inspected here.
This is an explanation of that saved example, not a general Excel emulator.
"""
import math

EXCEL_DEFAULT_MAXIMUM_CHANGE = .001
DEFAULT_SOURCE = 'https://support.microsoft.com/en-gb/excel/remove-or-allow-a-circular-reference-in-excel?nochrome=true'


def cached_emitter_inputs(rows, *, iteration_enabled, maximum_change):
    if not isinstance(iteration_enabled, bool):
        raise ValueError('Iteration setting must be explicit.')
    if not math.isfinite(maximum_change) or maximum_change < 0:
        raise ValueError('Invalid reference convergence threshold.')
    previous = None
    result = []
    for row in rows:
        current = row['energy_input_kwh']
        if not math.isfinite(current) or current < 0:
            raise ValueError('Invalid reference emitter input.')
        held = bool(iteration_enabled and previous is not None and current > 0 and previous > 0
            and 0 < abs(current - previous) < maximum_change)
        result.append(dict(interval=row['interval'],energy_input_kwh=previous if held else current,
            previous_interval_input_used=held,input_change_kwh=None if previous is None else current-previous))
        # The previous *external input*, not a recursively held output, is the
        # independently observed pattern of this particular published run.
        previous = current
    return result
