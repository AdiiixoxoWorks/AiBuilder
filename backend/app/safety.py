"""Deterministic action validator. No AI output reaches the GUI controller without passing here."""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from .models import ActionProposal, Mode

ALLOWED_ACTION_TYPES = {
    "observe",
    "wait",
    "select_hotbar_slot",
    "stop_movement",
    "open_creative_inventory",
    "close_screen",
    "look",
    "move",
    "jump",
    "creative_select_block",
    "place_at_crosshair",
    "remove_at_crosshair",
    "mine_at_crosshair",
}

MOVEMENT_KEYS = {
    "forward": "w",
    "back": "s",
    "left": "a",
    "right": "d",
    "ascend": "space",
    "descend": "shift",
}

# Only game-control keys can ever be pressed. Chat, commands, function keys and
# arbitrary typing are not exposed as actions.
ALLOWED_GAME_KEYS = {"w", "a", "s", "d", "space", "shift", "e", "esc", "1", "2", "3", "4", "5", "6", "7", "8", "9"}

ID_PATTERN = re.compile(r"^[a-z0-9_]+(?::[a-z0-9_]+)?$")
SEARCH_PATTERN = re.compile(r"^[a-z0-9 _\-]{1,40}$")

MUTATING_TYPES = {"place_at_crosshair", "remove_at_crosshair", "mine_at_crosshair", "creative_select_block"}


