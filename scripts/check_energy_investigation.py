"""Read-only smoke of the packaged MCP and Vranov reference. No sample data import."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import store,investigation,local_sources
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from scripts.check_local_plugin import validate_package

PID='ca911b49-0590-411c-ba43-6a22c9d0297a'
OUT=ROOT/'artifacts/investigation-vranov'


async def smoke():
    launcher=ROOT/'integrations/plugins/rebuild-assistant/scripts/launch_mcp.py'
    params=StdioServerParameters(command=sys.executable,args=[str(launcher)],cwd=str(launcher.parents[1]))
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize();names={t.name for t in (await client.list_tools()).tools}
            required={'get_energy_investigation','get_measurement_import_schema','upload_measured_data','read_measurement_source',
                'import_measured_series','confirm_energy_invoice','configure_energy_investigation','record_energy_investigation_check',
                'discover_local_energy_systems','configure_local_energy_connection','get_local_measurement_points','read_local_measurements','export_energy_investigation'}
            assert required<=names
            result=await client.call_tool('get_energy_investigation',{'project_id':PID});assert not result.isError,result
            data=json.loads(next(c.text for c in result.content if c.type=='text'))
            assert data['analysis']['reference']['available'] and data['analysis']['reference']['current']
            schema=await client.call_tool('get_measurement_import_schema',{});assert not schema.isError
            return dict(tools=len(names),investigation_tools=len(required),reference_read=True,schema_read=True,
                state=data['analysis']['summary']['status'],connections=len(data['connections']),
                reference_kwh=data['analysis']['reference']['heating_kwh'])


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    before=store.get(PID);before_hash=hashlib.sha256(before.model_dump_json().encode()).hexdigest()
    ref,hours=investigation.reference(before)
    assert ref['available'] and abs(sum(hours.values())-ref['heating_kwh'])<.1
    scope=(before.thermal_zones or before.rooms)[1].id
    path=store.DATA/'runs'/ref['job_id']/'baseline/eplusout.sql';info=path.stat()
    room=investigation.sql_reference(str(path),info.st_size,info.st_mtime_ns,(scope,))
    assert 0<=sum(room.values())<sum(hours.values())
    report={**validate_package(),**asyncio.run(smoke()),'native_hourly_sum_kwh':sum(hours.values()),'zone_reference_read':scope}
    after=store.get(PID);after_hash=hashlib.sha256(after.model_dump_json().encode()).hexdigest()
    assert before_hash==after_hash and before.revision==after.revision
    preservation=json.loads((OUT/'project-preservation.json').read_text())
    # A concurrently added optional schema field changes serialization, not the
    # saved house. Compare the original schema too, only when that field is null.
    omitted={'environment_review'} if after.environment_review is None else set()
    original_schema_hash=hashlib.sha256(after.model_dump_json(exclude=omitted).encode()).hexdigest()
    assert preservation['document_sha256_before'] in {after_hash,original_schema_hash}
    preservation.update(revision_after=after.revision,document_sha256_after=after_hash,model_unchanged=True,
        serialization_compatibility=dict(omitted_null_fields=sorted(omitted),original_schema_sha256=original_schema_hash),
        latest_check=dict(document_sha256_before=before_hash,document_sha256_after=after_hash))
    (OUT/'project-preservation.json').write_text(json.dumps(preservation,indent=2))
    report.update(model_unchanged=True,revision=after.revision,actual_measurement_datasets=len(investigation.read_state(PID)['datasets']),real_controller_authenticated=False)
    (OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))
