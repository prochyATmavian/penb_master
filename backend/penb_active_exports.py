"""Lossless replay witnesses for the additional active supply fixed point."""
import gzip
import json
from .epb_workbench import canonical
from .penb_active_composition import plain


FIELDS=('applied_recoveries_kwh','active_supply_iteration_difference',
    'applied_ahu_result','current_ahu_result','active_origin_physical_input_sha256')


def witness(case):
    if 'active_origin_physical_input_sha256' not in case:return None
    result={key:case[key] for key in FIELDS}
    # Preserve the model's native serialization; sorted object keys must not
    # silently change the byte identity used by the physical solver.
    result['active_normalized_base_native_json']=case['active_normalized_base'].model_dump_json()
    # Annual source books retain typed supply ports. Normalize them at the
    # transport boundary, using the same lossless conversion as composition;
    # canonical() still rejects unsupported objects and non-finite numbers.
    return plain(result)


def write(destination,key,case):
    data=witness(case)
    if data is not None:
        (destination/(key+'-active-fixed-point.json.gz')).write_bytes(gzip.compress(canonical(data),mtime=0))


def verify(files,key,case):
    data=witness(case);name=key+'-active-fixed-point.json.gz'
    if data is None:
        if name in files:raise ValueError('Unexpected active-system replay witness '+key)
        return False
    if name not in files:raise ValueError('Missing active-system replay witness '+key)
    if canonical(json.loads(gzip.decompress(files[name])))!=canonical(data):
        raise ValueError('Active-system fixed point or source book changed '+key)
    return True