@dataclass
class ValidationResult:
    ok: bool
    action: ActionProposal | None = None
    errors: list[str] = field(default_factory=list)
    requires_approval: bool = False
    approval_kind: str = "action"
    approval_reason: str = ""
    attestation_required: str | None = None
    risk_level: str = "low"
    notes: list[str] = field(default_factory=list)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_params(action_type: str, params: dict[str, Any], mode: Mode) -> tuple[list[str], list[str]]:
    """Return (errors, notes) for the parameter allowlist of one action type."""
    errors: list[str] = []
    notes: list[str] = []
    keys = set(params.keys())

    def exact(allowed: set[str]) -> bool:
        extra = keys - allowed
        if extra:
            errors.append(f"Unsupported parameters for {action_type}: {', '.join(sorted(extra))}")
            return False
        return True

    if action_type == "observe":
        exact(set())
    elif action_type == "wait":
        if exact({"seconds"}):
            sec = params.get("seconds", 0.25)
            if not _is_number(sec) or not (0.05 <= float(sec) <= 2.0):
                errors.append("wait.seconds must be between 0.05 and 2.0")
    elif action_type == "select_hotbar_slot":
        if exact({"slot"}):
            slot = params.get("slot")
            if not _is_int(slot) or not 1 <= slot <= 9:
                errors.append("select_hotbar_slot.slot must be an integer from 1 to 9")
    elif action_type in ("stop_movement", "open_creative_inventory", "close_screen", "jump"):
        exact(set())
        if action_type == "open_creative_inventory" and mode != "creative":
            errors.append("Creative inventory is not available in Survival mode")
    elif action_type == "look":
        if exact({"dx", "dy"}):
            dx, dy = params.get("dx", 0), params.get("dy", 0)
            if not _is_int(dx) or not _is_int(dy):
                errors.append("look.dx and look.dy must be integers")
            elif not (-300 <= dx <= 300 and -220 <= dy <= 220):
                errors.append("look movement is bounded to |dx| <= 300 and |dy| <= 220")
            elif dx == 0 and dy == 0:
                errors.append("look must change x or y")
    elif action_type == "move":
        if exact({"direction", "duration_ms"}):
            direction = params.get("direction")
            duration = params.get("duration_ms")
            if direction not in MOVEMENT_KEYS:
                errors.append("move.direction is not in the allowlist")
            elif mode == "survival" and direction in ("ascend", "descend"):
                errors.append("Flight movement is not available in Survival mode")
            if not _is_int(duration) or not (50 <= duration <= 1000):
                errors.append("move.duration_ms must be an integer from 50 to 1000 (bounded hold)")
    elif action_type == "creative_select_block":
        if mode != "creative":
            errors.append("creative_select_block is only available in Creative mode")
        if exact({"block", "hotbar_slot", "search_query"}):
            block = params.get("block", "")
            query = params.get("search_query", "")
            slot = params.get("hotbar_slot")
            if not isinstance(block, str) or not ID_PATTERN.match(block) or len(block) > 48:
                errors.append("creative_select_block.block must be a lowercase Minecraft ID")
            if not isinstance(query, str) or not SEARCH_PATTERN.match(query):
                errors.append("search_query contains unsupported characters")
            if not _is_int(slot) or not 1 <= slot <= 9:
                errors.append("creative_select_block.hotbar_slot must be 1 to 9")
    elif action_type in ("place_at_crosshair", "remove_at_crosshair"):
        allowed = {"expected_slot", "expected_item"}
        if action_type == "remove_at_crosshair":
            allowed |= {"hold_ms", "removal_kind"}
        if exact(allowed):
            if "expected_slot" in params:
                slot = params["expected_slot"]
                if not _is_int(slot) or not 1 <= slot <= 9:
                    errors.append("expected_slot must be 1 to 9")
            if "expected_item" in params:
                item = params["expected_item"]
                if not isinstance(item, str) or not ID_PATTERN.match(item):
                    errors.append("expected_item must be a lowercase Minecraft ID")
            if action_type == "remove_at_crosshair":
                hold = params.get("hold_ms", 900)
                if not _is_int(hold) or not (250 <= hold <= 1500):
                    errors.append("remove_at_crosshair.hold_ms must be 250 to 1500")
                kind = params.get("removal_kind", "existing")
                if kind not in ("existing", "own_misplaced"):
                    errors.append("remove_at_crosshair.removal_kind must be existing or own_misplaced")
                if kind == "own_misplaced" and mode != "creative":
                    errors.append("Only Creative mode may mark a removal as its own misplaced block")
    elif action_type == "mine_at_crosshair":
        if mode != "survival":
            errors.append("mine_at_crosshair is only for Survival gathering; use remove_at_crosshair in Creative")
        if exact({"hold_ms"}):
            hold = params.get("hold_ms", 900)
            if not _is_int(hold) or not (250 <= hold <= 1500):
                errors.append("mine_at_crosshair.hold_ms must be 250 to 1500")
    else:
        errors.append(f"Action type '{action_type}' is not allowlisted")
    return errors, notes


def _attestation_for(action: ActionProposal, mode: Mode) -> str:
    p = action.parameters
    if action.action_type == "remove_at_crosshair":
        return (
            "I confirm the aimed block is safe to remove, was placed by this job or is approved for removal, "
            "and is not a protected structure, chest, farm, or another player's property."
        )
    if action.action_type == "mine_at_crosshair":
        return (
            "I confirm this block is a safe, approved gathering source. It is not part of a building, chest, farm, "
            "path, or another player's property, and the player is not in danger."
        )
    if action.action_type == "place_at_crosshair":
        slot = p.get("expected_slot", 1)
        item = p.get("expected_item", "the planned block")
        return f"I can see hotbar slot {slot} contains {item}, the aim point is an empty approved spot, and placing it will not damage existing structures."
    return "I confirm this action is safe and within the approved plan."


