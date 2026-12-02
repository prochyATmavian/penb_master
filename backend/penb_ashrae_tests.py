"""Separate ASHRAE 140-2017/native-vendor input experiments, using the EPB kernel.

Case numbers are NOT identifiers of equivalent ISO 52016 test inputs. This
module neither imports published outcomes into the solver nor grants normative
acceptance. Vendor operands, source evidence and numerical execution are
reported separately. No informative ASHRAE example input is a normative fixture.
"""
from __future__ import annotations

import base64
import csv
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from . import penb_hourly
from .models import Model
from .penb_normative import Basis

FAMILY = 'public-DEK-ASHRAE-140-2017-native-benchmark'
DATA = Path(__file__).resolve().parents[1] / 'validation/penb/deksoft-ashrae-current-2026-10-25'
CASE_IDS = ('600', '600FF', '640', '900', '900FF', '940')
# Independently downloaded immutable originals; 900's page anchor is wrong.
NATIVE = {
    '600': ('600-published.dkp', '09eda42c4753caab1c4dd54bf45902edbd4fffaa431c1bff8595cf9c7418bf9d'),
    '600FF': ('600FF-published.dkp', '2ac5dec08dc4d8b3188a59ad8530fdbb4cddfc36a42738352a1da6cea518648b'),
    '640': ('640-published.dkp', 'ede5699959c96061e7c5e1dfb5ef010124a05ae3f43ab3b3f08d37c2fa8feb54'),
    '900': ('unlinked-candidate-565.dkp', '03abbebb0df9c380167d907b4fb9dbde4473dc16216e6929ba45d8d0991d00c3'),
    '900FF': ('900FF-published.dkp', 'd8c0fe030102bbfddb2a0e0a90ad7162505ac6d34883fe6669e98ae8450e3412'),
    '940': ('940-published.dkp', '6d23ea5c55b03552854b2bcb52c522f1753024dbb7c555bd92d002c588583542'),
}
GROUPS = ('geometry_and_zone_capacity', 'surfaces', 'gain_and_control_distribution',
          'environment_and_initial_state', 'annual_hourly_operands', 'warmup_hourly_operands')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


class AshraeZone(penb_hourly.HourlyZone):
    """Explicit annual vendor experiment; every physical operand remains required.

    Only the time-axis validator is replaced. The inherited physical surfaces,
    ranges and the unchanged production matrix solver are retained. This is an
    EPB-method calculation of ASHRAE-family inputs, not ASHRAE method approval.
    """
    method: Literal['ASHRAE-140-2017-inputs/ISO-52016-1-nodal-method']
    case_id: Literal['600', '600FF', '640', '900', '900FF', '940']
    control_temperature: Literal['operative']
    volume_m3: float = Field(gt=0, le=1e8)
    input_status: Literal['native_transcription_unreviewed', 'declared_diagnostic_substitution', 'synthetic_verification']
    iso_fixture_operands_reused: bool
    assumptions_and_mismatches: list[str]
    warmup_hours: int = Field(ge=0, le=8760)
    warmup_policy: Literal['previous_year_tail', 'repeat_first_days', 'explicit_native_prefix', 'none']
    warmup_basis: Basis
    hours: list[penb_hourly.Hour] = Field(min_length=8760, max_length=17520)

    @model_validator(mode='after')
    def sequence(self):
        if self.warmup_hours % 24 or len(self.hours) != 8760 + self.warmup_hours:
            raise ValueError('ASHRAE experiment requires whole warmup days plus exactly 8760 annual hours.')
        if (self.warmup_hours == 0) != (self.warmup_policy == 'none'):
            raise ValueError('Zero warmup and policy none must be specified together.')
        if len({s.id for s in self.surfaces}) != len(self.surfaces):
            raise ValueError('Surface identifiers must be unique.')
        if len({s.hri_w_m2k for s in self.surfaces}) != 1:
            raise ValueError('This kernel requires one common interior radiative coefficient.')
        annual = self.hours[self.warmup_hours:]
        months = [m for m, count in enumerate(penb_hourly.MONTH_HOURS, 1) for _ in range(count)]
        for n, (hour, month) in enumerate(zip(annual, months)):
            if hour.month != month or hour.hour_ending != n % 24 + 1:
                raise ValueError(f'Invalid annual standard-time calendar at hour {n + 1}.')
        prefix = self.hours[:self.warmup_hours]
        expected = (annual[-self.warmup_hours:] if self.warmup_policy == 'previous_year_tail'
                    else annual[:self.warmup_hours] if self.warmup_policy == 'repeat_first_days' else None)
        if expected is not None and prefix != expected:
            raise ValueError('Warmup operands do not equal the declared source sequence.')
        planes = {s.solar_plane for s in self.surfaces}
        for n, hour in enumerate(self.hours):
            if hour.hour_ending != n % 24 + 1:
                raise ValueError('Warmup must retain source hour-ending order.')
            if planes - hour.irradiation_w_m2.keys():
                raise ValueError('Missing surface-plane irradiance.')
            if self.solar_data_policy == 'nonnegative' and any(v < 0 for v in hour.irradiation_w_m2.values()):
                raise ValueError('Negative irradiance under nonnegative policy.')
        if self.case_id.endswith('FF') and (self.heating_capacity_w != 0 or self.cooling_capacity_w != 0):
            raise ValueError('Free-floating cases require explicitly zero heating and cooling capacity.')
        return self


