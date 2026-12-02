#!/usr/bin/env python3
"""Independent, source-pending basement discriminators; no annual solver imports.

This does not declare any of the competing F.2 area interpretations normative.
It keeps the historical full004 evidence immutable and makes the unresolved
whole-basement-to-physical-faces decision explicit before a new implementation.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "artifacts/penb-ground-final-2026-10-26"
OUTPUT = ROOT / "artifacts/penb-ground-normative-closure-2026-10-26/acceptance"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def closed_basement(raw: dict) -> dict:
    """Explicit Eq15/16/17 + H.7/C.4 algebra, conditional on primary re-read.

    Neither this function nor its helpers call a production ground calculator;
    all operands are the archived physical inputs, never vendor heat outputs.
    """
    keys = ("area_m2", "exposed_perimeter_m", "basement_depth_m", "wall_thickness_m",
            "ground_conductivity_w_mk", "ground_volumetric_capacity_j_m3k",
            "floor_resistance_m2k_w", "wall_resistance_m2k_w")
    if any(not math.isfinite(raw[k]) or raw[k] <= 0 for k in keys):
        raise ValueError("Positive finite one-heated-basement inputs are required")
    if raw.get("operation") != "heated" or raw.get("perimeter_bridge_w_mk", 0) != 0:
        raise ValueError("This independent discriminator is heated, homogeneous, psi=0 only")
    ti, te = raw["monthly_internal_temperatures_c"], raw["monthly_external_temperatures_c"]
    if len(ti) != 12 or len(te) != 12 or not all(math.isfinite(x) for x in [*ti, *te]):
        raise ValueError("Two explicit finite twelve-month input calendars are required")
    area, p, z, w, conductivity, cv, rf, rw = [raw[k] for k in keys]
    rsif, rsef = raw["interior_surface_resistance_m2k_w"], raw["exterior_surface_resistance_m2k_w"]
    rsiw, rsew = raw["wall_interior_surface_resistance_m2k_w"], raw["wall_exterior_surface_resistance_m2k_w"]
    b = 2*area/p
    df = w + conductivity*(rsif+rf+rsef)
    dw = conductivity*(rsiw+rw+rsew)
    d = df+z/2
    uf = (2*conductivity/(math.pi*b+d)*math.log1p(math.pi*b/d)
          if d < b else conductivity/(.457*b+d))
    coupled_d = min(df, dw)
    uw = 2*conductivity/(math.pi*z)*(1+.5*coupled_d/(coupled_d+z))*math.log1p(z/dw)
    aw = p*z
    hf, hw = area*uf, aw*uw
    h = hf+hw
    delta = math.sqrt(3.15e7*conductivity/(math.pi*cv))
    roles = {}
    for role, a, u, thickness, rsi, r in (("floor",area,uf,df,rsif,rf),("wall",aw,uw,dw,rsiw,rw)):
        hpi = a*conductivity/thickness*math.sqrt(2/((1+delta/thickness)**2+1))
        hpe = (.37*p*conductivity*math.exp(-z/delta)*math.log1p(delta/df) if role=="floor" else
               .74*p*conductivity*(1-math.exp(-z/delta))*math.log1p(delta/dw))
        q = [a*u*(raw["internal_mean_c"]-raw["external_mean_c"])
             -hpi*(raw["internal_mean_c"]-inside)
             +hpe*(raw["external_mean_c"]-outside) for inside,outside in zip(ti,te)]
        roles[role] = {"area_m2":a,"U_w_m2k":u,"H_w_k":a*u,"Hpi_w_k":hpi,"Hpe_w_k":hpe,
                       "monthly_C4_W":q,"per_face_F2_temperature_c":[inside-flow/(a*u) for inside,flow in zip(ti,q)],
                       "conditional_per_face_F1_Rv_m2k_w":1/u-rsi-r-.5/conductivity}
    whole_q = [roles["floor"]["monthly_C4_W"][i]+roles["wall"]["monthly_C4_W"][i] for i in range(12)]
    ueff = h/(area+aw)
    whole_h_boundary = [inside-flow/h for inside,flow in zip(ti,whole_q)]
    literal_floor_area_boundary = [inside-flow/(area*ueff) for inside,flow in zip(ti,whole_q)]
    return {"Af_m2":area,"Aw_m2":aw,"Acombined_m2":area+aw,"B_m":b,"df_m":df,"dw_m":dw,
            "penetration_m":delta,"whole_H_w_k":h,"whole_Ueff_w_m2k":ueff,"roles":roles,
            "whole_monthly_C4_W":whole_q,"whole_F2_if_A_is_Af_c":literal_floor_area_boundary,
            "common_boundary_if_denominator_is_whole_H_c":whole_h_boundary,
            "normalization_ratio_Acombined_over_Af":(area+aw)/area,
            "F2_mapping_normatively_selected":None}


def allocation_ambiguity(oracle: dict, perturbation_w=10.) -> dict:
    """A zero-sum witness proves why aggregate checks cannot approve a split."""
    floor, wall = oracle["roles"]["floor"], oracle["roles"]["wall"]
    return {"perturbation_W":{"floor":perturbation_w,"wall":-perturbation_w},
            "whole_C4_change_W":0.,"whole_H_change_W_K":0.,"capacity_change_J_K":0.,
            "floor_F2_temperature_change_K":-perturbation_w/floor["H_w_k"],
            "wall_F2_temperature_change_K":perturbation_w/wall["H_w_k"],
            "interpretation":"The same whole-H/monthly-sum/capacity invariants permit different physical-face boundary temperatures; normative allocation needs separate source evidence.",
            "perturbation_is_proposed_production_input":False}


def floor_minimum(area, ground_u, reference_construction_u, inside, outside) -> dict:
    vals=[area,ground_u,reference_construction_u,inside,outside]
    if not all(math.isfinite(v) for v in vals) or min(vals[:3])<=0 or inside<=outside:
        raise ValueError("Invalid explicit scalar design context")
    raw=area*ground_u
    lower=area*reference_construction_u*(inside-5)/(inside-outside)
    return {"raw_floor_H_W_K":raw,"minimum_floor_H_W_K":lower,"selected_scalar_H_W_K":max(raw,lower),
            "active":lower>raw,"margin_W_K":raw-lower,"buried_wall_minimum_W_K":0.,
            "hourly_transformation_proven_by_scalar":False}


def write(path, value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--historical-full",type=Path,default=BASE/"full004")
    parser.add_argument("--output",type=Path,default=OUTPUT)
    args=parser.parse_args();full=args.historical_full.resolve();out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=True)
    if (out/"before-inspection-contract.json").exists():
        raise ValueError("Use a new output directory; the predeclared contract is immutable")
    physical=list((full/"data/penb-assessments").glob("*/*/actual-physical-input.json.gz"))
    if len(physical)!=1:raise ValueError("Exactly one historical full004 archive required")
    archive=physical[0].parent
    paths=[full/n for n in ("result.json","configuration.json","completion.json","checks.json","report.pdf","replay.zip")]
    paths += [BASE/"source-manifest004.json",BASE/"fixture002/fixture-manifest.json",
              ROOT/"artifacts/penb-closure-2026-10-26/iso940/closure-receipt.json"]
    paths += [archive/f"{role}-{suffix}" for role in ("actual","reference","reference_requirement")
              for suffix in ("physical-input.json.gz","zones.csv.gz","systems.csv.gz")]
    frozen={str(p.relative_to(ROOT)):digest(p) for p in paths}
    contract={"schema":"independent-ground-oracle-predeclared-contract/v1",
              "created_at":datetime.now(timezone.utc).isoformat(),"hypothesis":"Per-face F.2 is not established merely by H, monthly-C.4 and capacity additivity; whole-U/area normalization must be read from primary source first.",
              "annual_budget":0,"native_budget":0,"backend_edits_allowed":False,
              "normative_mapping_selected":None,"source_interpretation_status":"awaiting_fresh_primary_notes",
              "arithmetic_error_criterion":"512*binary64 epsilon*max(1,operand scale), solely for algebraic identity; never a normative whole-PENB tolerance.",
              "frozen_historical_evidence":frozen,
              "full004_is_historical_software_case_receipt_not_new_normative_acceptance":True}
    write(out/"before-inspection-contract.json",contract)
    result=json.loads((full/"result.json").read_text())
    cases={}
    for purpose,role in (("actual","actual"),("classification","reference"),("requirement","reference_requirement")):
        raw=json.loads(gzip.decompress((archive/f"{role}-physical-input.json.gz").read_bytes()))
        if len(raw["zones"])!=1:raise ValueError("Single-zone oracle scope only")
        oracle=closed_basement(raw["zones"][0]["ground"])
        cases[purpose]={"oracle":oracle,"aggregate_false_pass_witness":allocation_ambiguity(oracle)}
        if purpose!="actual":
            cases[purpose]["reference_floor_minimum"]=floor_minimum(oracle["Af_m2"],oracle["roles"]["floor"]["U_w_m2k"],.315,20.,-15.)
    report={"schema":"independent-ground-oracle-inspection/v1","predeclared_sha256":digest(out/"before-inspection-contract.json"),
            "cases":cases,"current_gate_observation":{"historical_case_ready":result["case_readiness"]["can_generate_complete_unsigned_penb"],
               "historical_ground_component":next(v for v in result["verification_scope"]["components"] if v["id"]=="ground"),
               "false_pass_risk":"Source/model hashes and aggregate algebra verify the selected implementation, not that the per-face F.2 interpretation follows the whole-basement normative area definition.",
               "active_floor_minimum":"Current gate correctly blocks active unsupported hourly-minimum cases while allowing scalar checks; no current false-positive found in that separation."},
            "new_normative_acceptance":False,"new_annual_calls":0,"new_native_calls":0,"fitting":False,
            "six_ISO_reexecuted":False,"saved_historical_files_unchanged":all(digest(ROOT/p)==h for p,h in frozen.items())}
    write(out/"oracle-inspection.json",report)
    write(out/"source-to-PENB-acceptance-plan.json",{
       "schema":"norm-first-ground-source-to-PENB-acceptance/v1","annual_budget_this_phase":0,
       "primary_source_decisions_pending":["ISO13370 F.1 whole Ueff and F.2 A denominator for heated basement", "ISO52016 §6.5.7.3, §6.5.6.3.1/7.3 explicit alternative and capacity/soil context", "Current Czech reference-floor minimum: scalar rule versus actual hourly mapping"],
       "steps":[
        {"id":"source","verify":"Bind exact current edition/corrigenda, article/page and authored primary readback; access or purchase alone must not imply national-choice/method acceptance."},
        {"id":"static","verify":"Compare independently derived AfUf+AwUw and Ueff=H/(Af+Aw) from physical source inputs; retain Eq16 coupling and declared static films; criterion is forward-error arithmetic only."},
        {"id":"C4_F2","verify":"Before selecting a route, discriminate the whole-U/Af denominator, common Phi/H boundary and present separate-face construction on all12 explicit months; source interpretation, not vendor Q, selects one route."},
        {"id":"storage","verify":"For the source-selected network verify exact resistor inventory, one physical capacity per face, soil volume/capacity definition and no added aggregate path; test static limit and a short imposed step without annual calibration."},
        {"id":"reference","verify":"Rebuild actual/classification/requirement from their own source R/UN/area/capacity; exercise inactive/at-threshold/active floor-only minimum, and reject a scalar-only claim as evidence of an hourly transformation."},
        {"id":"readiness","verify":"Attempt completion with stale/changed method or missing source choice and ensure A–J/PDF/cache flags cannot conceal it; ENEX deferred and K blank do not block the supported unsigned case."},
        {"id":"fresh_E2E_after_primary_resolution","verify":"Only after the previous gates: freeze sources and inputs before one new full run, check12months/8760hours per purpose, source→worker→systems→NPE/classes→A–J/PDF→replay; vendor comparison remains descriptive if operators conflict."}],
       "preserved_evidence":{"historical_full004":frozen,"six_ISO_reports":"Already completed mandatory7.2 reporting, unchanged; no new pass tolerance or new run proposed.","new_additional_tests":"Source-derived static/allocation/storage/reference guards are independent additions and never relabelled as the original six ISO cases."},
       "normative_acceptance":"pending_primary_mapping_decision","no_universal_3kWh_tolerance":True})
    print(json.dumps({"report":str(out/"oracle-inspection.json"),"cases":list(cases),"historical_files_unchanged":report["saved_historical_files_unchanged"],"annual_calls":0,"normative_acceptance":False}))


if __name__=="__main__":main()
