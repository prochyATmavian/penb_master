#!/usr/bin/env python3
"""Publish saved BGFINAL evidence without executing a solver or contacting a vendor.

The report separates case readiness, document QA, repeatability, and unresolved
cross-vendor numerical equivalence. Vendor source files and licensed standards
are deliberately not copied into the public report directory.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import json
import math
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE = ROOT / "artifacts/penb-ground-final-2026-10-26"
DEFAULT_WEB = ROOT / "web/verification/penb-ground-final-2026-10-26"
ROLE_CASES = {"actual": "actual", "classification": "reference", "requirement": "reference_requirement"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Evidence:
    def __init__(self):
        self.files: dict[str, dict] = {}

    def bind(self, path: Path) -> dict:
        path = path.resolve()
        record = {"path": str(path.relative_to(ROOT)), "sha256": sha(path), "bytes": path.stat().st_size}
        self.files[record["path"]] = record
        return record

    def read(self, path: Path):
        self.bind(path)
        return json.loads(path.read_text(encoding="utf-8-sig"))

    def text(self, path: Path) -> str:
        self.bind(path)
        return path.read_text(encoding="utf-8-sig")


def series(path: Path, hour_key: str, columns: dict[str, str], evidence: Evidence) -> dict[str, list[float]]:
    evidence.bind(path)
    op = gzip.open if path.suffix == ".gz" else open
    with op(path, "rt", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 8760 or [int(row[hour_key]) for row in rows] != list(range(1, 8761)):
        raise ValueError(f"Not an exact non-duplicated 1..8760 calendar: {path}")
    if any(row.get("zone_id", "Z1") != "Z1" for row in rows):
        raise ValueError(f"This report supports exactly one zone Z1: {path}")
    out = {key: [float(row[column]) for row in rows] for key, column in columns.items()}
    if not all(math.isfinite(x) for values in out.values() for x in values):
        raise ValueError(f"Non-finite hourly value: {path}")
    if any(x < 0 for x in out["power_w"]):
        raise ValueError(f"Negative heating power: {path}")
    return out


def statistics(left: list[float], right: list[float], power=False) -> dict:
    delta = [a - b for a, b in zip(left, right)]
    out = {"hours": 8760, "max_abs": max(map(abs, delta)),
           "rms": math.sqrt(math.fsum(x*x for x in delta) / 8760),
           "sum_abs": math.fsum(map(abs, delta)),
           "first_different_hour": next((i+1 for i, x in enumerate(delta) if x != 0), None)}
    if power:
        out.update(unit="W", energy_unit="kWh", own_kwh=math.fsum(left)/1000,
                   native_kwh=math.fsum(right)/1000, difference_kwh=math.fsum(delta)/1000,
                   sum_abs_kwh=math.fsum(map(abs, delta))/1000)
        cursor = 0
        monthly = []
        for month, days in enumerate((31,28,31,30,31,30,31,31,30,31,30,31), 1):
            end = cursor + 24*days
            monthly.append({"month": month, "own_kwh": math.fsum(left[cursor:end])/1000,
                            "native_kwh": math.fsum(right[cursor:end])/1000,
                            "difference_kwh": math.fsum(delta[cursor:end])/1000})
            cursor = end
        out["monthly"] = monthly
    else:
        out["unit"] = "K for differences, degC for source temperatures"
    return out


def first_number(text: str, pattern: str) -> float:
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"Missing source field: {pattern}")
    return float(match.group(1).replace(",", "."))


def compact_qa(path: Path | None, pdf: Path, evidence: Evidence) -> dict:
    if path is None:
        return {"status": "pending_current_file_visual_receipt", "verified_for_current_PDF": False,
                "reason": "No full004 visual QA receipt was supplied; older PDF QA is not reused."}
    data = evidence.read(path)
    serialized = json.dumps(data, ensure_ascii=False)
    if sha(pdf) not in serialized:
        raise ValueError("Visual QA receipt does not identify the current full004 PDF SHA256")
    if not data.get("all32pages_covered_by_visual_or_unchanged_text_evidence") or data.get("remaining_visual_or_content_defects"):
        raise ValueError("Current visual receipt does not cover all pages without unresolved defects")
    if not data.get("specialist_K_blank") or not data.get("PDF_final_content_accepted_for_this_synthetic_case"):
        raise ValueError("Current visual receipt does not accept this synthetic unsigned document")
    return {"status": "current_PDF_receipt_bound", "verified_for_current_PDF": True,
            "source": evidence.bind(path), "receipt": data,
            "meaning": "Independent current-file QA receipt; does not approve calculation methods."}


def build(base: Path, full: Path, pdf_qa: Path | None, evidence: Evidence) -> dict:
    result = evidence.read(full / "result.json")
    completion = evidence.read(full / "completion.json")
    checks = evidence.read(full / "checks.json")
    replay = evidence.read(full / "replay.stdout.json")
    archive_check = evidence.read(full / "archive-binding-check.json")
    worker_calls = evidence.read(full / "worker-annual-calls.json")
    source_guard = evidence.read(full / "source-guard.json")
    freeze = ROOT / source_guard["manifest_path"] if not Path(source_guard["manifest_path"]).is_absolute() else Path(source_guard["manifest_path"])
    evidence.bind(freeze)
    if sha(freeze) != source_guard["manifest_sha256"]:
        raise ValueError("Full-run source freeze hash differs")
    cfg = evidence.bind(full / "configuration.json")
    pdf = evidence.bind(full / "report.pdf")
    replay_zip = evidence.bind(full / "replay.zip")
    assert completion["checks"] == completion["passed"] == len(checks) == 34
    assert all(row["passed"] for row in checks)
    assert cfg["sha256"] == completion["configuration_sha256"] == result["configuration_sha256"]
    assert pdf["sha256"] == archive_check["PDF_sha256"] == result["document_export_verification"]["sha256"]
    assert result["document_export_verification"]["pages"] == archive_check["PDF_pages"] == 32
    assert result["case_readiness"]["can_generate_complete_unsigned_penb"] is True
    assert result["can_issue"] is False and all(v == "" for v in result["signature_block"].values())
    assert replay["status"] == "reproduced" and replay["hours_per_case"] == 8760
    assert completion["production_database_used"] is False
    locations = list((full / "data/penb-assessments").glob("*/*/actual-zones.csv.gz"))
    if len(locations) != 1:
        raise ValueError("Expected one current assessment archive")
    archive = locations[0].parent
    own_series = {role: series(archive / f"{case}-zones.csv.gz", "hour_of_year",
                   {key:key for key in ("power_w", "air_temperature_c", "radiant_temperature_c", "operative_temperature_c")}, evidence)
                  for role, case in ROLE_CASES.items()}
    own = {}
    for role, case in ROLE_CASES.items():
        c = result["cases"][case]
        env = result["envelope_actual"] if role == "actual" else result["envelope_references_by_purpose"][role]
        own[role] = {"QH_kwh": c["thermal"]["annual_heating_need_kwh"], "Uem_w_m2k": env["mean_u_w_m2k"],
                     "HT_w_k": env["htr_w_k"], "delivered_kwh": c["systems"]["annual_delivered_kwh"],
                     "NPE_before_legal_reduction_kwh": c["systems"]["annual_nonrenewable_primary_kwh"],
                     "NPE_legal_reference_kwh": None if role == "actual" else result["reference_primary_by_purpose"][role]["nonrenewable_primary_reference_kwh"],
                     "lighting_kwh": c["systems"]["end_uses"]["lighting"],
                     "monthly_QH_kwh": [m["heating_need_kwh"] for m in c["thermal"]["monthly"]]}
        if not math.isclose(math.fsum(own_series[role]["power_w"])/1000, own[role]["QH_kwh"], abs_tol=1e-8, rel_tol=0):
            raise ValueError("Current summary does not match archived hourly series")
    native = evidence.read(base / "dek/run001/native-raw-summary.json")
    branch = evidence.read(base / "dek/run001/named-purpose-audit.json")
    evidence.read(base / "dek/run001/execution-receipt.json")
    evidence.read(base / "dek/run001/prerun-contract.json")
    xml = native["XML_numeric_outputs"]
    xvalues = xml["values"]
    dek = {}
    comparisons = {"DEKSOFT_1008156": {}, "Energie_H": {}}
    for role in ROLE_CASES:
        n = native["purposes"][role]
        original = Path(n["source"]["path"])
        normalized = Path(n["series_csv"]["path"])
        if evidence.bind(original)["sha256"] != n["source"]["sha256"] or evidence.bind(normalized)["sha256"] != n["series_csv"]["sha256"]:
            raise ValueError("Native XLSX/normalized CSV source hash differs")
        ns = series(normalized, "hour_of_year", {key:key for key in own_series[role]}, evidence)
        comparisons["DEKSOFT_1008156"][role] = {key: statistics(own_series[role][key], ns[key], key=="power_w") for key in ns}
        suffix = "" if role == "actual" else "Ref"
        dek[role] = {"QH_kwh": n["heating_need_kwh"],
                     "Uem_w_m2k": float(xml["mean_u"] if role == "actual" else xml["mean_u_reference"]),
                     "Uem_printed_decimals": 6,
                     "delivered_kwh": float(xvalues["celkovaDodanaEnergie"+suffix]["converted_kwh"]),
                     "NPE_before_legal_reduction_kwh": float(xvalues["neobnovitelnaPrimarniEnergie"]["converted_kwh"]) if role == "actual" else None,
                     "NPE_legal_reference_kwh": None if role == "actual" else float(xvalues["neobnovitelnaPrimarniEnergieRef"]["converted_kwh"]),
                     "lighting_kwh": n["source_carrier_end_uses"]["lighting_electricity_kwh"],
                     "monthly_QH_kwh": n["monthly_heating_need_kwh"]}
    energie_comparison = evidence.read(base / "energie/comparison002/comparison.json")
    operator = evidence.read(base / "energie/ground-operator-audit.json")
    actual_out = evidence.text(base / "energie/native-run001/derived/Demo LT 2026.OUT.txt")
    ref_out = evidence.text(base / "energie/native-run001/derived/Demo LT 2026_REFERENCE.out.txt")
    energie = {}
    for role in ROLE_CASES:
        native_role = "actual" if role == "actual" else "reference"
        vals = energie_comparison["roles"][native_role]["native_totals_kwh"]
        ns = series(base / f"energie/comparison002/normalized/{native_role}.csv", "hour",
                    {"power_w":"need", "air_temperature_c":"Ta", "operative_temperature_c":"Top"}, evidence)
        comparisons["Energie_H"][role] = {key: statistics(own_series[role][key], ns[key], key=="power_w") for key in ns}
        out = actual_out if role == "actual" else ref_out
        energie[role] = {"QH_kwh": vals["need"], "delivered_kwh": vals["total"],
                         "Uem_w_m2k": first_number(out, r"Průměrný součinitel prostupu tepla zóny U,em:\s*([\d,]+)"),
                         "Uem_printed_decimals": 2, "NPE_before_legal_reduction_kwh": vals["primary"],
                         "NPE_legal_reference_kwh": None if role == "actual" else 1000*first_number(ref_out, r"Ref\. hodnota primární energie z neobnovitelných zdrojů za rok:\s*([\d,]+) MWh"),
                         "NPE_legal_reference_printed_halfwidth_kwh": None if role == "actual" else 0.5,
                         "lighting_kwh": vals["L"],
                         "monthly_QH_kwh": energie_comparison["roles"][native_role]["monthly_need_kwh"]["native"],
                         "same_native_reference_reused_for_two_purposes": role != "actual"}
    off = evidence.read(base / "dek/run002-periodic-off/paired-ON-OFF-comparison.json")
    off_native = evidence.read(base / "dek/run002-periodic-off/native-raw-summary.json")
    evidence.read(base / "dek/run002-periodic-off/execution-receipt.json")
    evidence.read(base / "dek/run002-periodic-off/prerun-contract.json")
    iso = evidence.read(ROOT / "artifacts/penb-closure-2026-10-26/iso940/closure-receipt.json")
    independent = evidence.read(base / "thermal/independent-implementation-review001.json")
    minimum = evidence.read(base / "thermal/floor-reference-minimum-review004.json")
    static = evidence.read(base / "visual-QA/full001-Uem-independent001.json")
    cv = evidence.read(base / "energie/cv2-p023-proxy003/native-holdout-readout.json")
    cv_run = evidence.read(base / "energie/cv2-p023-proxy003/execution-completed.json")
    evidence.read(base / "energie/cv2-p023-proxy003/predeclared.json")
    bridge = evidence.read(base / "energie/bridge-hourly-proxy001/native-holdout-readout.json")
    causal = evidence.read(base / "thermal/observer001/causal-review.json")
    qa = compact_qa(pdf_qa, full / "report.pdf", evidence)
    mcp = evidence.read(base / "installed-MCP-readonly004/completion.json")
    mcp_start = evidence.read(base / "installed-MCP-readonly004/execution-start.json")
    deploy = evidence.read(base / "deployment/reload004.json")
    if Path(mcp_start["existing_full_run"]).resolve()!=full or mcp_start["source_manifest_sha256"]!=sha(freeze):
        raise ValueError("Installed MCP receipt is not bound to this current full run/source freeze")
    if mcp["status"]!="complete" or mcp["evidence"]["annual_worker_calls"]!=0 or not deploy["original_projects_unchanged"]:
        raise ValueError("Current readonly MCP/deployment evidence is incomplete")
    components = result["verification_scope"]["components"]
    open_items = [
        {"id":"vendor_ground_operator", "reason_and_resolution":"Přísná hodinová shoda se zeminou není doložena, protože DEK a Energie používají odlišné nebo nezveřejněné dynamické převody, a uzavře ji zdrojové potvrzení jejich odporové sítě a měsíčních hranic proti přesně vymezené normové variantě."},
        {"id":"DEK_reference_route", "reason_and_resolution":"Referenční řady DEK zůstaly při přepnutí periodického kolísání beze změny, takže je nutné doložit jejich samostatné předzpracování či referenční limit a porovnat jeho působení bez přizpůsobení vstupů výsledné spotřebě."},
        {"id":"Energie_soil_capacity", "reason_and_resolution":"Hypotéza objemové kapacity zeminy 2 MJ/(m³·K) vysvětlila tištěná teplotní pásma, ale ne hodinové potřeby Energie, proto zbývá získat skutečný operand a přesný převod zeminy ze zdrojové dokumentace výrobce."},
        {"id":"native_input_precision", "reason_and_resolution":"Přísný benchmark dosud nemá společné všechny operandy kvůli nativní přesnosti osvětlení, vzduchu a pomocných příkonů, proto zbývá doložit jejich reprezentaci ve srovnávacím kontraktu, aniž by se znovu otevírala přijatá aritmetika H/TV či vzduchu."},
        {"id":"active_reference_floor_minimum_outside_BGFINAL", "reason_and_resolution":"Pro jiné budovy s aktivním referenčním minimem podlahy není doložen jeho hodinový převod, proto tato větev zůstává blokovaná do zdrojového ověření a implementace, zatímco neaktivitu v BGFINAL hlídá samostatná kontrola s deseti testy."},
    ]
    if not qa["verified_for_current_PDF"]:
        open_items.append({"id":"current_PDF_visual_QA", "reason_and_resolution":"Aktuální full004 nemá v tomto reportu připojený vizuální protokol ke stejnému SHA256 PDF, proto jej musí kontrolor doplnit pomocí volby --pdf-qa bez převzetí kontroly staršího souboru."})
    return {"schema":"ground-final-saved-evidence-report/v1", "generated_at":datetime.now(timezone.utc).isoformat(),
        "own_run":full.name, "synthetic":True, "real_building":False,
        "scope":"One uniform fully heated basement, one conditioned zone, explicit selected physical C4/F2 ground alternative, D=0 lighting, one shared constant gas H/TV source; no claim of universal building coverage.",
        "case_complete_unsigned_ready":True, "can_issue":False, "strict_vendor_same_input_parity":"unresolved_descriptive",
        "original_general_module_fully_validated":False,
        "normative_method_is_vendor_inverse_or_proxy":False,
        "HTTP_E2E":{"checks":completion["checks"], "passed":completion["passed"], "source_intake_HTTP":True,
                     "production_database_used":False, "worker_annual_calls":len(worker_calls), "installed_plugin_call_performed":False,
                     "configuration_sha256":cfg["sha256"], "source_manifest":evidence.bind(freeze)},
        "installed_plugin":{"version":mcp["plugin_version"],"transport":mcp["MCP_transport"],
                            "catalogue_tools":mcp["evidence"]["catalogue_tools"],"tool_calls":mcp["evidence"]["tool_calls"],
                            "annual_calls":0,"new_run_via_MCP_performed":False,"current_full004_readback":True,
                            "source":evidence.bind(base / "installed-MCP-readonly004/completion.json")},
        "deployment":{"original_projects_count":deploy["projects_count"],"original_projects_unchanged":True,
                      "active_reference_minimum_guard_loaded":deploy["active_reference_minimum_guard_loaded"],
                      "source":evidence.bind(base / "deployment/reload004.json")},
        "document":{"pages":32, "A_J_complete":all(s["data_available"] for s in result["protocol"]["sections"] if s["id"]!="K"),
                    "K_blank":True, "explicit_synthetic_TEST":True, "PDF":pdf, "replay":replay_zip, "visual_QA":qa,
                    "PDF_verification_does_not_approve_methods":True,
                    "energy_class":result["indicators"]["actual"]["nonrenewable_primary"]["energy_class"],
                    "ENEX_import":"User-deferred XSD/import TODO; not a calculation blocker or completed import validation."},
        "replay":{"status":replay["status"],"cases":replay["cases"],"hours_per_case":replay["hours_per_case"],
                  "meaning":"Reproduction of frozen inputs/results; not an independent normative prediction or fresh authentication."},
        "selected_method":{"ground":next(c for c in components if c["id"]=="ground"),
                           "legacy_literal_default_preserved":independent["kernel_review"]["legacy_literal_default_unchanged"],
                           "static_Rsi_and_whole_H_preserved":True,
                           "independent_static_review":evidence.bind(base / "visual-QA/full001-Uem-independent001.json"),
                           "current_floor_minimum_inactive":minimum["finding"]["BGFINAL"]["active"] is False,
                           "active_minimum_other_cases_not_accepted_by_this_report":True,
                           "reference_minimum_review":evidence.bind(base / "thermal/floor-reference-minimum-review004.json"),
                           "reference_minimum_tests":minimum["guard_test"]["tests"],
                           "component_negative_tests":independent["component_and_negative_tests"]["passed"]},
        "results":{"REBUILD":own,"Energie_H":energie,"DEKSOFT_1008156":dek},
        "metric_semantics":{"QH":"Annual sensible heating need, kWh/year; raw 8760 one-hour powers integrated without endpoint correction.",
                            "NPE_before_legal_reduction":"Actual NPE; for reference, unreduced reference carrier ledger.",
                            "NPE_legal_reference":"Legally reduced reference indicator; never compared to an unreduced carrier sum.",
                            "Energie_reference":"Only one physical native reference calculation, displayed under both own purposes; not two independent vendor tests.",
                            "printed_precision":"Reporting precision only, never a normative numerical tolerance."},
        "fresh_full004_hourly_comparison":comparisons,
        "native_named_purpose_provenance":{"DEK":branch, "numeric_or_normative_PASS":False},
        "paired_DEK_ON_OFF":{"ON_id":native["native_run_id"],"OFF_id":off_native["native_run_id"],
                             "actual_ON_QH_kwh":native["purposes"]["actual"]["heating_need_kwh"],
                             "actual_OFF_QH_kwh":off_native["purposes"]["actual"]["heating_need_kwh"],
                             "actual_difference_kwh":off["purposes"]["actual"]["statistics"]["power_w"]["annual_kwh"]["difference"],
                             "reference_byte_identical":{p:off["purposes"][p]["all_normalized_columns_byte_identical"] for p in ("classification","requirement")},
                             "bounded_inference":"For this case the reference route bypasses or overrides the actual periodic switch; no particular reference clamp formula is thereby proven.",
                             "native_annual_calls":1,"own_annual_calls":0,"normative_acceptance":False},
        "Energie_printed_ground_operator":{"actual":operator["actual_printed"],"reference":operator["reference_printed"],
                                           "unproven":operator["not_proven"]},
        "diagnostics":{"Cv2_p023":{"source":evidence.bind(base / "energie/cv2-p023-proxy003/native-holdout-readout.json"),
                                      "own_annual_calls":cv_run["annual_calls"],"new_native_annual_calls":cv["new_native_annuals"],
                                      "actual":cv["cases"]["actual"],"reference":cv["cases"]["classification"],
                                      "production_defaults_changed":False,"normative_acceptance":False},
                       "full_ground_bridge_exclusion":{"source":evidence.bind(base / "energie/bridge-hourly-proxy001/native-holdout-readout.json"),
                                                        "hypothesis_status":bridge["hypothesis_status"],
                                                        "cases":bridge["cases"],"production_changes":False},
                       "DEK_ground_causal_review":{"source":evidence.bind(base / "thermal/observer001/causal-review.json"),
                                                  "six_forward_candidates":causal["forward_diagnostics"]["comparisons"],
                                                  "outcome":causal["forward_diagnostics"]["outcome"],
                                                  "instantaneous_response_limit":causal["instantaneous_response_identification"]["limit"],
                                                  "instantaneous_source_contexts":causal["instantaneous_response_identification"]["identified_source_contexts"],
                                                  "inverse_holdout_reproduces_full_native_transition":False,
                                                  "inferred_values_never_production_inputs":True},
                       "all_inverse_observer_and_proxy_work":"Diagnostic evidence only; never substituted for production source inputs or native validation."},
        "six_ISO":{"mandatory_procedure_complete":iso["mandatory_test_procedure_complete"],
                   "independent_rows":iso["independent_hourly_rows_compared"],
                   "indicative_printed_discrepancies":iso["indicative_reference_table_discrepancies"],
                   "targets_unchanged":iso["new_targets_identical_to_original"],
                   "source_hashes_and_test_inputs_preserved":independent["preserved_7_2_link"],
                   "source_receipt":evidence.bind(ROOT / "artifacts/penb-closure-2026-10-26/iso940/closure-receipt.json"),
                   "meaning":"Six outdoor tests do not exercise this ground method; §7.2.4 does not prescribe a numerical printed-table pass tolerance."},
        "necessary_unverified_items":open_items,
        "report_generation":{"annual_calls":0,"native_requests":0,"backend_mutations":False}}


def fmt(value, decimals=3):
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}".replace(",", " ").replace(".", ",")


def render(data: dict) -> str:
    esc = html.escape
    tables = []
    for role, title in (("actual","Hodnocená budova"),("classification","Reference pro klasifikaci"),("requirement","Reference pro požadavek")):
        metrics = [("Potřeba tepla QH [kWh/rok]","QH_kwh",3),
                   ("Uem [W/(m²·K)]","Uem_w_m2k",6),
                   ("Dodaná energie [kWh/rok]","delivered_kwh",3),
                   ("NPE před právní redukcí [kWh/rok]","NPE_before_legal_reduction_kwh",3)]
        if role != "actual":
            metrics.append(("NPE po právní redukci [kWh/rok]","NPE_legal_reference_kwh",3))
        rows = "".join("<tr><td>"+esc(label)+"</td>"+"".join("<td>"+fmt(data["results"][tool][role].get(key),2 if key=="Uem_w_m2k" and tool=="Energie_H" else dec)+"</td>" for tool in ("REBUILD","Energie_H","DEKSOFT_1008156"))+"</tr>" for label,key,dec in metrics)
        tables.append(f"<h3>{title}</h3><div class='scroll'><table><thead><tr><th>Veličina</th><th>RE:BUILD full004</th><th>Energie LT H</th><th>DEK 1008156</th></tr></thead><tbody>{rows}</tbody></table></div>")
    delta_rows = []
    for vendor in ("Energie_H","DEKSOFT_1008156"):
        for role,title in (("actual","hodnocená"),("classification","reference klasifikace"),("requirement","reference požadavku")):
            c=data["fresh_full004_hourly_comparison"][vendor][role]["power_w"]
            delta_rows.append(f"<tr><td>{esc(vendor)} · {title}</td><td>{fmt(c['difference_kwh'])}</td><td>{fmt(c['max_abs'])}</td><td>{fmt(c['rms'])}</td></tr>")
    issues="".join("<li>"+esc(i["reason_and_resolution"])+"</li>" for i in data["necessary_unverified_items"])
    qa=data["document"]["visual_QA"]
    qa_text=("Aktuální protokol vizuální kontroly je svázaný se SHA256 tohoto PDF." if qa["verified_for_current_PDF"] else "Vizuální protokol full004 zatím není připojen; starší kontrolu report nepřebírá.")
    pair=data["paired_DEK_ON_OFF"]
    cv=data["diagnostics"]["Cv2_p023"]
    return f"""<!doctype html><html lang='cs'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
