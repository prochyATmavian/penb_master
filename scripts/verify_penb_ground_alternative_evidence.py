#!/usr/bin/env python3
"""Bind preserved ISO7.2 procedure and additional tests; never run a solver.

This checks evidence continuity, not vendor parity or a fabricated ground
benchmark. The normative alternative permission and its disclosure are distinct
from additional engineering tests and still-specific source-property questions.
"""
from __future__ import annotations

import argparse
import ast
import copy
import gzip
import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ISO=ROOT/"artifacts/penb-closure-2026-10-26/iso940"
GROUND=ROOT/"artifacts/penb-ground-final-2026-10-26"


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def path_record(path):
    path=Path(path).resolve()
    return {"path":str(path.relative_to(ROOT)),"sha256":sha(path)}


def stripped_function(source, name, *, before_audit=False):
    """Fingerprint numerical statements without a docstring or trailing audit.

    For build(), the declared mathematical operands finish before assignment to
    `audit`; a source reviewer must still inspect the trailing metadata diff.
    Other functions are compared in full, including constants and conditionals.
    """
    tree=ast.parse(source)
    fn=next(n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name)
    body=fn.body[:]
    if body and isinstance(body[0],ast.Expr) and isinstance(body[0].value,ast.Constant) and isinstance(body[0].value.value,str):body.pop(0)
    if before_audit:
        index=next((i for i,n in enumerate(body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="audit" for t in n.targets)),None)
        if index is None:raise ValueError("Expected explicit trailing audit assignment in ground build")
        body=body[:index]
    return hashlib.sha256(ast.dump(ast.Module(body=body,type_ignores=[]),include_attributes=False).encode()).hexdigest()


def disclosure_numerical_diff(old: Path,new: Path) -> dict:
    a,b=old.read_text(),new.read_text()
    names=["node_parameters","_faces","_digest"]
    rows={name:{"old":stripped_function(a,name),"new":stripped_function(b,name)} for name in names}
    rows["build_numerical_prefix"]={"old":stripped_function(a,"build",before_audit=True),"new":stripped_function(b,"build",before_audit=True)}
    def without_disclosure(source):
        fn=copy.deepcopy(next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=="build"))
        if isinstance(fn.body[0],ast.Expr) and isinstance(fn.body[0].value,ast.Constant) and isinstance(fn.body[0].value.value,str):fn.body.pop(0)
        for node in fn.body:
            if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="audit" for t in node.targets):
                if not isinstance(node.value,ast.Call) or not isinstance(node.value.func,ast.Name) or node.value.func.id!="dict":
                    raise ValueError("Unsupported ground audit statement")
                kept=[]
                for kw in node.value.keywords:
                    if kw.arg=="modelling_alternative_disclosure":
                        if not isinstance(kw.value,ast.Call) or not isinstance(kw.value.func,ast.Name) or kw.value.func.id!="method_disclosure" or kw.value.args or kw.value.keywords:
                            raise ValueError("Disclosure audit field performs something other than its named pure metadata call")
                    else:kept.append(kw)
                node.value.keywords=kept
        return hashlib.sha256(ast.dump(fn,include_attributes=False).encode()).hexdigest()
    rows["entire_build_except_named_disclosure_keyword"]={"old":without_disclosure(a),"new":without_disclosure(b)}
    for row in rows.values():row["unchanged"]=row["old"]==row["new"]
    return {"old_source":path_record(old),"new_source":path_record(new),"functions":rows,
            "all_checked_numerical_AST_unchanged":all(v["unchanged"] for v in rows.values()),
            "trailing_disclosure_diff_still_requires_independent_source_review":True,
            "annual_calls":0}


