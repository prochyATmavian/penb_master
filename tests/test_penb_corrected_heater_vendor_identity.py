"""A changed intermediate cannot retain a claimed native-vendor identity."""
import json
import pytest

from scripts import validate_penb_corrected_heater_vendor as verification


def test_retained_native_port_book_has_the_predeclared_identity():
    native=verification.bound_native_ports(verification.VENDOR/'native-heating-ports001.json')
    assert native['native_run_id']==1009194
    assert len(native['rows'])==8760


def test_changing_heat_and_fuel_together_cannot_fake_vendor_parity(tmp_path):
    native=json.loads((verification.VENDOR/'native-heating-ports001.json').read_text())
    # Preserve eta.8, hour count and run label while falsifying native values.
    native['rows'][0][2]*=2
    native['rows'][0][3]*=2
    fake=tmp_path/'ports.json'
    fake.write_text(json.dumps(native,ensure_ascii=False,allow_nan=False))
    with pytest.raises(AssertionError):verification.bound_native_ports(fake)