def native_inventory(data: Path = DATA) -> dict:
    cases = []
    for case_id, (filename, expected) in NATIVE.items():
        path = data / filename
        if not path.is_file() or sha(path) != expected:
            raise ValueError(f'Changed or missing original native source for {case_id}: {path}')
        try:
            salted = base64.b64decode(path.read_bytes()).startswith(b'Salted__')
        except ValueError:
            salted = False
        cases.append(dict(case_id=case_id, path=str(path), sha256=expected,
                          source_kind='published_page_anchor' if case_id != '900' else 'unlinked_public_candidate',
                          encrypted_openssl_salted=salted, operands_decoded=False))
    duplicate = data / '900-published.dkp'
    duplicate_verified = duplicate.is_file() and sha(duplicate) == NATIVE['900FF'][1]
    return dict(family=FAMILY, cases=cases, unique_native_payloads=len({c['sha256'] for c in cases}),
                published_900_anchor_returns_900FF=duplicate_verified,
                normative_acceptance=False, same_numbers_imply_same_iso_inputs=False)


def decode_zone_profile(path: Path, *, floor_area_m2: float, volume_m3: float) -> dict:
    """Decode the supported native CSV, fail on unimplemented calendar choices.

    Modes are documented IN the CSV. The typical-week mode is currently safe
    only when all seven days and the extraordinary day have identical profiles;
    this exactly covers the captured 640+940 profile without guessing holidays.
    """
    if floor_area_m2 <= 0 or volume_m3 <= 0:
        raise ValueError('Positive source floor area and volume required.')
    rows = list(csv.reader(io.StringIO(path.read_text(encoding='utf-8-sig')), delimiter=';'))
    if len(rows) != 8769 or any(len(row) != 35 for row in rows):
        raise ValueError('Expected the native 9-header + 8760-row, 35-column zone CSV.')
    if rows[8][0:3] != ['hour p/y', 'hour p/d', 'day p/y']:
        raise ValueError('Unknown native profile header.')
    body = rows[9:]
    if any(row[0] != str(n + 1) or row[1] != str(n % 24 + 1) for n, row in enumerate(body)):
        raise ValueError('Native profile hourly calendar is discontinuous.')
    def number(value):
        return float(value.replace(',', '.'))
    def column(col):
        mode = rows[5][col]
        if mode == '0':
            return [number(body[0][col])] * 8760
        if mode == '2':
            if any(not row[col] for row in body):
                raise ValueError('Missing annual profile operand.')
            return [number(row[col]) for row in body]
        if mode == '1':
            if any(not row[col] for row in body[:192]):
                raise ValueError('Incomplete source typical week / extraordinary day.')
            days = [[number(row[col]) for row in body[n:n + 24]] for n in range(0, 192, 24)]
            if any(day != days[0] for day in days[1:]):
                raise ValueError('Nonidentical typical / extraordinary days require independently verified calendar mapping.')
            return days[0] * 365
        raise ValueError('Unknown source profile mode.')
    if rows[0][15] != '1 - 1/h' or column(15) != [1.] * 8760:
        raise ValueError('Only explicit air-change-per-hour native ventilation is currently decoded.')
    heating, cooling, n, people, appliances = [column(c) for c in (11, 12, 14, 19, 20)]
    return dict(source_path=str(path), source_sha256=sha(path), source_kind='supported_native_csv_export',
                modes={rows[8][c]: rows[5][c] for c in (11, 12, 14, 19, 20)},
                schedule_policy='constant_or_explicit_annual_or_identical_8_typical_days',
                hours=[dict(heating_setpoint_c=h, cooling_setpoint_c=c,
                            airflow_m3_h=float(Decimal(str(a)) * Decimal(str(volume_m3))),
                            internal_gains_w=float((Decimal(str(p)) + Decimal(str(e))) * Decimal(str(floor_area_m2))))
                       for h, c, a, p, e in zip(heating, cooling, n, people, appliances)],
                control_temperature_in_csv=False, radiant_fractions_in_csv=False,
                normative_acceptance=False)


