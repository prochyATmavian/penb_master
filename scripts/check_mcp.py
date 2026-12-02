"""Verify real stdio initialization/tool calls against the running local API."""
import asyncio
import json
import argparse
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    root=Path(__file__).resolve().parents[1]
    params=StdioServerParameters(command=str(root/'.venv/bin/python'),args=[str(root/'integrations/mcp_server.py')])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize();tools=await client.list_tools()
            assert len(tools.tools)>=14
            assert {'read_evidence','analyze_ifc_model','apply_ifc_storey','apply_evidence_draft'} <= {t.name for t in tools.tools}
            assert {'diagnose_room_alignment','preview_room_alignment','apply_room_alignment'} <= {t.name for t in tools.tools}
            assert {'analyze_scan_repair','record_scan_photo_review','preview_scan_repair','apply_scan_repair'} <= {t.name for t in tools.tools}
            assert {'get_building_completion','assign_building_photos','save_building_recipe','preview_building_completion','apply_building_completion','export_completed_building'} <= {t.name for t in tools.tools}
            assert {'get_map_context','load_map_context','preview_map_alignment','apply_map_alignment','get_context_shading','export_map_context'} <= {t.name for t in tools.tools}
            assert {'get_thermal_zoning','preview_thermal_zoning','apply_thermal_zoning','reset_thermal_zoning'} <= {t.name for t in tools.tools}
            assert {'get_scan_roof','preview_scan_roof','apply_scan_roof'} <= {t.name for t in tools.tools}
            projects=await client.call_tool('list_projects',{})
            assert not projects.isError
            data=projects.structuredContent['result']
            assert data
            pid=args.project or data[0]['id']
            project=await client.call_tool('get_project',{'project_id':pid})
            assert not project.isError
            review=await client.call_tool('review_project',{'project_id':pid})
            assert not review.isError
            alignment=await client.call_tool('diagnose_room_alignment',{'project_id':pid})
            assert not alignment.isError
            if args.project:
                import httpx
                doc=httpx.get(f'http://127.0.0.1:8765/api/projects/{pid}').json()
                if (doc.get('reconstruction') or {}).get('roomplan_report'):
                    audit=await client.call_tool('analyze_scan_repair',{'project_id':pid})
                    assert not audit.isError
                    zoning=await client.call_tool('get_thermal_zoning',{'project_id':pid})
                    assert not zoning.isError
                    zones=await client.call_tool('preview_thermal_zoning',{'project_id':pid,'expected_revision':doc['revision'],**((doc.get('zoning') or {}).get('parameters') or {})})
                    assert not zones.isError
                    completion=await client.call_tool('get_building_completion',{'project_id':pid})
                    assert not completion.isError
                    if doc.get('building'):
                        preview=await client.call_tool('preview_building_completion',{'project_id':pid,'expected_revision':doc['revision']})
                        assert not preview.isError
                        exported=await client.call_tool('export_completed_building',{'project_id':pid})
                        assert not exported.isError and 'replay_url' in str(exported.model_dump()),exported
                source=next(e for e in doc['evidence'] if e['kind']=='photo')
                if doc.get('site_context'):
                    context=await client.call_tool('get_map_context',{'project_id':pid})
                    assert not context.isError
                    shade=await client.call_tool('get_context_shading',{'project_id':pid,'date':'2026-10-15','hour':12})
                    assert not shade.isError
                read=await client.call_tool('read_evidence',{'project_id':pid,'asset_id':source['id']})
                assert not read.isError and any(c.type=='image' for c in read.content),read
                text=next(c.text for c in read.content if c.type=='text')
                assert source['sha256'] in text
            print(f'MCP OK: {len(tools.tools)} tools; project {pid}; get_project + review_project'+(' + actual photo pixels' if args.project else '')+' succeeded.')


parser=argparse.ArgumentParser();parser.add_argument('--project');args=parser.parse_args()
asyncio.run(main())
