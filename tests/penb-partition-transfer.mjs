import assert from 'node:assert/strict';
import test from 'node:test';
import {associatedTransfer} from '../web/penb-result-attachment.js';

const pdf = {sha256: 'a'.repeat(64)};
const report = {pdf, record: {model_revision: 4, project_id: 'vranov', heat_kwh: 100}};
function receipt() {
  const runs = ['actual', 'reference'].map((role, index) => ({
    role, method: 'd2-partition-transfer-replay-v1', status: 'verified', transfer_verified: true,
    input_sha256: String(index).repeat(64), engine_sha256: 'e'.repeat(64), verifier_sha256: 'f'.repeat(64),
    annual_heating_kwh: 100 - index, partitions: 1, compared_hours: 8760, warmup_hours: 744, side_hours: 17520,
    maximum_errors: {surface_k: 1e-10, previous_neighbour_k: 0, room_w: 0, boundary_w: 0, storage_w: 0}
  }));
  return {schema: 'rebuild.partition-transfer.v1', model_revision: 4, project_id: 'vranov', pdf_sha256: pdf.sha256, runs};
}
test('display the pass only for both hourly runs and the matching report', () => {
  assert.equal(associatedTransfer(receipt(), report).actual.partitions, 1);
  for (const change of [
    r => r.runs.pop(), r => {r.runs[1].status = 'failed'}, r => {r.runs[0].side_hours--},
    r => {r.runs[1].maximum_errors.room_w = 0.1}, r => {r.pdf_sha256 = 'b'.repeat(64)},
    r => {r.runs[1].input_sha256 = r.runs[0].input_sha256}, r => {r.model_revision++},
    r => {r.runs[0].annual_heating_kwh++}
  ]) {
    const r = receipt();
    change(r);
    assert.equal(associatedTransfer(r, report), null);
  }
});