def declared_disclosure(source: Path) -> dict:
    """Read only literal metadata from the audited helper; never eval source."""
    tree=ast.parse(source.read_text())
    method=next(n.value.value for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="METHOD" for t in n.targets) and isinstance(n.value,ast.Constant))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="method_disclosure")
    body=fn.body[1:] if isinstance(fn.body[0],ast.Expr) and isinstance(fn.body[0].value,ast.Constant) and isinstance(fn.body[0].value.value,str) else fn.body
    if len(body)!=1 or not isinstance(body[0],ast.Return):raise ValueError("Disclosure helper is not a single pure literal metadata return")
    def literal(node):
        if isinstance(node,ast.Constant):return node.value
        if isinstance(node,ast.Name) and node.id=="METHOD":return method
        if isinstance(node,ast.List):return [literal(n) for n in node.elts]
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=="dict" and not node.args and all(k.arg is not None for k in node.keywords):
            return {k.arg:literal(k.value) for k in node.keywords}
        raise ValueError("Nonliteral operation in source disclosure helper")
    data=literal(body[0].value)
    if (data.get("A10_ground_physical_to_nodal_choice")!="NO" or
            data.get("prescribed_ground_physical_to_nodal_mapping_selected") is not False or
            data.get("literal_whole_basement_Annex_F_allocation_claimed") is not False or
            data.get("declaration_is_not_an_approval_flag") is not True or
            data.get("national_default_or_global_acceptance_changed") is not False or
            data.get("validation_contract",{}).get("independent_standard_report_binding_required") is not True):
        raise ValueError("Required explicit-alternative disclosure is absent or overstated")
    return data