def validate_action(
    action: ActionProposal | dict[str, Any],
    mode: Mode,
    *,
    calibration: dict[str, float] | None = None,
    verified_hotbar_slot: int | None = None,
    verified_hotbar_item: str | None = None,
    own_corrections_allowed: bool = False,
) -> ValidationResult:
    """Validate and normalize an action proposal against deterministic rules."""
    if isinstance(action, dict):
        try:
            action = ActionProposal.model_validate(action)
        except Exception as exc:  # pydantic ValidationError and similar
            return ValidationResult(ok=False, errors=[f"Malformed action proposal: {str(exc)[:300]}"])
    action = action.model_copy(deep=True)

    errors: list[str] = []
    if action.action_type not in ALLOWED_ACTION_TYPES:
        errors.append(f"Action type '{action.action_type}' is not allowlisted")
    param_errors, notes = _check_params(action.action_type, action.parameters, mode)
    errors.extend(param_errors)

    if action.confidence < 0.3:
        errors.append("Proposal confidence is below 0.30; the action cannot be executed")
    if action.action_type in MUTATING_TYPES and not action.verification_required:
        errors.append(f"{action.action_type} must require verification")

    if action.risk_level in ("high", "critical") and not action.verification_required:
        errors.append("High-risk actions must require verification")

    if errors:
        return ValidationResult(ok=False, errors=errors, notes=notes)

    calibration = calibration or {}
    if action.action_type == "creative_select_block":
        missing = [k for k in ("creative_search", "creative_first_result") if k not in calibration]
        if missing:
            errors.append(
                "Creative inventory calibration is required before selecting blocks "
                "(missing: " + ", ".join(missing) + ")"
            )
            return ValidationResult(ok=False, errors=errors, notes=notes)

    requires_approval = bool(action.requires_approval or action.guided_aim)
    approval_kind = "action"
    approval_reason = action.reason or ""
    risk = action.risk_level
    attestation: str | None = None

    t = action.action_type
    if t in ("remove_at_crosshair", "mine_at_crosshair"):
        requires_approval = True
        risk = "high"
        approval_reason = action.reason or (
            "Removing or mining a block can damage structures or property. Each removal needs explicit approval."
        )
        attestation = _attestation_for(action, mode)
        if (
            t == "remove_at_crosshair"
            and mode == "creative"
            and own_corrections_allowed
            and action.parameters.get("removal_kind") == "own_misplaced"
            and not action.guided_aim
        ):
            # Only an explicit own-correction step, without guided aiming, may auto-run.
            requires_approval = False
            risk = "medium"
            attestation = None
    elif t == "place_at_crosshair":
        expected_slot = action.parameters.get("expected_slot", 1)
        expected_item = action.parameters.get("expected_item")
        slot_unverified = verified_hotbar_slot != expected_slot or (
            expected_item is not None and verified_hotbar_item is not None and verified_hotbar_item != expected_item
        )
        if mode == "survival":
            risk = "medium"
            if slot_unverified:
                requires_approval = True
                approval_kind = "action"
                approval_reason = "The selected hotbar item is not visually verified for this placement."
                attestation = _attestation_for(action, mode)
        elif slot_unverified:
            requires_approval = True
            approval_reason = (
                "The job has not verified that the selected hotbar slot contains the planned block."
            )
            attestation = _attestation_for(action, mode)
        if action.guided_aim:
            approval_kind = "aim"
            requires_approval = True
            reason = f"Guided placement: aim the crosshair at {action.target_hint or action.description or 'the planned target'}."
            approval_reason = (approval_reason + " " if approval_reason else "") + reason
            attestation = (
                (attestation + " ") if attestation else ""
            ) + f"I aimed the crosshair at: {action.target_hint or action.description or 'the planned target'}."
    elif t in ("move", "jump"):
        risk = "medium" if t == "move" else "low"
        if action.requires_approval:
            approval_reason = action.reason or "Movement outside the approved plan needs approval."
            attestation = _attestation_for(action, mode)

    if t in ("observe", "wait", "select_hotbar_slot", "look", "stop_movement", "open_creative_inventory", "close_screen", "jump"):
        # Non-destructive control inputs can skip approval, but an explicit request is respected.
        if action.requires_approval:
            requires_approval = True
            approval_reason = action.reason or "The step requests approval before this action."
            attestation = attestation or _attestation_for(action, mode)

    if requires_approval and not approval_reason:
        approval_reason = "This action needs explicit approval."
    if requires_approval and attestation is None:
        attestation = _attestation_for(action, mode)

    action.risk_level = risk  # type: ignore[assignment]
    return ValidationResult(
        ok=True,
        action=action,
        requires_approval=requires_approval,
        approval_kind=approval_kind,  # type: ignore[arg-type]
        approval_reason=approval_reason,
        attestation_required=attestation if requires_approval else None,
        risk_level=risk,
        notes=notes,
    )