def operand_groups(case: AshraeZone) -> dict:
    data = case.model_dump(mode='json')
    for surface in data['surfaces']:
        if surface.get('nodal_conductance') is not None:
            surface['nodal_conductance'].pop('source_basis', None)
    return dict(
        geometry_and_zone_capacity={k: data[k] for k in ('floor_area_m2', 'volume_m3', 'air_furniture_capacity_j_m2k', 'air_capacity_wh_m3k', 'thermal_bridges_w_k')},
        surfaces=sorted(data['surfaces'], key=lambda row: row['id']),
        gain_and_control_distribution={k: data[k] for k in ('internal_convective_fraction', 'solar_convective_fraction', 'heating_convective_fraction', 'cooling_convective_fraction', 'heating_capacity_w', 'cooling_capacity_w', 'control_temperature')},
        environment_and_initial_state={k: data[k] for k in ('solar_data_policy', 'sky_temperature_difference_k', 'initial_temperature_c', 'warmup_hours', 'warmup_policy')},
        annual_hourly_operands=data['hours'][case.warmup_hours:],
        warmup_hourly_operands=data['hours'][:case.warmup_hours])


class EvidenceFile(Model):
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    locator: str = Field(min_length=3)
    role: Literal['native_input', 'supported_native_export', 'independent_transcription', 'normative_source', 'capture']

    def verify(self, root: Path):
        path = Path(self.path)
        path = path if path.is_absolute() else root / path
        if not path.is_file() or sha(path) != self.sha256:
            raise ValueError(f'Changed or missing evidence file: {self.path}')


class EquivalenceReceipt(Model):
    family: Literal['public-DEK-ASHRAE-140-2017-native-benchmark']
    case_id: Literal['600', '600FF', '640', '900', '900FF', '940']
    producer: Literal['DEKSOFT', 'Energie', 'REBUILD']
    capture_method: str = Field(min_length=5)
    group_sha256: dict[str, str]
    evidence: list[EvidenceFile] = Field(min_length=1)
    unresolved_operands: list[str]
    independently_transcribed_from_native: bool

    @model_validator(mode='after')
    def groups(self):
        if set(self.group_sha256) != set(GROUPS):
            raise ValueError('Receipt must account for every physical operand group.')
        if any(len(s) != 64 or any(c not in '0123456789abcdef' for c in s) for s in self.group_sha256.values()):
            raise ValueError('Invalid operand group hash.')
        return self


def compare_receipt(case: AshraeZone, receipt: EquivalenceReceipt, *, root: Path) -> dict:
    if receipt.case_id != case.case_id:
        raise ValueError('Receipt belongs to a different case.')
    for source in receipt.evidence:
        source.verify(root)
    hashes = {name: canonical_sha(value) for name, value in operand_groups(case).items()}
    matches = {name: hashes[name] == receipt.group_sha256[name] for name in GROUPS}
    source_roles = {e.role for e in receipt.evidence}
    evidence_complete = (receipt.producer != 'REBUILD' and receipt.independently_transcribed_from_native
                         and bool(source_roles & {'supported_native_export', 'independent_transcription'})
                         and 'native_input' in source_roles and not receipt.unresolved_operands)
    return dict(producer=receipt.producer, all_operand_hashes_equal=all(matches.values()), group_matches=matches,
                evidence_files_verified=True, independent_native_evidence_complete=evidence_complete,
                unresolved_operands=receipt.unresolved_operands,
                equivalence_ready_for_review=all(matches.values()) and evidence_complete,
                independence_requires_human_source_review=True, normative_acceptance=False,
                project_vendor_tolerance=None, new_acceptance_limit_introduced=False)