def preserved_iso_evidence() -> dict:
    receipt=read(ISO/"closure-receipt.json")
    run=ROOT/receipt["final_run"]["path"]
    if sha(run)!=receipt["final_run"]["sha256"]:raise ValueError("Archived six-case result hash mismatch")
    report=json.loads(gzip.decompress(run.read_bytes()))
    execution=read(run.parent/"execution-receipt.json")
    source_dir=ROOT/"validation/penb/iso52016-current-2026-10-26"
    source=read(source_dir/"source.json")
    if sha(source_dir/"published-targets.json")!=receipt["source_targets_sha256"]:raise ValueError("Original target set changed")
    prior=read(GROUND/"thermal/independent-implementation-review001.json")["preserved_7_2_link"]
    modules=[]
    for name,row in prior["unchanged_current_six_case_solver_and_verifier_sources"].items():
        current=sha(ROOT/name)
        modules.append({"path":name,"original_run_sha256":row["before_ground_sha256"],"current_sha256":current,
                        "unchanged":current==row["before_ground_sha256"]})
    if not all(x["unchanged"] for x in modules):raise ValueError("Shared six-case kernel changed; no reuse claim permitted")
    expected={"600","640","900","940","600FF","900FF"}
    if {r["id"] for r in report["cases"]}!=expected:raise ValueError("Six-case report set incomplete")
    inputs=[]
    for item in source["cases"]:
        path=source_dir/item["input_file"]
        if sha(path)!=item["input_sha256"]:raise ValueError("Six-case source input drift")
        raw=json.loads(gzip.decompress(path.read_bytes()))
        if raw.get("ground") or any(s.get("boundary")!="outdoors" for s in raw["surfaces"]):
            raise ValueError("Preserved outdoor test unexpectedly exercises changed ground code")
        case=next(c for c in report["cases"] if c["id"]==item["id"])
        if case["hours_calculated"]!=8760 or not case["procedural_reporting_verified"]:
            raise ValueError("Missing complete historical annual/procedural reporting")
        if len(case["monthly"])!=12 or not case["independent_equation_check"]["passed"]:
            raise ValueError("Historical monthly or independent equation checks incomplete")
        inputs.append({"id":item["id"],**path_record(path),"all_surfaces_outdoors":True,
                       "ground_alternative_exercised":False,"hours":8760,
                       "independent_equation_hours":case["independent_equation_check"]["hours_compared"]})
    if not execution["mandatory_test_procedure"]["complete"]:raise ValueError("ISO7.2 mandatory procedure incomplete")
    return {"schema":"preserved-six-ISO7.2-evidence-binding/v1","closure_receipt":path_record(ISO/"closure-receipt.json"),
            "source_input_transcription":path_record(source_dir/"source.json"),"published_targets":path_record(source_dir/"published-targets.json"),
            "original_execution_receipt":path_record(run.parent/"execution-receipt.json"),"original_result":path_record(run),
            "shared_modules":modules,"inputs":inputs,"mandatory_test_procedure_complete":True,
            "independent_equation_hours":sum(r["independent_equation_hours"] for r in inputs),
            "reported_printed_precision_discrepancies":receipt["indicative_reference_table_discrepancies"],
            "per_case_printed_comparison":receipt["bycase"],
            "new_annual_calls":0,"new_numeric_tolerance_added":False,"315_zero_is_not_an_acceptance_condition":True,
            "groundspecific_accuracy_proven_by_outdoor_six":False,
            "claim":"Unchanged reported procedure and shared kernel are reused; not an assertion that the six outdoor cases independently validate every ground alternative."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--prior-ground-source",type=Path)
    parser.add_argument("--current-ground-source",type=Path,default=ROOT/"backend/penb_ground_hourly.py")
    parser.add_argument("--oracle-tests",type=Path,default=ROOT/"artifacts/penb-ground-normative-closure-2026-10-26/acceptance/tests-final.xml")
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if (out/"acceptance-receipt.json").exists():raise ValueError("Do not overwrite an immutable independent receipt")
    iso=preserved_iso_evidence()
    xml=args.oracle_tests.resolve()
    suites=ET.parse(xml).getroot();cases=list(suites.iter("testcase"))
    if len(cases)!=21 or any(c.find("failure") is not None or c.find("error") is not None for c in cases):
        raise ValueError("Additional ground oracle test evidence is not21/21")
    primary=ROOT/"artifacts/penb-parity-2026-10-26/coordinator/dek-B0"
    sources=[primary/name for name in ("cas-7-3-primary.txt","cas-ground-alternative-primary.txt","cas-A10-primary.txt","cas-B10-primary.txt")]
    disclosure=disclosure_numerical_diff(args.prior_ground_source,args.current_ground_source) if args.prior_ground_source else None
    if disclosure and not disclosure["all_checked_numerical_AST_unchanged"]:raise ValueError("Disclosure update changed numerical AST")
    metadata=declared_disclosure(args.current_ground_source)
    receipt={"schema":"explicit-ground-alternative-independent-acceptance/v1","observed_at":datetime.now(timezone.utc).isoformat(),
      "six_ISO":iso,"additional_tests":{"count":21,"passed":21,"source":path_record(ROOT/"tests/test_penb_ground_normative_oracle.py"),"result":path_record(xml),"is_original_six_case_procedure":False,"is_mandatory_new_ground_normative_etalon":False},
      "primary_selected_clause_sources":[path_record(p) for p in sources],
      "normative_permission_readback":{"ISO52016_6_5_7_3":"Alternative hourly heat transfer for ground-connected elements can be selected throughA.10.",
        "A10_B10":"Describe the selected alternative; informative prescribed defaults do not themselves prohibit the alternative choice.",
        "7_3":"Use7.2 cases and report deviations; no additional groundvendor match or numerical zero-discrepancy criterion was found."},
      "disclosure_only_numerical_source_comparison":disclosure,
      "current_explicit_method_disclosure":metadata,
      "scope_recommendation":"Accept the explicitly documented bounded alternative via its permitted-method route, unchanged7.2 reporting and disclosed independent engineering checks; do not impose literalwholeF2 or vendoragreement as an additional mandatory criterion.",
      "remaining_specifically_applicable_source_check":"ISO52016§6.5.8.2 ground input-property definitions transferred viaISO13789 must be recorded under the current primary source; this is not a demand for an extra unprovided universal norm set.",
      "literal_prescribed_whole_F2_compliance_claimed":False,"mandatory_new_ground_oracle_gate":False,
      "vendor_agreement_required":False,"normative_numeric_tolerance_fabricated":False,
      "new_annual_calls":0,"new_native_calls":0,"backend_modified_by_reviewer":False,"can_issue":False}
    for name,value in (("six7.2-preserved-binding.json",iso),("315-disclosure.json",{"total":315,"source":iso["closure_receipt"],"by_case":iso["per_case_printed_comparison"],"numeric_normative_zero_condition":False}),("acceptance-receipt.json",receipt)):
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"receipt":str(out/"acceptance-receipt.json"),"ISO_rows":iso["independent_equation_hours"],"additional_tests":21,"annual_calls":0,"ground_source_AST_checked":disclosure is not None}))


if __name__=="__main__":main()
