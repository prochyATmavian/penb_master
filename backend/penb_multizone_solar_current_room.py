"""Current shared source admission for the preserved C5 result equations."""
import ast
import hashlib
from pathlib import Path

from . import penb_multizone_solar_acceptance as solar
from . import penb_shared_floor_store as shared

REVIEWED_SOLAR_SHA256 = "9737a513f86ff18dc9cfcf99eba14a7ebefdb39dbf5fcd3b5a20409a7ecb1d0c"


def _check_shared_source(context, role, row):
    cfg = context.configuration
    thermal, services, systems = row["thermal"], context.compiled["services"], row["systems"]
    proof = shared.upstream_source_review(cfg, thermal, services, systems)
    solar.need(type(proof) is dict and proof.get("verified") is True,
               "unreviewed_shared_room_source", str(proof.get("reasons") if isinstance(proof, dict) else proof),
               method=True)

    supply = cfg.shared_heating_dhw_supply
    expected = dict(configuration_sha256=solar.digest(cfg.model_dump(mode="json")),
                    thermal_sha256=solar.digest(thermal), services_sha256=solar.digest(services),
                    current_systems_sha256=solar.digest(systems),
                    physical_source_sha256=solar.digest(supply.model_dump(mode="json")))
    solar.need(all(proof.get(key) == value for key, value in expected.items())
               and len(supply.sources) == 1 and proof.get("physical_source_id") == supply.sources[0].id,
               "shared_room_source_operand_binding", role)
    zero_flags = ("fresh_source_recalculated", "source_H_TV_book_verified",
                  "other_recoverable_room_ports_verified_zero", "per_source_recoverable_channels_absent",
                  "independent_store_signed_room_proof_still_required")
    causes = proof.get("structural_zero_other_return_causes")
    checked = proof.get("other_return_zone_hours_checked")
    solar.need(all(proof.get(flag) is True for flag in zero_flags)
               and type(checked) is int and checked == solar.YEAR * len(context.zone_ids)
               and proof.get("zone_ids") == sorted(context.zone_ids)
               and type(causes) is dict and set(causes) == {"heating_distribution_fraction", "central_DHW_fraction"}
               and all(solar.real(value) and value == 0 for value in causes.values()),
               "shared_room_source_zero_return_binding", role)


def check_result(context, role, row, ledgers):
    """Use the preserved result checker with only the shared admission replaced."""
    source = Path(solar.__file__).read_bytes()
    solar.need(hashlib.sha256(source).hexdigest() == REVIEWED_SOLAR_SHA256,
               "current_room_source_projection_changed", "C5 result operator needs review.", method=True)
    tree = ast.parse(source)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    observer = functions["observe_B7_room_sources"]
    observer.body[-2].body = ast.parse("_check_shared_source(context, role, row)").body
    projection = ast.fix_missing_locations(ast.Module(
        body=[observer, functions["check_result"]], type_ignores=[]))
    namespace = dict(vars(solar), _check_shared_source=_check_shared_source)
    exec(compile(projection, solar.__file__, "exec", dont_inherit=True), namespace)
    return namespace["check_result"](context, role, row, ledgers)
