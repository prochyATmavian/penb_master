"""Exact-type fast return preserves the complete original plain() contract."""
import ast
import hashlib
import json
import math
from pathlib import Path
import struct

import numpy as np
import pytest

from backend import penb_active_composition as current

ROOT=Path(__file__).resolve().parents[1]
BEFORE=ROOT/'artifacts/penb-full-chain-2026-10-29/plain-fast001/before-penb_active_composition.py'
BEFORE_SHA='07cd83f08c3a259435315b40048ba98d9523d4880a5e536a18b7296062b4266f'


def original():
    assert hashlib.sha256(BEFORE.read_bytes()).hexdigest()==BEFORE_SHA
    tree=ast.parse(BEFORE.read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='plain')
    namespace={'np':np}
    exec(compile(ast.Module(body=[function],type_ignores=[]),'<exact-original-plain>','exec'),namespace)
    return namespace['plain']


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def test_removing_two_literal_fastpath_statements_restores_the_entire_previous_AST():
    previous=ast.parse(BEFORE.read_text());now=ast.parse((ROOT/'backend/penb_active_composition.py').read_text())
    function=next(n for n in now.body if isinstance(n,ast.FunctionDef) and n.name=='plain')
    expected=ast.parse('value_type=type(value)\nif value is None or value_type is str or value_type is bool or value_type is int or value_type is float:\n    return value').body
    assert ast.dump(ast.Module(body=function.body[:2],type_ignores=[]),include_attributes=False)==ast.dump(ast.Module(body=expected,type_ignores=[]),include_attributes=False)
    function.body=function.body[2:]
    assert ast.dump(now,include_attributes=False)==ast.dump(previous,include_attributes=False)


@pytest.mark.parametrize('value',[None,False,True,0,2**200,'ČSN / místnost',-0.,1.2345678901234567,1e-200,1e200])
def test_exact_primitives_keep_value_type_identity_and_canonical_bytes(value):
    old=original()(value);new=current.plain(value)
    assert type(new) is type(old) is type(value)
    assert new is value and old is value
    assert canonical(new)==canonical(old)
    if type(value) is float:assert struct.pack('!d',new)==struct.pack('!d',old)


@pytest.mark.parametrize('value',[float('nan'),float('inf'),float('-inf')])
def test_nonfinite_primitives_are_not_coerced_or_silently_made_serializable(value):
    old=original()(value);new=current.plain(value)
    assert old is value and new is value
    for result in (old,new):
        with pytest.raises(ValueError):canonical(result)


@pytest.mark.parametrize('value',[np.float64(2.5),np.int64(7),np.bool_(True)])
def test_numpy_scalars_remain_in_the_original_branch(value):
    assert original()(value) is value and current.plain(value) is value
    assert type(current.plain(value)) is type(value)


def test_nested_numpy_arrays_tuples_and_negative_zero_have_identical_JSON():
    value={'scalar':-0.,'rows':({'vector':np.array([1e-200,-0.,7.],dtype=np.float64)},),
        'f32':np.array([1.234567,5.],dtype=np.float32),'integer':np.arange(4)}
    assert canonical(current.plain(value))==canonical(original()(value))


def test_float_subclass_with_model_dump_uses_the_original_model_branch():
    class Declared(float):
        def model_dump(self,*,mode):return dict(mode=mode,selected='original model branch')
    value=Declared(2.5)
    assert current.plain(value)==original()(value)==dict(mode='json',selected='original model branch')


def test_custom_metaclass_cannot_impersonate_an_exact_primitive_type():
    class EqualAll(type):
        def __eq__(self,other):return True
    class Declared(metaclass=EqualAll):
        def model_dump(self,*,mode):return dict(mode=mode,selected='custom model')
    value=Declared()
    assert current.plain(value)==original()(value)==dict(mode='json',selected='custom model')


def test_unrecognized_custom_objects_and_non_recursive_model_dump_keep_original_behavior():
    value=object()
    assert current.plain(value) is original()(value) is value
    class Declared:
        def __init__(self):self.value={'opaque':np.array([1.])}
        def model_dump(self,*,mode):return self.value
    model=Declared()
    assert current.plain(model) is original()(model) is model.value
    with pytest.raises(TypeError):canonical(current.plain(model))
