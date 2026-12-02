"""Private, typed JSON checkpoints before any PENB reporting operation.

This is a transport boundary, not cached method approval. A reader uses a
fixed type registry, never imports a type named by a file and never executes
pickle. Native model JSON and binary array bytes retain exact operands.
"""
import base64
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

import numpy as np
from pydantic import BaseModel

VERSION = 'penb-private-calculation-checkpoint-v1'
TAG = '__rebuild_checkpoint_type__'
PHASES = ('calculated', 'calculated_with_before', 'render_ready')


def _registry():
    from .epb_building import Building
    from .models import Document
    from .penb_assessment_models import Assessment
    from .penb_active_ahu_models import BoundActiveSupply
    return {c.__name__: c for c in (Building, Document, Assessment, BoundActiveSupply)}


def _encode(value):
    if isinstance(value, BaseModel):
        name = type(value).__name__
        if _registry().get(name) is not type(value):
            raise TypeError('Unregistered checkpoint model: ' + name)
        # Pydantic's default JSON serializer can turn a constructed NaN/Inf
        # into null. Inspect the original Python fields first; parsing that
        # already lossy JSON alone would not detect the changed operand.
        _encode(value.model_dump(mode='python'))
        native = value.model_dump_json()
        json.loads(native, parse_constant=_bad_constant, parse_float=_finite_float)
        return {TAG: 'model', 'name': name, 'native_json': native}
    if isinstance(value, np.ndarray) or isinstance(value, np.generic):
        array = np.asarray(value)
        if array.dtype.kind not in 'biuf' or not np.isfinite(array).all():
            raise ValueError('Checkpoint arrays must contain finite real numbers.')
        return {TAG: 'numpy_scalar' if isinstance(value, np.generic) else 'ndarray',
                'dtype': array.dtype.str, 'shape': list(array.shape),
                'bytes': base64.b64encode(array.tobytes(order='C')).decode('ascii')}
    if isinstance(value, dict):
        if any(type(k) is not str for k in value):
            raise TypeError('Checkpoint mapping keys must be strings.')
        if TAG in value:
            return {TAG: 'mapping', 'items': [[k, _encode(v)] for k, v in value.items()]}
        return {k: _encode(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return {TAG: 'tuple', 'items': [_encode(v) for v in value]}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is float:
        if not np.isfinite(value):
            raise ValueError('Checkpoint numbers must be finite.')
        return value
    raise TypeError('Unsupported checkpoint value: ' + type(value).__name__)


def _bad_constant(value):
    raise ValueError('Nonfinite JSON value: ' + value)


def _finite_float(value):
    result=float(value)
    if not np.isfinite(result):
        raise ValueError('Nonfinite JSON exponent: ' + value)
    return result


def _decode(value):
    if isinstance(value, list):
        return [_decode(v) for v in value]
    if not isinstance(value, dict):
        return value
    kind = value.get(TAG)
    if kind is None:
        return {k: _decode(v) for k, v in value.items()}
    if kind == 'model' and set(value) == {TAG, 'name', 'native_json'}:
        cls = _registry().get(value['name'])
        if cls is None:
            raise ValueError('Unknown checkpoint model.')
        json.loads(value['native_json'], parse_constant=_bad_constant, parse_float=_finite_float)
        result = cls.model_validate_json(value['native_json'])
        if result.model_dump_json() != value['native_json']:
            raise ValueError('Native checkpoint model serialization changed.')
        return result
    if kind == 'tuple' and set(value) == {TAG, 'items'}:
        return tuple(_decode(v) for v in value['items'])
    if kind == 'mapping' and set(value) == {TAG, 'items'}:
        result = {}
        for k, v in value['items']:
            if type(k) is not str or k in result:
                raise ValueError('Invalid checkpoint mapping.')
            result[k] = _decode(v)
        return result
    if kind in ('ndarray', 'numpy_scalar') and set(value) == {TAG, 'dtype', 'shape', 'bytes'}:
        dtype = np.dtype(value['dtype'])
        shape = value['shape']
        if dtype.kind not in 'biuf' or not isinstance(shape, list) or any(type(n) is not int or n < 0 for n in shape):
            raise ValueError('Invalid checkpoint array type or shape.')
        raw = base64.b64decode(value['bytes'], validate=True)
        size = 1
        for n in shape:
            size *= n
        if len(raw) != size * dtype.itemsize:
            raise ValueError('Invalid checkpoint array byte count.')
        result = np.frombuffer(raw, dtype=dtype).copy().reshape(shape)
        if not np.isfinite(result).all() or kind == 'numpy_scalar' and shape:
            raise ValueError('Invalid checkpoint array values.')
        return result[()] if kind == 'numpy_scalar' else result
    raise ValueError('Unknown or malformed checkpoint transport tag.')


def write(directory, payload, *, implementation, phase='calculated'):
    """Commit payload first, then an atomic receipt; a failure is never PASS."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    name = phase + '.json.gz'
    if phase not in PHASES:
        raise ValueError('Unknown checkpoint phase.')
    envelope = dict(version=VERSION, phase=phase, implementation=implementation,
                    method_acceptance_cached=False, can_issue=False, payload=_encode(payload))
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.checkpoint-', delete=False) as out:
            temporary = Path(out.name)
            with gzip.GzipFile(fileobj=out, mode='wb', mtime=0) as compressed:
                with io.TextIOWrapper(compressed, encoding='utf-8') as stream:
                    json.dump(envelope, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            out.flush()
            os.fsync(out.fileno())
        target = directory / name
        os.replace(temporary, target)
        temporary = None
        receipt = dict(version=VERSION, phase=phase, filename=name,
                       sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                       bytes=target.stat().st_size,
                       implementation_sha256=implementation['sha256'],
                       method_acceptance_cached=False, can_issue=False)
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.receipt-', mode='w', encoding='utf-8', delete=False) as out:
            temporary = Path(out.name)
            json.dump(receipt, out, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, directory / (phase + '-receipt.json'))
        temporary = None
        return receipt
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load(directory, *, implementation, phase='calculated'):
    """Require the exact calculation implementation and runtime before use."""
    if phase not in PHASES:
        raise ValueError('Unknown checkpoint phase.')
    directory = Path(directory)
    receipt = json.loads((directory / (phase + '-receipt.json')).read_text())
    name = phase + '.json.gz'
    if receipt.get('version') != VERSION or receipt.get('filename') != name:
        raise ValueError('Invalid checkpoint receipt.')
    raw = (directory / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != receipt.get('sha256') or len(raw) != receipt.get('bytes'):
        raise ValueError('Checkpoint bytes changed.')
    envelope = json.loads(gzip.decompress(raw), parse_constant=_bad_constant, parse_float=_finite_float)
    if envelope.get('version') != VERSION or envelope.get('phase') != phase:
        raise ValueError('Invalid checkpoint envelope.')
    if envelope.get('implementation') != implementation or receipt.get('implementation_sha256') != implementation['sha256']:
        raise ValueError('Checkpoint requires the original calculation source and runtime.')
    if envelope.get('method_acceptance_cached') is not False or envelope.get('can_issue') is not False:
        raise ValueError('A checkpoint cannot grant method approval or issuance.')
    return _decode(envelope['payload'])