<title>RE:BUILD | PENB s vytápěným suterénem</title><style>
body{{font:16px/1.6 system-ui,sans-serif;color:#193a35;background:#f2f4ee;margin:0}}main{{max-width:1120px;margin:auto;padding:40px 22px}}h1{{font-size:36px;line-height:1.2}}h2{{margin-top:36px;font-size:25px}}h3{{font-size:19px}}.card{{padding:22px;background:white;border:1px solid #cedbd2;border-radius:12px;margin:18px 0}}.good{{border-left:6px solid #358064}}.warn{{border-left:6px solid #b27a28}}.actions{{display:flex;flex-wrap:wrap;gap:12px}}.actions a{{padding:10px 14px;border:1px solid #28735d;border-radius:6px;text-decoration:none}}a{{color:#24664f}}table{{width:100%;border-collapse:collapse}}td,th{{text-align:right;padding:10px 8px;border-bottom:1px solid #dce3dd;white-space:nowrap}}td:first-child,th:first-child{{text-align:left;white-space:normal}}.scroll{{overflow:auto}}small{{color:#5a7067}}li{{margin-bottom:9px}}code{{word-break:break-all;font-size:12px}}details{{margin:15px 0}}@media(max-width:700px){{h1{{font-size:28px}}td,th{{font-size:12px;padding:7px}}}}
</style></head><body><main><small>RE:BUILD · 26. 10. 2026 · skutečně uložený běh full004</small>
<h1>Testovací PENB s vytápěným suterénem</h1>
<div class='card good'><b>Vznikl úplný nepodepsaný 32stránkový dokument pro tento kontrolní případ.</b><p>Podklady prošly skutečným HTTP příjmem, výpočtem hodnocené budovy i obou referencí, exportem PDF a opakováním z reprodukčního balíčku; všech 34/34 kontrol prošlo.</p><div class='actions'><a href='PENB-BGFINAL-TEST.pdf'>Otevřít testovací PENB</a><a href='replay.zip'>Reprodukční balíček</a><a href='summary.json'>Důkazy a přesné hodnoty JSON</a></div></div>
<div class='card warn'><b>Jde o výslovně smyšlený test, nikoli PENB skutečné nemovitosti.</b><p>Jedna vytápěná zóna 8 × 10 × 2,7 m, zapuštění 1,5 m, podlaha na zemině 80 m², zasypané stěny 54 m², společný plynový zdroj vytápění/TV a osvětlení bez denního světla; podpisová část K zůstává prázdná a právní vydání vyžaduje oprávněného specialistu.</p></div>
<h2>Co nyní prošlo</h2><ul><li><a href='http-e2e.json'>34 kontrol skutečného průchodu</a>, včetně zdrojové konfigurace, aktuální EVP, částí A–J a prázdné K; produkční projekty nebyly použity.</li><li>Pracovní běh provedl {data['HTTP_E2E']['worker_annual_calls']} ročních volání; skutečný replay znovu sestavil {data['replay']['cases']} variant po 8760 hodinách, což dokládá reprodukovatelnost a nenahrazuje nezávislé normové ověření.</li><li>Fyzická alternativa ISO13370 C.4 → F.2 byla výslovně zvolena pouze pro vymezený vytápěný suterén; zachovává součet H podlahy/stěn, měsíční toky a kapacity bez další paralelní zemní cesty.</li><li>Statické Rsi a původní fyzické odpory jsou oddělené od hodinového přestupu; původní výchozí větev zůstala zachovaná a nezávislá kontrola Uem dává stejné hodnoty.</li><li>Referenční minimum podlahy je zde neaktivní; případy s aktivním minimem tento report nepřijímá jako ověřenou hodinovou větev.</li><li>{esc(qa_text)}</li></ul>
<p>Aktuálně instalovaný plugin {esc(data['installed_plugin']['version'])} provedl skutečné čtení tohoto full004 přes stdio MCP: {data['installed_plugin']['tool_calls']} volání a katalog {data['installed_plugin']['catalogue_tools']} nástrojů, bez nového ročního výpočtu; nasazení zachovalo hashe všech {data['deployment']['original_projects_count']} původních projektů.</p>
<h2>Srovnání skutečných samostatných výstupů</h2><p>Stav přísné shody je <b>neuzavřený, popisný</b>: stejné zadání obálky a soustav ještě neprokazuje shodný vnitřní převod zeminy.</p>{''.join(tables)}
<p><small>Uem Energie je zveřejněno na dvě desetinná místa, DEK na šest; tištěná přesnost není normová tolerance. Energie provedla jednu referenční fyzickou simulaci, kterou zde zobrazujeme u obou účelů, a nejde o dvě nezávislé nativní zkoušky. Referenční NPE Energie po redukci je z OUT 7,163 MWh, tedy s přesností ±0,5 kWh; surový součet nosičů a právně snížená reference jsou rozdílné veličiny.</small></p>
<h2>Všech 8760 hodin, ne pouze roční součet</h2><div class='scroll'><table><thead><tr><th>Porovnání RE:BUILD − nativní výsledek</th><th>ΔQH [kWh]</th><th>Max |ΔP| [W]</th><th>RMS [W]</th></tr></thead><tbody>{''.join(delta_rows)}</tbody></table></div><p>Nové porovnání čte přímo hodinové archivy full004; <a href='summary.json'>JSON</a> zachovává i měsíční výsledky, rozdíly teplot a hashe originálů, nevyhlašuje shodu na základě podobné roční bilance.</p>
<h2>Co odhalil řízený test DEK</h2><p>V samostatné kopii 1008159 se změnilo pouze periodické kolísání zeminy ANO → NE; potřeba hodnocené budovy se změnila z {fmt(pair['actual_ON_QH_kwh'])} na {fmt(pair['actual_OFF_QH_kwh'])} kWh, tedy o {fmt(pair['actual_difference_kwh'])} kWh.</p><p>Obě referenční řady zůstaly ve všech uložených normalizovaných sloupcích přesně stejné; to dokládá samostatné zacházení s referenční větví, ale samo neurčuje konkrétní vzorec omezení ani jeho normovou přípustnost.</p>
<h2>Energie: odpory a hypotéza kapacity zeminy</h2><p>Čerstvý OUT uvádí Rv podlahy 1,79 m²K/W a stěn 0,76, v referenci 0,69; virtuální teploty jsou u hodnocené podlahy 5,8–12,9 °C a stěn 3,1–15,6 °C, v referenci 6,0–12,7 °C a 3,2–15,5 °C.</p><p>Dvě oddělená diagnostická roční volání s kapacitou 2 MJ/(m³·K) a nativně kvantovaným osvětlením dala {fmt(cv['actual']['prediction_QH_kwh'])} / {fmt(cv['reference']['prediction_QH_kwh'])} kWh; proti Energii stále zbývá {fmt(cv['actual']['prediction_minus_native_kwh'])} / {fmt(cv['reference']['prediction_minus_native_kwh'])} kWh, takže hypotéza uzavřela tištěná teplotní pásma, nikoli celý výpočet.</p><p>Observer, inverzní a proxy varianty zůstávají diagnostikou a nemění produkční vstupy ani normový výchozí postup.</p>
<p>Samostatné odstranění celého zemního tepelného mostu nereprodukovalo hodinové výstupy Energie a bylo odmítnuto jako úplné vysvětlení; všech šest předem vymezených dopředných hypotéz DEK také selhalo a shoda okamžité RC odezvy ani inverzní odhad neprokázaly shodu ročního přechodu stavů.</p>
<p><a href='vendor-support-case.zip'>Lokální balíček pro výrobce</a> obsahuje vlastní testovací PDF, opakovatelný výpočet, číselné řady a konkrétní otázky; nikam nebyl odeslán.</p>
<h2>Šest původních hodinových zkoušek</h2><p><a href='iso-six.json'>Předepsaný výpočet a vykázání šesti zkoušek</a> zůstaly zachované: {data['six_ISO']['independent_rows']:,} porovnaných hodin a {data['six_ISO']['indicative_printed_discrepancies']} rozdílů proti orientačním tištěným tabulkám; cíle ani jejich přesnost se neměnily a §7.2.4 nestanovuje číselnou toleranci pro jejich přijetí.</p><p>Tyto zkoušky mají všechny povrchy k venkovnímu prostředí, takže samy neověřují novou zemní alternativu.</p>
<h2>Co ještě vyžaduje uzavření</h2><ol>{issues}</ol><p>ENEX XSD a skutečný import zůstávají podle zadání odloženým integračním TODO; jeho odložení neblokuje vyhotovení nepodepsaného dokumentu a neznamená dokončenou validaci importu.</p>
<details><summary>Rozsah a zdrojové vazby</summary><p>Aktuální výstup má třídu {esc(data['document']['energy_class'])}; úplnost nepodepsaného dokumentu není tvrzením, že testovací novostavba splnila všechny energetické požadavky.</p><p>Tento report nevykonal žádný solver, vendor požadavek ani zásah do backendu; originální nativní výstupy a chráněné normy zůstaly mimo veřejnou složku.</p><p>Konfigurace <code>{esc(data['HTTP_E2E']['configuration_sha256'])}</code><br>PDF <code>{esc(data['document']['PDF']['sha256'])}</code></p><p><a href='sources.json'>Hashované zdroje reportu</a> · <a href='checks.json'>Jednotlivé kontroly</a> · <a href='replay-receipt.json'>Skutečný replay</a></p></details>
<small>Vygenerováno {esc(data['generated_at'])}; původní closure a parity reporty nebyly přepsány.</small></main></body></html>"""


def support_bundle(base: Path, full: Path, output: Path, data: dict) -> dict:
    """An allow-listed local synthetic support package; nothing is transmitted."""
    archives=list((full/"data/penb-assessments").glob("*/*/actual-zones.csv.gz"))
    if len(archives)!=1:
        raise ValueError("Expected one assessment archive for support package")
    archive=archives[0].parent
    files={"own/PENB-BGFINAL-TEST.pdf":full/"report.pdf", "own/replay.zip":full/"replay.zip",
           "inputs/configuration.json":full/"configuration.json", "source-manifest004.json":base/"source-manifest004.json"}
    for role,case in ROLE_CASES.items():
        files[f"inputs/{role}-physical-input.json.gz"]=archive/f"{case}-physical-input.json.gz"
        files[f"hourly/REBUILD-{role}.csv.gz"]=archive/f"{case}-zones.csv.gz"
        files[f"hourly/DEK1008156-{role}.csv"]=base/f"dek/run001/{role}-native-series.csv"
        files[f"hourly/DEK1008159-periodicOFF-{role}.csv"]=base/f"dek/run002-periodic-off/{role}-native-series.csv"
    for role in ("actual","reference"):
        files[f"hourly/Energie-H-{role}.csv"]=base/f"energie/comparison002/normalized/{role}.csv"
    questions=[
        "Jaké přesné Rc, Rv, rozdělení kapacit a měsíční virtuální teploty použije aktuální hodinová metoda pro tuto podlahu a zasypané stěny při zachování všech zveřejněných fyzických vstupů?",
        "Proč u DEK 1008156 → 1008159 změna periodického kolísání mění hodnocenou budovu, zatímco oba referenční hodinové exporty zůstávají beze změny?",
        "Jakým konkrétním normovým a hodinovým převodem se u referenční podlahy uplatňuje návrhové omezení související s teplotou 5 °C?",
        "Jakou objemovou kapacitu zeminy a časovou interpolaci používá Energie H, když 2 MJ/(m³·K) reprodukují tištěná teplotní pásma, ale ne zbývající hodinové potřeby?",
        "Jaké přesné konvence průtoku, hustoty vzduchu a pomocných příkonů vysvětlují uložené operandy při této společné geometrii a provozním kalendáři?",
    ]
    manifest={name:{"sha256":sha(path),"bytes":path.stat().st_size} for name,path in files.items()}
    readme="""LOKÁLNÍ SYNTETICKÝ SUPPORT CASE BGFINAL — NIC NEBYLO ODESLÁNO

Jeden plně vytápěný suterén 8×10×2,7 m, zapuštění 1,5 m, Af80 m², Aw54 m²,
P36 m, tloušťka obvodové stěny0,35 m, lambda1,5 W/(mK), deklarované Cv1,8 MJ/(m³K).
Autorované vstupy jsou hypotetické, nikoli dokumentace skutečného domu.
Žádné cílové spotřeby se nesmějí použít k úpravě vstupů.

REPRODUKCE RE:BUILD
1. Použít zdrojovou verzi odpovídající SHA256 v source-manifest004.json.
2. V kořeni stejné verze RE:BUILD spustit:
   .venv/bin/python scripts/replay_penb_assessment.py /absolutni/cesta/own/replay.zip
3. Před porovnáním zkontrolovat manifest členů replay; očekává se5variant×8760h.
4. Srovnávat hodinové hodnoty po stejných1..8760hodinách; nepřepisovat endpoint.

NATIVNÍ PŮVOD
DEK1008156 má periodické kolísáníANO, DEK1008159 jedinou změnuANO→NE.
EnergieH má jednu referenční fyzickou simulaci, nikoli dva nezávislé nativní testy.
NPE skutečné budovy, neredukovanou referenční bilanci a právně snížený ukazatel
je nutné porovnávat odděleně; přesnost tisku není normová tolerance.

BEZPEČNOST A ROZSAH
Balíček obsahuje jen autorované hypotetické vstupy, vlastníPDF/replay,
normalizované číselné řady a hashe zdrojů; neobsahuje licencovaná plná znění
norem, původní vendorPDF/XLSX/DKP, přihlašovacíURL, cookies ani UI účetní data.
Původní nativní výstupy zůstaly lokálně zachované pod svými hashi.
Výsledek není právně vydanýPENB a podpisK zůstává prázdný.

KONKRÉTNÍ OTÁZKY PRO VÝROBCE
"""+"\n".join(f"{i}. {q}" for i,q in enumerate(questions,1))+"\n"
    path=output/"vendor-support-case.zip"
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as bundle:
        for name,source in files.items():
            bundle.write(source,name)
        bundle.writestr("README.txt",readme)
        bundle.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
        bundle.writestr("comparison-values.json",json.dumps({"results":data["results"],"metric_semantics":data["metric_semantics"],
                           "strict_vendor_same_input_parity":"unresolved_descriptive","can_issue":False},ensure_ascii=False,indent=2)+"\n")
    with zipfile.ZipFile(path) as bundle:
        for name,info in manifest.items():
            if hashlib.sha256(bundle.read(name)).hexdigest()!=info["sha256"]:
                raise ValueError(f"Support archive member mismatch: {name}")
    return {"file":"vendor-support-case.zip","sha256":sha(path),"bytes":path.stat().st_size,
            "allowlisted_source_files":len(files),"all_member_hashes_checked":True,
            "sent_to_anyone":False,"protected_standards_or_vendor_originals_included":False,
            "questions":questions}


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base",type=Path,default=DEFAULT_BASE)
    parser.add_argument("--full-run",type=Path)
    parser.add_argument("--pdf-qa",type=Path,help="Current full004 visual receipt, which must bind the same PDF SHA256")
    parser.add_argument("--output",type=Path,default=DEFAULT_WEB)
    args=parser.parse_args()
    base=args.base.resolve();full=(args.full_run or base/"full004").resolve();output=args.output.resolve()
    evidence=Evidence();data=build(base,full,args.pdf_qa,evidence)
    output.mkdir(parents=True,exist_ok=True)
    data["generator_sha256"]=sha(Path(__file__))
    data["local_vendor_support_package"]=support_bundle(base,full,output,data)
    for target,source in {"PENB-BGFINAL-TEST.pdf":full/"report.pdf","replay.zip":full/"replay.zip",
                          "http-e2e.json":full/"completion.json","checks.json":full/"checks.json",
                          "replay-receipt.json":full/"replay.stdout.json",
                          "iso-six.json":ROOT/"artifacts/penb-closure-2026-10-26/iso940/closure-receipt.json"}.items():
        shutil.copyfile(source,output/target)
    if args.pdf_qa:
        shutil.copyfile(args.pdf_qa,output/"PDF-visual-QA.json")
    (output/"summary.json").write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    (output/"sources.json").write_text(json.dumps({"generator_sha256":data["generator_sha256"],"sources":list(evidence.files.values())},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (output/"index.html").write_text(render(data),encoding="utf-8")
    print(json.dumps({"report":str(output/"index.html"),"summary":str(output/"summary.json"),
                      "PDF_visual_QA":data["document"]["visual_QA"]["status"],
                      "checks":34,"can_generate_complete_unsigned_penb":True,
                      "strict_vendor_parity":"unresolved_descriptive","annual_calls":0,"vendor_requests":0},ensure_ascii=False))


if __name__=="__main__":
    main()
