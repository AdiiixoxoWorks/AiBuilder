"""Deterministic safety validator tests. No AI output may bypass these rules."""
from __future__ import annotations

from app.models import ActionProposal
from app.safety import validate_action

CAL = {"creative_search": 0.42, "creative_first_result": 0.2}


def proposal(**overrides) -> ActionProposal:
    base = {
        "action_id": "act_1",
        "action_type": "place_at_crosshair",
        "parameters": {"expected_slot": 1, "expected_item": "minecraft:stone_bricks"},
        "guided_aim": True,
        "target_hint": "foundation spot",
        "verification_required": True,
    }
    base.update(overrides)
    return ActionProposal(**base)


def test_guided_placement_requires_approval_and_attestation():
    res = validate_action(proposal(), "creative", verified_hotbar_slot=1, verified_hotbar_item="minecraft:stone_bricks")
    assert res.ok
    assert res.requires_approval is True
    assert res.approval_kind == "aim"
    assert res.attestation_required and "I aimed the crosshair at" in res.attestation_required


def test_unverified_hotbar_adds_attestation():
    res = validate_action(proposal(), "creative", verified_hotbar_slot=2, verified_hotbar_item="minecraft:dirt")
    assert res.ok
    assert res.requires_approval is True
    assert "hotbar" in res.attestation_required.lower()


def test_disallowed_action_type_rejected():
    res = validate_action(proposal(action_type="run_command", parameters={"command": "/fill"}), "creative")
    assert not res.ok
    assert any("not allowlisted" in e for e in res.errors)


def test_extra_parameters_rejected():
    res = validate_action(proposal(parameters={"expected_slot": 1, "command": "/setblock"}), "creative")
    assert not res.ok
    assert any("Unsupported parameters" in e for e in res.errors)


def test_mutating_action_must_require_verification():
    res = validate_action(proposal(verification_required=False), "creative")
    assert not res.ok
    assert any("must require verification" in e for e in res.errors)


def test_low_confidence_rejected():
    res = validate_action(proposal(confidence=0.2), "creative")
    assert not res.ok
    assert any("confidence" in e.lower() for e in res.errors)


def test_creative_select_requires_calibration():
    action = proposal(
        action_type="creative_select_block",
        parameters={"block": "minecraft:stone_bricks", "hotbar_slot": 1, "search_query": "stone bricks"},
        guided_aim=False,
    )
    missing = validate_action(action, "creative")
    assert not missing.ok
    assert any("calibration" in e.lower() for e in missing.errors)
    ok = validate_action(action, "creative", calibration=CAL)
    assert ok.ok


def test_creative_select_rejects_bad_search_text():
    action = proposal(
        action_type="creative_select_block",
        parameters={"block": "minecraft:stone_bricks", "hotbar_slot": 1, "search_query": "/give @p diamond"},
        guided_aim=False,
    )
    res = validate_action(action, "creative", calibration=CAL)
    assert not res.ok
    assert any("search_query" in e for e in res.errors)


def test_survival_blocks_flight_and_creative_inventory():
    fly = proposal(action_type="move", parameters={"direction": "ascend", "duration_ms": 200}, guided_aim=False)
    res = validate_action(fly, "survival")
    assert not res.ok
    assert any("Flight" in e for e in res.errors)

    inv = proposal(action_type="open_creative_inventory", parameters={}, guided_aim=False)
    res2 = validate_action(inv, "survival")
    assert not res2.ok
    assert any("Creative inventory" in e for e in res2.errors)

    select = proposal(
        action_type="creative_select_block",
        parameters={"block": "minecraft:stone_bricks", "hotbar_slot": 1, "search_query": "stone bricks"},
        guided_aim=False,
    )
    res3 = validate_action(select, "survival", calibration=CAL)
    assert not res3.ok


def test_removal_always_requires_approval_and_attestation():
    action = proposal(
        action_type="remove_at_crosshair",
        parameters={"expected_slot": 1, "hold_ms": 300, "removal_kind": "existing"},
        guided_aim=False,
    )
    res = validate_action(action, "creative")
    assert res.ok
    assert res.requires_approval is True
    assert res.risk_level == "high"
    assert res.attestation_required


def test_bounds_on_look_wait_and_move():
    assert not validate_action(proposal(action_type="look", parameters={"dx": 400, "dy": 0}, guided_aim=False), "creative").ok
    assert not validate_action(proposal(action_type="wait", parameters={"seconds": 5}, guided_aim=False), "creative").ok
    assert not validate_action(proposal(action_type="move", parameters={"direction": "forward", "duration_ms": 5000}, guided_aim=False), "creative").ok
    assert validate_action(proposal(action_type="move", parameters={"direction": "forward", "duration_ms": 250}, guided_aim=False), "creative").ok


def test_malformed_proposal_rejected():
    res = validate_action({"action_type": "place_at_crosshair"}, "creative")
    assert not res.ok
    assert any("Malformed" in e for e in res.errors)