def execute(case: AshraeZone, *, include_hourly=True, trace_hours=()) -> dict:
    """Actually execute the unchanged EPB kernel on explicit ASHRAE-family inputs."""
    if not isinstance(case, AshraeZone):
        raise TypeError('An explicitly validated AshraeZone is required; ISO same-number fixtures are not interchangeable.')
    result = penb_hourly.calculate(case, include_hourly=include_hourly, trace_hours=trace_hours)
    result.update(test_family=FAMILY, case_id=case.case_id, warmup_hours=case.warmup_hours,
                  warmup_policy=case.warmup_policy, control_temperature=case.control_temperature,
                  test_adapter_sha256=sha(Path(__file__)),
                  operand_group_sha256={name: canonical_sha(value) for name, value in operand_groups(case).items()},
                  normative_acceptance=False, vendor_equivalence_accepted=False,
                  expected_outputs_used_as_solver_inputs=False, iso_fixture_reused=case.iso_fixture_operands_reused,
                  input_status=case.input_status, assumptions_and_mismatches=case.assumptions_and_mismatches)
    result['limitations'].append('Separate native-vendor ASHRAE input experiment; not the ISO same-number test or an accepted ASHRAE suite.')
    return result


def displayed_u_resistance(u_w_m2k: float, surface: penb_hourly.HourlySurface) -> float:
    """Series-resistance identity for a declared steady uniform-air condition.

    Inverting a rounded U does not recover an unpublished physical layer R.
    This helper only makes that diagnostic assumption explicit and auditable.
    """
    if u_w_m2k <= 0:
        raise ValueError('Positive displayed U required.')
    resistance = 1/u_w_m2k - 1/(surface.hci_w_m2k+surface.hri_w_m2k) - 1/(surface.hce_w_m2k+surface.hre_w_m2k)
    if resistance <= 0:
        raise ValueError('Displayed U and declared film resistances imply nonpositive construction resistance.')
    return resistance


def decode_original_tmy_temperature_ghi(path: Path) -> dict:
    """Original TMY fields from primary NREL SUNREL manual, Appendix B/B-1.

    This is record decoding, not a solar-time conversion/transposition method.
    No informative processed weather is adopted. DNI missing-value semantics
    and its transposition remain outside this deliberately bounded decoder.
    """
    from datetime import datetime, timedelta
    rows = path.read_text(encoding='ascii').splitlines()
    if len(rows) != 8760 or any(len(row) != 132 for row in rows):
        raise ValueError('Original TMY requires8760 fixed132-character records.')
    records=[]
    for n,row in enumerate(rows):
        expected=datetime(2021,1,1)+timedelta(hours=n)
        month,day,hour=int(row[7:9]),int(row[9:11]),int(row[11:13])
        if (month,day,hour)!=(expected.month,expected.day,expected.hour+1):
            raise ValueError('Unexpected original TMY record calendar.')
        t=int(row[103:107])/10
        ghi=int(row[54:58])/3.6
        if not -80 <= t <= 80 or not 0 <= ghi <= 1500:
            raise ValueError('Missing or invalid TMY temperature/GHI; no fallback or clipping.')
        records.append(dict(month=month,day=day,hour_ending=hour,temperature_c=t,ghi_w_m2=ghi))
    monthly=[dict(month=m,temperature_mean_c=sum(r['temperature_c'] for r in records if r['month']==m)/count,
                  ghi_kwh_m2=sum(r['ghi_w_m2'] for r in records if r['month']==m)/1000)
             for m,count in enumerate(penb_hourly.MONTH_HOURS,1)]
    return dict(path=str(path),sha256=sha(path),records=records,monthly=monthly,
                annual_mean_temperature_c=sum(r['temperature_c'] for r in records)/8760,
                annual_ghi_kwh_m2=sum(r['ghi_w_m2'] for r in records)/1000,
                field_definition_source='https://docs.nlr.gov/docs/fy02osti/30193.pdf',
                field_definition_locator='AppendixB,B-1: TMY drybulb104–107/10; global-horizontal55–58kJm-2/3.6',
                time_policy='untransformed_original_TMY_solar_record_order',
                normative_test_acceptance=False,solar_transposition_verified=False)