def action_to_primitives(action: ActionProposal, game_key_map: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Translate a validated action into low-level engine primitives.

    This function never executes input. Durations stay bounded.
    """
    key_map = game_key_map or {
        "forward": "w",
        "back": "s",
        "left": "a",
        "right": "d",
        "ascend": "space",
        "descend": "shift",
    }
    t = action.action_type
    p = action.parameters
    if t == "observe":
        return [{"op": "observe"}]
    if t == "wait":
        return [{"op": "wait", "seconds": float(p.get("seconds", 0.25))}]
    if t == "select_hotbar_slot":
        return [{"op": "tap", "key": str(int(p["slot"]))}]
    if t == "stop_movement":
        return [{"op": "release_all"}]
    if t == "open_creative_inventory":
        return [{"op": "tap", "key": "e"}]
    if t == "close_screen":
        return [{"op": "tap", "key": "esc"}]
    if t == "look":
        return [{"op": "look", "dx": int(p.get("dx", 0)), "dy": int(p.get("dy", 0))}]
    if t == "move":
        return [{"op": "hold", "key": key_map[p["direction"]], "ms": int(p["duration_ms"])}]
    if t == "jump":
        return [{"op": "tap", "key": "space"}]
    if t == "place_at_crosshair":
        return [{"op": "click", "button": "right"}]
    if t in ("remove_at_crosshair", "mine_at_crosshair"):
        return [{"op": "mouse_hold", "button": "left", "ms": int(p.get("hold_ms", 900))}]
    if t == "creative_select_block":
        slot = str(int(p["hotbar_slot"]))
        # Calibration coordinates are added by the controller at execution time.
        return [
            {"op": "tap", "key": "e"},
            {"op": "wait", "seconds": 0.5},
            {"op": "calibrated_click", "point": "creative_search"},
            {"op": "wait", "seconds": 0.15},
            {"op": "tap_many", "key": "backspace", "count": 28, "interval": 0.008},
            {"op": "wait", "seconds": 0.1},
            {"op": "write_search", "text": p["search_query"]},
            {"op": "wait", "seconds": 0.8},
            {"op": "calibrated_move", "point": "creative_first_result"},
            # Bedrock puts the hovered item into the hotbar only after the slot key.
            # Give the result list and hover time to settle first.
            {"op": "wait", "seconds": 0.45},
            {"op": "tap", "key": slot},
            {"op": "wait", "seconds": 0.35},
            {"op": "tap", "key": "esc"},
            {"op": "wait", "seconds": 0.35},
            # Select the same hotbar slot again after the inventory fully closes.
            {"op": "tap", "key": slot},
            {"op": "wait", "seconds": 0.15},
        ]
    raise ValueError(f"Unsupported action type: {t}")


def assert_no_arbitrary_execution(payload: dict[str, Any]) -> None:
    """Guard used by tests and API helpers: reject shell/code-like keys anywhere."""
    forbidden = {"command", "cmd", "shell", "script", "code", "exec", "eval", "run", "python", "javascript", "keys", "text"}
    # Only explicitly typed endpoints accept fields such as text; callers opt out by not using this helper.
    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                if str(k).lower() in forbidden:
                    raise ValueError(f"Forbidden field '{path}{k}'")
                walk(v, f"{path}{k}.")
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{path}{i}.")

    walk(copy.deepcopy(payload), "")
