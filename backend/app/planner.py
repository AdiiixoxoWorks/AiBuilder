"""Deterministic design planner with optional provider vision for reference images.

The planner creates an editable, reviewable plan. It never sends input to Minecraft.
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any

from .imaging import analyze_image, is_saturated, prepare_for_model
from .materials import (
    CATALOG,
    apply_substitute,
    build_materials,
    display_name,
    nearest_materials,
    palette_from_colors,
    rebuild_materials_inputs,
    recompute_materials,
    recompute_plan_materials,
)
from .models import (
    ActionProposal,
    Dimensions,
    Evidence,
    MaterialRequirement,
    Mode,
    PaletteEntry,
    Phase,
    Plan,
    PlanRevision,
    PlanStep,
    ReferenceAnalysis,
)
from .providers.base import ProviderError, parse_json_object
from .util import new_id, now_iso, slug

MAX_PALETTE = 9
GUIDED_CHUNK = 24
PHASE_ORDER = ["phase_prep", "phase_site", "phase_foundation", "phase_structure", "phase_roof", "phase_details", "phase_inspect"]

VARIANT_ANCHORS: dict[str, list[tuple[str, str]]] = {
    "japanese": [
        ("stone_bricks", "foundation"),
        ("dark_oak_planks", "walls"),
        ("dark_oak_log", "framing"),
        ("dark_oak_stairs", "roof"),
        ("red_concrete", "accent"),
        ("glass", "window"),
        ("lantern", "lighting"),
        ("dark_oak_slab", "trim"),
    ],
    "castle": [
        ("deepslate_bricks", "foundation"),
        ("stone_bricks", "walls"),
        ("dark_oak_log", "framing"),
        ("dark_oak_stairs", "roof"),
        ("red_concrete", "accent"),
        ("glass", "window"),
        ("lantern", "lighting"),
    ],
    "cabin": [
        ("cobblestone", "foundation"),
        ("oak_planks", "walls"),
        ("oak_log", "framing"),
        ("dark_oak_stairs", "roof"),
        ("glass", "window"),
        ("torch", "lighting"),
        ("dark_oak_planks", "trim"),
    ],
    "modern": [
        ("stone_bricks", "foundation"),
        ("smooth_stone", "walls"),
        ("dark_oak_log", "framing"),
        ("quartz_block", "roof"),
        ("red_concrete", "accent"),
        ("glass", "window"),
        ("lantern", "lighting"),
    ],
    "house": [
        ("stone_bricks", "foundation"),
        ("dark_oak_planks", "walls"),
        ("dark_oak_log", "framing"),
        ("dark_oak_stairs", "roof"),
        ("glass", "window"),
        ("lantern", "lighting"),
    ],
}

VARIANT_STYLE = {
    "japanese": ("Japanese-Inspired Timber Residence", "Japanese-inspired"),
    "castle": ("Stone Keep", "castle-inspired"),
    "cabin": ("Rustic Shelter", "rustic"),
    "modern": ("Modern Courtyard House", "modern"),
    "house": ("Garden House", "timber-framed"),
}

ROLE_PHASE = {
    "foundation": "phase_foundation",
    "walls": "phase_structure",
    "framing": "phase_structure",
    "roof": "phase_roof",
    "trim": "phase_roof",
    "accent": "phase_roof",
    "window": "phase_details",
    "door": "phase_details",
    "lighting": "phase_details",
}

ROLE_LABEL = {
    "foundation": "foundation",
    "walls": "walls",
    "framing": "timber framing",
    "roof": "roof",
    "trim": "trim",
    "accent": "accent",
    "window": "windows",
    "door": "door",
    "lighting": "lighting",
    "detail": "details",
}

TOKEN_ALIASES = {
    "dark_oak": "dark_oak_planks",
    "spruce": "spruce_planks",
    "oak": "oak_planks",
    "stone_brick": "stone_bricks",
    "brick": "stone_bricks",
    "cobble": "cobblestone",
    "glass_block": "glass",
    "window": "glass",
    "windows": "glass",
    "light": "lantern",
    "lights": "lantern",
    "lighting": "lantern",
    "lamp": "lantern",
    "red": "red_concrete",
    "white": "quartz_block",
    "quartz": "quartz_block",
    "smooth_stone_block": "smooth_stone",
    "deepslate_brick": "deepslate_bricks",
}


def detect_variant(prompt: str) -> str:
    text = prompt.lower()
    if any(k in text for k in ("japanese", "samurai", "pagoda", "torii", "zen", "shoin", "minka")):
        return "japanese"
    if any(k in text for k in ("castle", "fortress", "keep", "citadel")):
        return "castle"
    if any(k in text for k in ("modern", "minimal", "villa", "contemporary")):
        return "modern"
    if any(k in text for k in ("cabin", "rustic", "cottage", "shelter", "barn", "farmhouse")):
        return "cabin"
    return "house"


def match_material(token: str) -> str | None:
    raw = token.strip().lower().replace("minecraft:", "").replace("-", "_")
    if not raw:
        return None
    key = re.sub(r"[^a-z0-9_ ]+", "", raw).strip()
    key_us = key.replace(" ", "_")
    if key_us in CATALOG:
        return key_us
    if key_us in TOKEN_ALIASES:
        return TOKEN_ALIASES[key_us]
    if key_us + "s" in CATALOG:
        return key_us + "s"
    if key_us.rstrip("s") in CATALOG:
        return key_us.rstrip("s")
    if key_us in TOKEN_ALIASES:
        return TOKEN_ALIASES[key_us]
    # Loose contains match for phrases such as "dark oak wood".
    for alias, mat in sorted(TOKEN_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if alias.replace("_", " ") in key.replace("_", " "):
            return mat
    for mid in sorted(CATALOG.keys(), key=lambda s: -len(s)):
        if mid.replace("_", " ") in key.replace("_", " "):
            return mid
    return None


def parse_preferred_palette(text: str) -> list[str]:
    out: list[str] = []
    for token in re.split(r"[,;\n]+", text or ""):
        mat = match_material(token)
        if mat and mat not in out:
            out.append(mat)
    return out


def infer_role(material_id: str) -> str:
    m = material_id
    if m in ("stone_bricks", "deepslate_bricks", "cobblestone", "stone", "polished_andesite", "sandstone", "bricks"):
        return "foundation"
    if m.endswith("_log") or m in ("oak_log", "spruce_log", "dark_oak_log"):
        return "framing"
    if m.endswith("_planks") or m in ("smooth_stone", "stone", "quartz_block"):
        return "walls"
    if m.endswith("_stairs") or m.endswith("_slab"):
        return "roof"
    if m == "glass" or m.endswith("_pane"):
        return "window"
    if m in ("lantern", "torch", "glowstone", "sea_lantern"):
        return "lighting"
    if m.endswith("_door"):
        return "door"
    c = CATALOG[m].approx_color if m in CATALOG else (128, 128, 128)
    return "accent" if is_saturated(c) else "trim"


def _compose_palette(
    variant: str,
    explicit: list[str],
    color_candidates: list[str],
    provider_candidates: list[str],
) -> list[tuple[str, str]]:
    anchors = [(m, r) for m, r in VARIANT_ANCHORS[variant] if m in CATALOG]
    anchor_roles = {m: r for m, r in anchors}
    chosen: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(mat: str, role: str | None = None) -> None:
        if mat not in CATALOG or mat in seen or len(chosen) >= MAX_PALETTE:
            return
        chosen.append((mat, role or anchor_roles.get(mat) or infer_role(mat)))
        seen.add(mat)

    if explicit:
        for mat in explicit:
            add(mat)
        for mat, role in anchors:
            if len(chosen) >= MAX_PALETTE:
                break
            add(mat, role)
    else:
        for mat, role in anchors:
            add(mat, role)
        extras = color_candidates + provider_candidates
        for mat in extras:
            if len(chosen) >= MAX_PALETTE:
                break
            if mat in seen or mat not in CATALOG:
                continue
            # Extra materials take secondary roles so core geometry stays intact.
            taken = {r for _m, r in chosen}
            role = infer_role(mat)
            if role in ("foundation", "walls", "framing", "roof", "window", "door", "lighting") or role in taken:
                role = "accent" if "accent" not in taken else ("trim" if "trim" not in taken else "accent")
            add(mat, role)

    # Make sure every structural role has a material even with short explicit palettes.
    present_roles = {r for _m, r in chosen}
    for mat, role in anchors:
        if role in ("foundation", "walls", "framing", "roof"):
            if role not in present_roles:
                if len(chosen) >= MAX_PALETTE:
                    # Replace the least structural extra.
                    for i in range(len(chosen) - 1, -1, -1):
                        if chosen[i][1] in ("accent", "trim"):
                            seen.discard(chosen[i][0])
                            chosen.pop(i)
                            break
                if len(chosen) < MAX_PALETTE:
                    add(mat, role)
                    present_roles = {r for _m, r in chosen}
                    if mat in seen:
                        pass
    return chosen


# ---- reference image interpretation ---------------------------------------


def _provider_vision(
    provider_registry,
    prompt: str,
    images: list[dict[str, Any]],
    *,
    allow_images: bool,
    logger=None,
) -> tuple[ReferenceAnalysis | None, str, str | None, float]:
    """Return (analysis, provider label, skip/failure note, confidence)."""
    if provider_registry is None:
        return None, "Mock (local rules) + local image analysis", None, 0.0
    try:
        provider = provider_registry.get_provider()
    except ProviderError as exc:
        return None, "Not configured", f"Provider not configured: {exc}", 0.0
    label = f"{provider.label} ({provider.model})"
    if not images:
        return None, label, None, 0.0
    if not provider.supports_vision:
        note = (
            f"Semantic image interpretation was not performed: {provider.label} does not have vision enabled. "
            "Reference analysis is limited to local file metadata and colors; no image was sent to the provider."
        )
        return None, label, note, 0.0
    if provider.is_external and not allow_images:
        note = (
            "External image sharing is disabled, so the reference image was not sent to the external provider. "
            "Reference analysis is limited to local file metadata and colors."
        )
        return None, label, note, 0.0
    prepared = []
    for img in images[:3]:
        try:
            data = prepare_for_model(open(img["path"], "rb").read())
            prepared.append(data)
        except Exception:
            continue
    if not prepared:
        return None, label, "Reference images could not be prepared for the vision provider.", 0.0
    system = (
        "You are a careful Minecraft building analyst. Return ONLY one JSON object matching this shape: "
        '{"visible_details": string[], "inferred_details": string[], "palette_suggestions": string[], '
        '"style": string, "confidence": number 0..1, "notes": string}. '
        "Put only details actually visible in the images in visible_details. Put guesses in inferred_details. "
        "Never claim to know hidden dimensions, interiors, or unseen sides. Suggest only blocks from this list: "
        + ", ".join(sorted(CATALOG.keys()))
        + ". Keep each list to at most 6 short items."
    )
    user = f"User's build request: {prompt or '(none)'}\nAnalyze the attached reference image(s)."
    try:
        data, _result = provider_registry.complete_json(
            [{"role": "user", "content": user}], system=system, images=prepared, max_tokens=700
        )
        analysis = ReferenceAnalysis.model_validate(data)
        return analysis, label, None, analysis.confidence
    except Exception as exc:
        if logger:
            logger(f"Vision analysis failed: {type(exc).__name__}: {str(exc)[:160]}")
        return None, label, f"Provider vision analysis failed: {str(exc)[:180]}", 0.0


def _analyze_references(project: dict[str, Any], images: list[dict[str, Any]], provider_registry, *, log=None) -> dict[str, Any]:
    prompt = project.get("description", "")
    reference_summary: list[Evidence] = []
    visual_details: list[Evidence] = []
    inferred_details: list[Evidence] = []
    uncertainties: list[str] = []
    weighted_colors: list[tuple[tuple[int, int, int], float]] = []
    local_analyses: list[dict[str, Any]] = []
    for img in images:
        try:
            a = analyze_image(img["path"])
            local_analyses.append({"image": img, "analysis": a})
            reference_summary.append(Evidence(label=f"Reference: {img['filename']}", source="image-analysis", detail=a.as_evidence(img["filename"])))
            for c in a.dominant_colors[:5]:
                weighted_colors.append((tuple(c["rgb"]), float(c["share"])))
        except Exception as exc:
            uncertainties.append(f"Reference image '{img.get('filename', 'image')}' could not be analyzed locally: {type(exc).__name__}.")

    # Aggregate dominant colors across images.
    agg: dict[tuple[int, int, int], float] = {}
    for rgb, share in weighted_colors:
        agg[rgb] = agg.get(rgb, 0.0) + share
    top_colors = [rgb for rgb, _w in sorted(agg.items(), key=lambda kv: -kv[1])[:6]]

    color_candidates: list[str] = []
    for rgb in top_colors[:5]:
        for cand in nearest_materials(rgb, limit=2):
            if cand not in color_candidates:
                color_candidates.append(cand)
                break
    style_text = ""
    provider_label = "Mock (local rules) + local image analysis"
    allow_images = bool(project.get("_allow_external_images", False))

    if images:
        uncertainties.append(
            "A reference image shows only visible surfaces. Exact hidden dimensions, interiors, unseen sides and "
            "material identities cannot be read from a single image; all dimensions and quantities in this plan are approximate."
        )
        analysis, provider_label, note, confidence = _provider_vision(
            provider_registry, prompt, images, allow_images=allow_images, logger=log
        )
        if note:
            uncertainties.append(note)
        if analysis is not None:
            style_text = analysis.style
            if confidence >= 0.35:
                for detail in analysis.visible_details[:6]:
                    visual_details.append(Evidence(label="Provider vision — visible detail", source="provider-vision", detail=detail))
                for detail in analysis.inferred_details[:6]:
                    inferred_details.append(Evidence(label="Provider vision — inferred detail", source="inference", detail=detail))
                for s in analysis.palette_suggestions[:5]:
                    mat = match_material(s)
                    if mat and mat not in color_candidates:
                        color_candidates.append(mat)
                if analysis.notes:
                    uncertainties.append(f"Provider vision note: {analysis.notes[:300]}")
            else:
                uncertainties.append(
                    f"The vision provider returned a low-confidence interpretation (confidence {confidence:.2f}). "
                    "It was not used for firm design claims."
                )
    else:
        provider_label = _safe_provider_label(provider_registry)
        uncertainties.append(
            "No reference image was uploaded. Visible-detail analysis is unavailable; style, palette and geometry "
            "are inferred from your text, selected options and the planner's templates."
        )
        # Inferred style from prompt keywords.
        blob = " ".join([prompt, project.get("style", ""), project.get("palette_pref", "")]).lower()
        if any(k in blob for k in ("japanese", "samurai", "pagoda", "zen")):
            inferred_details.append(Evidence(label="Inferred style", source="inference", detail="Japanese-inspired timber framing and layered roof, inferred from the prompt."))
        elif any(k in blob for k in ("castle", "keep", "fortress")):
            inferred_details.append(Evidence(label="Inferred style", source="inference", detail="Keep-like massing with a stone base and a stepped roof, inferred from the prompt."))
    if images and not visual_details:
        inferred_details.append(
            Evidence(label="Inferred intent", source="inference", detail="Design intent is inferred from the prompt and options; no semantic image interpreter was available.")
        )
    return {
        "reference_summary": reference_summary,
        "visual_details": visual_details,
        "inferred_details": inferred_details,
        "uncertainties": uncertainties,
        "color_candidates": color_candidates,
        "provider_label": provider_label,
        "local_analyses": local_analyses,
        "style_text": style_text,
    }


def _safe_provider_label(provider_registry) -> str:
    if provider_registry is None:
        return "Mock (local rules) + local image analysis"
    try:
        p = provider_registry.get_provider()
        return f"{p.label} ({p.model})"
    except ProviderError:
        return "Not configured"


# ---- geometry and steps ----------------------------------------------------


def _role_counts(palette: list[PaletteEntry], dims: Dimensions, complexity: str, mode: Mode, variant: str) -> dict[str, int]:
    w, d, h = dims.width, dims.depth, dims.height
    perimeter = max(8, 2 * (w + d) - 4)
    wall_h = max(1, h - 2)
    roof_h = max(1, min(max(1, h - 3), round(min(w, d) / 4) + (1 if variant in ("japanese", "castle") else 0)))
    door_count = 1 if any(e.role == "door" for e in palette) else 0
    door_opening = 2
    window_count = max(2, min(12, (w + d) // 3 + (2 if complexity == "detailed" else 0)))
    roles: dict[str, list[PaletteEntry]] = {}
    for e in palette:
        roles.setdefault(e.role, []).append(e)

    def split(total: int, items: list[PaletteEntry]) -> int:
        return max(1, math.ceil(total / max(1, len(items)))) if total > 0 else 0

    counts: dict[str, int] = {e.minecraft_id.replace("minecraft:", ""): 0 for e in palette}
    for role, items in roles.items():
        if role == "foundation":
            total = w * d
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "walls":
            total = max(4, perimeter * wall_h - door_opening - window_count)
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "framing":
            total = 4 * wall_h + (perimeter // 2 if complexity == "detailed" else 0)
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "roof":
            is_stairs = any("stairs" in e.minecraft_id.replace("minecraft:", "") for e in items)
            if is_stairs:
                total = math.ceil((w + 2) * (d + 2) * 0.5 + roof_h * perimeter * 0.3)
            else:
                total = math.ceil((w + 1) * (d + 1) * 0.35) + perimeter
            if complexity == "detailed":
                total = math.ceil(total * 1.08)
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "trim":
            total = max(8, 2 * (w + 3 + d + 3) - 4)
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "accent":
            total = max(6, math.ceil(perimeter / 2) + (4 if complexity != "simple" else 0))
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "window":
            total = window_count
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
        elif role == "door":
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = max(1, door_count)
        elif role == "lighting":
            for e in items:
                if e.minecraft_id.replace("minecraft:", "") == "torch":
                    counts[e.minecraft_id.replace("minecraft:", "")] = max(4, perimeter // 2)
                else:
                    counts[e.minecraft_id.replace("minecraft:", "")] = max(2, math.ceil((w + d) / 6))
        else:
            total = max(4, perimeter // 2)
            for e in items:
                counts[e.minecraft_id.replace("minecraft:", "")] = split(total, items)
    return counts


def _make_palette(chosen: list[tuple[str, str]], mode: Mode) -> list[PaletteEntry]:
    # Keep slots in role order: foundation, walls, framing, roof, window, door, lighting, accent, trim, details.
    order = {"foundation": 0, "walls": 1, "framing": 2, "roof": 3, "trim": 4, "window": 5, "door": 6, "lighting": 7, "accent": 8}
    ordered = sorted(chosen, key=lambda mr: order.get(mr[1], 9))
    entries: list[PaletteEntry] = []
    for index, (mat, role) in enumerate(ordered[:MAX_PALETTE], start=1):
        md = CATALOG[mat]
        note = ""
        if role == "foundation":
            note = "Load in hotbar slot; used for the floor and foundation course."
        elif role == "walls":
            note = "Main wall fill; keep a doorway and window openings clear."
        elif role == "framing":
            note = "Corner posts and timber accents."
        elif role == "roof":
            note = "Stepped roof layers with a one-block overhang." if "stairs" in mat else "Flat/slab roof surface."
        elif role == "window":
            note = "Window openings; confirm the opening is empty before placing."
        elif role == "lighting":
            note = "Place under the roof overhang and beside the entrance."
        elif role == "accent":
            note = "Roof or trim accent."
        elif role == "door":
            note = "Doorway furnishing."
        entries.append(
            PaletteEntry(
                material=md.name,
                minecraft_id=md.minecraft_id,
                role=role,
                creative_slot=index,
                survival_slot=index,
                notes=note,
            )
        )
    return entries


def _usage_from_palette(palette: list[PaletteEntry], counts: dict[str, int], dims: Dimensions, mode: Mode) -> dict[str, dict[str, Any]]:
    usage: dict[str, dict[str, Any]] = {}
    reserve_rates = {
        "foundation": 0.08,
        "walls": 0.10,
        "framing": 0.15,
        "roof": 0.10,
        "trim": 0.10,
        "accent": 0.10,
        "window": 0.25,
        "door": 0.0,
        "lighting": 0.15,
        "detail": 0.10,
    }
    usage_text = {
        "foundation": f"Floor and foundation course across the approx. {dims.width}×{dims.depth} footprint",
        "walls": "Exterior wall infill (doorway and window openings excluded from the estimate)",
        "framing": "Corner posts and timber framing",
        "roof": "Roof surface and stepped layers with overhang",
        "trim": "Roof edge and trim details",
        "accent": "Roof, entrance or trim accents",
        "window": "Window openings",
        "door": "Entrance door",
        "lighting": "Entrance and exterior lighting",
        "detail": "Decorative details",
    }
    for e in palette:
        key = e.minecraft_id.replace("minecraft:", "")
        base = int(counts.get(key, 0))
        if base <= 0:
            continue
        rr = reserve_rates.get(e.role, 0.1)
        extra = 0.0
        if e.role in ("foundation",):
            extra = 4
        elif e.role in ("window", "lighting"):
            extra = 1
        reserve = max(0, math.ceil(base * rr + extra)) if mode == "survival" else 0
        usage[key] = {
            "quantity": base,
            "reserve": reserve,
            "phase_id": ROLE_PHASE.get(e.role, "phase_structure"),
            "intended_use": usage_text.get(e.role, "Detail accents"),
            "source": "plan",
        }
    return usage


def _phase_defs(mode: Mode, dims: Dimensions) -> list[Phase]:
    phases: list[Phase] = []
    if mode == "survival":
        phases.append(
            Phase(
                id="phase_prep",
                title="Preparation & materials",
                description=(
                    "Survival preflight: gather and craft every bill-of-materials line, place the palette blocks "
                    f"in hotbar slots 1–{MAX_PALETTE} as assigned, and confirm materials are ready before Start."
                ),
                order=0,
                kind="preparation",
                dependencies=[],
            )
        )
    phases.extend(
        [
            Phase(
                id="phase_site",
                title="Site check & baseline",
                description="Capture the worksite, confirm the correct world and mark the clear footprint. No block is changed here.",
                order=len(phases),
                kind="build",
                dependencies=["plan_approved", "minecraft_focused"],
            ),
            Phase(
                id="phase_foundation",
                title="Flooring layer 1 & foundation",
                description=f"FIRST BUILD LAYER: lay the complete ground-floor/foundation footprint ({dims.width}×{dims.depth}) block-by-block from the approved lowest-layer plan. Verify the full layer against the blueprint before starting walls.",
                order=len(phases) + 1,
                kind="build",
                dependencies=["phase_site"],
            ),
            Phase(
                id="phase_structure",
                title="Timber frame & walls",
                description="Place corner posts/framing, then wall infill. Leave the centered doorway and window openings empty.",
                order=len(phases) + 2,
                kind="build",
                dependencies=["phase_foundation"],
            ),
            Phase(
                id="phase_roof",
                title="Roof & trim",
                description="Build the roof with a one-block overhang, then add edge trim and accents.",
                order=len(phases) + 3,
                kind="build",
                dependencies=["phase_structure"],
            ),
            Phase(
                id="phase_details",
                title="Windows, door & lighting",
                description="Fill window openings, hang/fit lighting and finish the entrance.",
                order=len(phases) + 4,
                kind="build",
                dependencies=["phase_roof"],
            ),
            Phase(
                id="phase_inspect",
                title="Inspection",
                description="Capture screenshots from three views and compare the result with the plan and references.",
                order=len(phases) + 5,
                kind="inspection",
                dependencies=["phase_details"],
            ),
        ]
    )
    return phases


def _select_action(mat: str, slot: int, mode: Mode) -> ActionProposal:
    md = CATALOG[mat]
    query = (md.search_query or md.name.lower().replace("block of ", "").replace(" of ", " "))
    query = re.sub(r"[^a-z0-9 _\-]", "", query)[:38].strip() or "stone"
    if mode == "creative":
        return ActionProposal(
            action_id=new_id("act"),
            action_type="creative_select_block",
            parameters={"block": md.minecraft_id, "hotbar_slot": slot, "search_query": query},
            preconditions=["minecraft_window_focused", "creative_mode", "creative_inventory_calibrated"],
            expected_result=f"Hotbar slot {slot} holds {md.name} after the inventory closes",
            verification_required=True,
            risk_level="low",
            requires_approval=False,
            confidence=0.9,
            description=f"Open the Creative inventory, search '{query}', hover the first result, press {slot} to move it to hotbar slot {slot}, then close the inventory.",
            reason="Load a planned palette block using the normal Creative inventory.",
            expected_outcome=f"{md.name} appears in hotbar slot {slot}.",
            reversibility="reversible",
            scope="one creative inventory lookup",
        )
    return ActionProposal(
        action_id=new_id("act"),
        action_type="select_hotbar_slot",
        parameters={"slot": slot},
        preconditions=["minecraft_window_focused"],
        expected_result=f"Hotbar slot {slot} is selected; it must already contain {md.name}",
        verification_required=False,
        risk_level="low",
        requires_approval=False,
        confidence=0.9,
        description=f"Press {slot} to select hotbar slot {slot}. Before starting, put {md.name} in this slot.",
        reason="Select the planned Survival hotbar slot.",
        expected_outcome=f"Hotbar slot {slot} is selected.",
        reversibility="reversible",
        scope="one hotbar key press",
    )


def _placement_action(mat: str, slot: int, target_hint: str, role: str, mode: Mode) -> ActionProposal:
    md = CATALOG[mat]
    risk = "medium" if mode == "creative" else "medium"
    return ActionProposal(
        action_id=new_id("act"),
        action_type="place_at_crosshair",
        parameters={"expected_slot": slot, "expected_item": md.minecraft_id},
        preconditions=[
            "minecraft_window_focused",
            "selected_hotbar_slot_verified",
            "aim_confirmed",
            "target_is_empty_and_within_approved_footprint",
        ],
        expected_result=f"One {md.name} appears in the world where the crosshair points; it does not replace or damage existing structures.",
        verification_required=True,
        risk_level=risk,
        requires_approval=True,
        confidence=0.85,
        description=f"Aim at the next empty {ROLE_LABEL.get(role, role)} spot, then right-click once to place {md.name}.",
        reason="Guided placement: each block is aimed by you and placed by the controller only after confirmation.",
        expected_outcome=f"A new {md.name} block is visible at the aim point.",
        reversibility="reversible if corrected by the job; removing existing blocks needs separate approval",
        changes_design=False,
        guided_aim=True,
        target_hint=target_hint,
        location_hint="Approved worksite footprint only",
        scope="one block placement",
    )


def _build_steps(phases: list[Phase], palette: list[PaletteEntry], counts: dict[str, int], dims: Dimensions, mode: Mode) -> list[PlanStep]:
    steps: list[PlanStep] = []

    def add(phase_id: str, title: str, description: str, action: ActionProposal | None = None, *, repeat: int = 1, guided: bool = False, target_hint: str = "", approval: bool = False, verification: list[str] | None = None, requires_approval: bool = False, approval_reason: str = "") -> PlanStep:
        step = PlanStep(
            id=new_id("step"),
            phase_id=phase_id,
            order=len([s for s in steps if s.phase_id == phase_id]),
            title=title,
            description=description,
            action=action,
            repeat=repeat,
            guided_aim=guided,
            target_hint=target_hint,
            requires_approval=requires_approval,
            approval_reason=approval_reason,
            verification_criteria=verification or [],
        )
        steps.append(step)
        return step

    # Site check
    add(
        "phase_site",
        "Capture baseline screenshot",
        "Capture the current Minecraft view. Compare it with the worksite you marked. This step sends no game input.",
        ActionProposal(
            action_id=new_id("act"),
            action_type="observe",
            parameters={},
            preconditions=["minecraft_window_focused"],
            expected_result="A fresh baseline screenshot is stored with the checkpoint.",
            verification_required=False,
            risk_level="low",
            requires_approval=False,
            confidence=0.95,
            description="Capture a screenshot and record visible state. Unknown values stay Unknown.",
            expected_outcome="Baseline screenshot saved.",
            scope="one screenshot",
        ),
        verification=["Baseline screenshot exists and is stored with the checkpoint."],
    )

    by_role: dict[str, list[PaletteEntry]] = {}
    for e in palette:
        by_role.setdefault(e.role, []).append(e)

    phase_container = {
        "foundation": "phase_foundation",
        "framing": "phase_structure",
        "walls": "phase_structure",
        "roof": "phase_roof",
        "trim": "phase_roof",
        "accent": "phase_roof",
        "window": "phase_details",
        "door": "phase_details",
        "lighting": "phase_details",
    }
    role_sequence = ["foundation", "framing", "walls", "roof", "trim", "accent", "window", "door", "lighting", "detail"]

    for role in role_sequence:
        entries = by_role.get(role, [])
        for entry in entries:
            mat = entry.minecraft_id.replace("minecraft:", "")
            if mat not in CATALOG:
                continue
            base = int(counts.get(mat, 0))
            if base <= 0:
                continue
            phase_id = phase_container.get(role, "phase_structure")
            slot = entry.creative_slot if mode == "creative" else entry.survival_slot
            # Load/select the block.
            add(
                phase_id,
                f"Select {entry.material} in hotbar slot {slot}",
                (
                    f"Use the Creative inventory to put {entry.material} in hotbar slot {slot}."
                    if mode == "creative"
                    else f"Put {entry.material} in hotbar slot {slot} before starting; this step presses {slot}."
                ),
                _select_action(mat, slot, mode),
                verification=[
                    f"Hotbar slot {slot} changes to the planned item, or is attested in the next placement approval."
                    if mode == "creative"
                    else f"Hotbar slot {slot} must hold {entry.material}; the first placement approval asks you to attest it."
                ],
                requires_approval=False,
            )
            # Guided placement chunks. The first placement approval for this material
            # includes the Survival hotbar attestation, so no separate action-less step is needed.
            remaining = base
            placed = 0
            chunk_index = 1
            total_chunks = math.ceil(base / GUIDED_CHUNK)
            while remaining > 0:
                count = min(GUIDED_CHUNK, remaining)
                target = (
                    f"{ROLE_LABEL.get(role, role).title()} placement — {entry.material}, block {placed + 1}–{placed + count} of {base} "
                    f"for the approx. {dims.width}×{dims.depth} plan. Aim at the next empty approved spot."
                )
                desc = (
                    f"Guided placement batch {chunk_index}/{total_chunks}: {count} separate placements of {entry.material}. "
                    "For each placement, aim the crosshair at the next approved empty spot and approve. "
                    "The controller selects the slot if needed, right-clicks once, releases input, captures a new screenshot and checks for a visible change."
                )
                if role == "roof" and "stairs" in mat:
                    desc += " Follow the planned roof edge; face the stairs toward the outside corner."
                add(
                    phase_id,
                    f"Place {entry.material} ({placed + 1}–{placed + count} of {base})",
                    desc,
                    _placement_action(mat, slot, target, role, mode),
                    repeat=count,
                    guided=True,
                    target_hint=target,
                    approval=True,
                    verification=[
                        "Releases the right mouse button after every single placement.",
                        "New screenshot shows changed pixels around the crosshair region after the click.",
                        "If no visible change is detected, the job pauses for help; it does not assume a block was placed.",
                        "The job never removes existing blocks to correct a placement without separate approval.",
                    ],
                    requires_approval=True,
                    approval_reason=f"Guided aim and placement of one {entry.material} block.",
                )
                remaining -= count
                placed += count
                chunk_index += 1

    # Inspection: bounded look steps and observe steps.
    def look_step(title: str, dx: int, dy: int = 0) -> None:
        add(
            "phase_inspect",
            title,
            f"Turn the view with a bounded mouse movement (dx={dx}, dy={dy}) and confirm the game stays focused.",
            ActionProposal(
                action_id=new_id("act"),
                action_type="look",
                parameters={"dx": dx, "dy": dy},
                preconditions=["minecraft_window_focused"],
                expected_result="The in-game view rotates slightly for inspection.",
                verification_required=False,
                risk_level="low",
                requires_approval=False,
                confidence=0.9,
                description=f"Move the mouse relative by ({dx}, {dy}) inside the game window.",
                expected_outcome="A new viewing angle for inspection.",
                reversibility="reversible by turning back",
                scope="bounded look movement",
            ),
            verification=["Controller confirms the bounded mouse movement was sent with no keys or buttons held."],
        )

    def observe_step(title: str) -> None:
        add(
            "phase_inspect",
            title,
            "Capture a screenshot from this angle and store it as inspection evidence. Unknown state stays Unknown.",
            ActionProposal(
                action_id=new_id("act"),
                action_type="observe",
                parameters={},
                preconditions=["minecraft_window_focused"],
                expected_result="An inspection screenshot is stored.",
                verification_required=False,
                risk_level="low",
                requires_approval=False,
                confidence=0.95,
                description="Capture screenshot.",
                expected_outcome="Inspection screenshot saved.",
                scope="one screenshot",
            ),
            verification=["Inspection screenshot exists."],
        )

    observe_step("Inspect front view")
    look_step("Turn left for side view", -150, 0)
    observe_step("Inspect left-side view")
    look_step("Turn back to center", 150, 0)
    observe_step("Inspect right-side view")
    look_step("Turn right for the other side", 150, 0)
    return steps


def _compile(
    *,
    phases: list[Phase],
    palette: list[PaletteEntry],
    dims: Dimensions,
    mode: Mode,
    complexity: str,
    variant: str,
) -> tuple[list[PlanStep], list[MaterialRequirement], dict[str, int], list[str]]:
    counts = _role_counts(palette, dims, complexity, mode, variant)
    usage = _usage_from_palette(palette, counts, dims, mode)
    materials = build_materials(usage, mode, phase_order=PHASE_ORDER)
    steps = _build_steps(phases, palette, counts, dims, mode)
    notes = [
        "Material quantities are planning estimates from footprint, height, style and palette, not exact voxel counts. Show every material and its total before construction; add a small reserve and verify actual placement needs as you build.",
        "Each guided placement step is one block. The batch repeat count means separate approvals, not repeated clicks at one aim point.",
    ]
    return steps, materials, counts, notes


# ---- plan generation -------------------------------------------------------


def generate_plan(project: dict[str, Any], images: list[dict[str, Any]], provider_registry=None, *, log=None) -> Plan:
    mode: Mode = project.get("mode", "creative")  # type: ignore[assignment]
    prompt = (project.get("description") or "").strip()
    style = (project.get("style") or "").strip()
    variant = detect_variant(" ".join([prompt, style]))
    dims = Dimensions(width=int(project["footprint_w"]), depth=int(project["footprint_d"]), height=int(project["height"]))
    complexity = project.get("complexity", "balanced")
    refs = _analyze_references(project, images, provider_registry, log=log)
    explicit = parse_preferred_palette(project.get("palette_pref", ""))
    chosen = _compose_palette(variant, explicit, refs["color_candidates"], [])
    palette = _make_palette(chosen, mode)
    phases = _phase_defs(mode, dims)
    steps, materials, _counts, extra_notes = _compile(
        phases=phases, palette=palette, dims=dims, mode=mode, complexity=complexity, variant=variant
    )
    uncertainties = list(refs["uncertainties"]) + extra_notes
    uncertainties.extend(
        [
            "Roof shape, interior layout and exact block counts are inferred from the prompt and options; they are not measurements of the reference.",
            "The compiled steps use guided aim for every placement. This version does not auto-aim the camera at arbitrary 3D targets.",
            "Garden, bridge, courtyard, storage interiors and other exterior dependencies are recorded as scope notes, not fully compiled geometry, unless their blocks are in the palette and appear as steps.",
            "Mobs, darkness, weather, falling, lava and other live hazards are not visible to the planner. The controller pauses when it cannot verify a safe state.",
        ]
    )
    if provider_registry is not None:
        try:
            provider = provider_registry.get_provider()
            provider_label = f"{provider.label} ({provider.model})"
        except ProviderError:
            provider_label = "Not configured"
    else:
        provider_label = "Mock (local rules) + local image analysis"
    if images and mode == "creative":
        uncertainties.append("No image or plan grants permission to remove existing blocks. Removing anything not placed by this job needs explicit approval.")

    w, d, h = dims.width, dims.depth, dims.height
    title_base, style_word = VARIANT_STYLE[variant]
    title = f"{style_word.title()} · {title_base}" if not project["name"] else f"{project['name']}"
    # Use the project name as title, but keep a descriptive subtitle in interpretation.
    if not prompt:
        prompt = f"{style_word.title()} {style_base(variant)}, approx. {w}×{d}, height {h}, built in {mode} mode."

    palette_names = ", ".join(e.material for e in palette)
    interpretation = (
        f"{style_word.capitalize()} design for the request: “{prompt}” "
        f"The plan uses a {w}×{d} footprint with an approximate height of {h} blocks and a {complexity} level of detail. "
        f"The palette is {palette_names}"
        + (f", adjusted with your preferred blocks ({project.get('palette_pref')})" if project.get("palette_pref") else "")
        + ". The build is split into independently verified phases and uses only normal visible Minecraft controls."
    )
    if mode == "survival":
        interpretation += " Survival mode requires the bill of materials to be gathered, crafted, verified and marked ready before construction can start."

    roof_has_stairs = any(e.role == "roof" and "stairs" in e.minecraft_id for e in palette)
    has_slab = any("slab" in e.minecraft_id for e in palette)
    roof_h = max(1, min(max(1, h - 3), round(min(w, d) / 4) + (1 if variant in ("japanese", "castle") else 0)))
    if roof_has_stairs:
        roof = (
            f"Inferred stepped roof with about {roof_h} layers and a one-block overhang beyond the walls; ridge runs along the longer side. "
            "Build from the outer eave inward, facing stair blocks outward. Exact slope is a design choice, not an image measurement."
        )
    elif has_slab:
        roof = "Inferred low slab roof with a one-block overhang. Keep layers symmetrical; exact slope is a design choice."
    else:
        roof = "Inferred flat roof with a one-block parapet/overhang using the planned roof-role blocks. The reference image cannot confirm the unseen roof."

    protected = (project.get("protected_structures") or "").strip()
    protected_text = protected or "all existing structures, chests, farms, paths and other players' property"
    safety = [
        f"Protected by default: {protected_text}. Never mine, loot, alter or remove them.",
        "Every removal of an existing block requires explicit approval for that specific action.",
        "Guided placements and all removal/mining actions are approval-gated. Low-risk routine steps inside the approved plan run automatically.",
        "Stop and release inputs on focus loss, emergency stop, pause, malformed state, uncertain hotbar/inventory, or player danger.",
        "Do not enter caves, start combat, cross hazardous terrain or travel far from the worksite without specific approval.",
        "Check day/night, hostile mobs, lava, cliffs, deep water and unstable terrain from screenshots before starting each phase.",
    ]
    if mode == "survival":
        safety.append("Never use Creative mode, command blocks, server commands, mods or hidden integrations to bypass Survival restrictions.")
        safety.append("Rare materials or Nether quartz (if used) require explicit approval before use or gathering.")

    layout = (
        f"Approximate footprint {w}×{d} blocks, height about {h}. Suggested layout: one open ground-floor room with the entrance centered on the front wall. "
        f"Leave two blocks of clear working space around the footprint and keep the footprint clear of {protected_text}. Interior partitions are not inferred from an image."
    )
    entrance = "Centered front doorway, one block wide and two blocks tall, with a short clear approach path. Exact placement is a suggested layout, not read from the reference."
    structural = [f"{ROLE_LABEL.get(e.role, e.role).capitalize()}: {e.material}" for e in palette]
    dependencies = [
        "Explicit plan approval before any game input.",
        "Minecraft (Java Edition or Blockintosh Bedrock) must be foreground when input is sent; the player launches Minecraft and positions themselves at the worksite.",
        "Local plans need no paid provider. Remote providers need your key and may cost money.",
    ]
    if mode == "creative":
        dependencies += [
            "Creative inventory calibration (search box and first-result points) is required before creative_select_block can run.",
            f"Hotbar slots 1–{len(palette)} are loaded automatically through the Creative inventory (calibrated GUI).",
            "Guided aim: you aim the crosshair for each placement approval.",
        ]
    else:
        dependencies += [
            "All Survival bill-of-materials finish lines checked/confirmed and marked Ready before Start.",
            f"Put palette blocks into Survival hotbar slots as listed (slots 1–{len(palette)}).",
            "Required tools, crafting stations and fuel (furnace) are the player's responsibility; the app does not claim to verify them unless observed.",
        ]
    if images:
        dependencies.append("Reference images are interpreted for color/local metadata, plus semantic analysis only when a vision-capable provider is configured and allowed.")

    tools: list[str] = []
    for m in materials:
        for t in m.tools:
            if t not in tools:
                tools.append(t)
    if mode == "survival":
        for needed in ("Crafting table", "Furnace", "Fuel (coal or charcoal)"):
            if needed not in tools:
                tools.append(needed)
    else:
        tools.append("Calibrated Creative inventory points")

    verification = [
        "Every executed action is followed by input release and a fresh screenshot.",
        "Placement is marked verified only when the new screenshot shows a visible change near the crosshair; block identity is not OCR-confirmed.",
        "Hotbar selection is marked verified only by visible change or explicit human attestation; unknown counts stay Unknown.",
        "Each phase is checkpointed. A failed verification pauses the job with bounded retries and a clear error.",
        "Final inspection screenshots are captured from three view angles; compare them with the plan and references.",
    ]

    now = now_iso()
    plan = Plan(
        id=new_id("plan"),
        project_id=project["id"],
        version=1,
        status="draft",
        title=title,
        prompt=prompt,
        mode=mode,
        design_interpretation=interpretation,
        reference_summary=refs["reference_summary"],
        visual_details=refs["visual_details"],
        inferred_details=refs["inferred_details"],
        uncertainties=uncertainties,
        dimensions=dims,
        layout=layout,
        entrance=entrance,
        structural_elements=structural,
        roof=roof,
        palette=palette,
        materials=materials,
        phases=phases,
        steps=steps,
        dependencies=dependencies,
        tools_equipment=tools,
        safety_considerations=safety,
        verification_criteria=verification,
        revisions=[],
        gathering_plan=[],
        materials_ready=False,
        provider_used=refs["provider_label"],
        created_at=now,
        updated_at=now,
    )
    refresh_gathering_plan(plan)
    return plan


def style_base(variant: str) -> str:
    return {
        "japanese": "Japanese-inspired house with dark timber framing, a stone foundation, a layered roof, red accents, lanterns and a living garden",
        "castle": "stone keep with a heavy foundation, timber details, a layered roof and lantern-lit entrance",
        "cabin": "rustic shelter with a cobblestone foundation, timber framing, plank walls and a stepped roof",
        "modern": "modern courtyard house with clean walls, a flat roof, glass and bold red accents",
        "house": "timber-framed garden house with a stone foundation, plank walls, windows and a stepped roof",
    }.get(variant, "timber-framed house")


def refresh_gathering_plan(plan: Plan) -> None:
    from .materials import generate_gathering_plan

    plan.gathering_plan = generate_gathering_plan(plan.materials)


def approve_plan(plan: Plan, *, approved_by: str = "local user", note: str = "") -> Plan:
    plan.status = "approved"
    plan.approved_at = now_iso()
    plan.approved_by = approved_by
    plan.approval_note = note
    plan.updated_at = now_iso()
    return plan


def unapprove_plan(plan: Plan) -> None:
    plan.status = "draft"
    plan.approved_at = None
    plan.approved_by = None
    plan.approval_note = ""
    plan.materials_ready = False
    plan.updated_at = now_iso()


# ---- revision --------------------------------------------------------------


def _revise_palette_substitute(palette: list[PaletteEntry], mapping: dict[str, str]) -> list[str]:
    changes = []
    for e in palette:
        mid = e.minecraft_id.replace("minecraft:", "")
        if mid in mapping and mapping[mid] in CATALOG:
            new = mapping[mid]
            e.material = CATALOG[new].name
            e.minecraft_id = CATALOG[new].minecraft_id
            e.notes = "Cheaper Survival substitute chosen during a plan revision."
            changes.append(f"{display_name(mid)} → {CATALOG[new].name}")
    return changes


def _add_palette_role(palette: list[PaletteEntry], material_id: str, role: str) -> tuple[bool, str]:
    if material_id not in CATALOG:
        return False, "Material is not in the catalog."
    if any(e.minecraft_id.replace("minecraft:", "") == material_id for e in palette):
        return False, f"{CATALOG[material_id].name} is already in the palette."
    if len(palette) >= MAX_PALETTE:
        # Drop the last non-core entry, preferring trim then accent.
        for wanted in ("trim", "accent"):
            for i in range(len(palette) - 1, -1, -1):
                if palette[i].role == wanted:
                    palette.pop(i)
                    break
            if len(palette) < MAX_PALETTE:
                break
    if len(palette) >= MAX_PALETTE:
        return False, "Palette is full (9 hotbar slots). Remove a block type first."
    palette.append(
        PaletteEntry(
            material=CATALOG[material_id].name,
            minecraft_id=CATALOG[material_id].minecraft_id,
            role=role,
            creative_slot=len(palette) + 1,
            survival_slot=len(palette) + 1,
            notes="Added during a plan revision.",
        )
    )
    return True, f"Added {CATALOG[material_id].name} as {role}."


def revise_plan(plan: Plan, instruction: str, *, provider_label: str | None = None) -> Plan:
    """Apply deterministic, reviewable revisions. Resets approval and step progress."""
    revised = plan.model_copy(deep=True)
    text = instruction.lower()
    summaries: list[str] = []
    dims = revised.dimensions
    palette = revised.palette
    variant = detect_variant(revised.prompt + " " + revised.title + " " + " ".join(e.material for e in palette))

    if any(k in text for k in ("taller", "raise the roof", "higher roof", "more height")) and not any(k in text for k in ("shorter", "smaller", "cheaper")):
        old = dims.height
        dims.height = min(40, dims.height + (2 if "much" in text or "two" in text else 1))
        summaries.append(f"Height changed from {old} to {dims.height}; roof layers and upper walls increase with it.")
    if any(k in text for k in ("shorter", "lower the roof", "less tall")):
        old = dims.height
        dims.height = max(3, dims.height - 1)
        summaries.append(f"Height changed from {old} to {dims.height}; roof layers decrease.")
    if any(k in text for k in ("bigger", "larger", "wider", "expand")):
        w0, d0 = dims.width, dims.depth
        dims.width, dims.depth = min(41, dims.width + 2), min(41, dims.depth + 2)
        summaries.append(f"Footprint changed from {w0}×{d0} to {dims.width}×{dims.depth}.")
    if any(k in text for k in ("smaller", "compact", "shrink")):
        w0, d0 = dims.width, dims.depth
        dims.width, dims.depth = max(3, dims.width - 2), max(3, dims.depth - 2)
        summaries.append(f"Footprint changed from {w0}×{d0} to {dims.width}×{dims.depth}.")
    if any(k in text for k in ("cheaper", "cheap", "budget", "lower cost", "fewer resources", "less materials")):
        changes = _revise_palette_substitute(
            palette,
            {
                "lantern": "torch",
                "dark_oak_planks": "spruce_planks",
                "dark_oak_log": "spruce_log",
                "stone_bricks": "cobblestone",
                "quartz_block": "smooth_stone",
                "red_concrete": "red_wool",
            },
        )
        if changes:
            summaries.append("Cheaper palette applied: " + "; ".join(changes) + ".")
        else:
            summaries.append("The palette is already using the cheapest catalog options; quantities are unchanged.")
    if any(k in text for k in ("red accent", "add red", "more red", "red trim", "red roof")):
        ok, msg = _add_palette_role(palette, "red_concrete", "accent")
        if not ok and "already" in msg and any(k in text for k in ("more", "stronger")):
            summaries.append("Red concrete is already an accent block; increase its placement count manually by adding the blocks you want during the guided accent steps.")
        else:
            summaries.append(msg)
    if any(k in text for k in ("add lantern", "more light", "more lantern", "brighten", "lighting")):
        ok, msg = _add_palette_role(palette, "lantern", "lighting")
        summaries.append(msg if ok else (msg if "already" in msg else "Could not add lanterns: " + msg))
    if any(k in text for k in ("add window", "more window", "more glass", "add glass")):
        ok, msg = _add_palette_role(palette, "glass", "window")
        summaries.append(msg if ok else (msg if "already" in msg else "Could not add glass: " + msg))
    # Note features that are scope guidance rather than compiled geometry.
    for feature, word in (("garden", "garden"), ("courtyard", "courtyard"), ("bridge", "bridge"), ("storage room", "storage"), ("interior", "interior")):
        if word in text and any(k in text for k in ("add", "more", "include", "make", "with")):
            note = (
                f"Revision request records '{feature}' as scope guidance. This version does not compile {feature} geometry or "
                "landscaping/bridge blocks into executable steps; add those details in a later plan or build them manually."
            )
            if note not in revised.uncertainties:
                revised.uncertainties.append(note)
            summaries.append(f"Recorded {feature} as scope guidance (not compiled into automatic steps).")
    if not summaries:
        summaries.append(
            "No deterministic geometry or palette rule matched this instruction. It was recorded as design guidance in the plan; "
            "review the plan details before approving."
        )
        revised.uncertainties.append(
            f"Uncompiled guidance from revision: “{instruction}”. The compiled steps may not reflect every nuance of this request."
        )

    # Rebuild palette slots, geometry, materials and steps.
    mode = revised.mode
    ordered = sorted(palette, key=lambda e: {"foundation": 0, "walls": 1, "framing": 2, "roof": 3, "trim": 4, "window": 5, "door": 6, "lighting": 7, "accent": 8}.get(e.role, 9))
    for i, e in enumerate(ordered[:MAX_PALETTE], start=1):
        e.creative_slot = i
        e.survival_slot = i
    palette = ordered[:MAX_PALETTE]
    revised.palette = palette
    phases = _phase_defs(mode, dims)
    phases_by_id = {p.id: p for p in revised.phases}
    for p in phases:
        if p.id in phases_by_id:
            p.dependencies = phases_by_id[p.id].dependencies
    revised.phases = phases
    steps, materials, _counts, _notes = _compile(
        phases=phases, palette=palette, dims=dims, mode=mode, complexity="balanced", variant=variant
    )
    revised.steps = steps
    revised.materials = materials
    revised.materials_ready = False
    # Update summary text.
    new_interpretation = revised.design_interpretation + " Revision: " + " ".join(summaries)
    revised.design_interpretation = new_interpretation[-4000:]
    revised.layout = (
        f"Approximate footprint {dims.width}×{dims.depth} blocks, height about {dims.height}. Suggested layout: one open ground-floor room with the entrance centered on the front wall. "
        "Leave two blocks of clear working space around the footprint. Interior partitions are not inferred from an image."
    )
    revised.structural_elements = [f"{ROLE_LABEL.get(e.role, e.role).capitalize()}: {e.material}" for e in palette]
    if not any(e.role == "roof" and "stairs" in e.minecraft_id for e in palette):
        revised.roof = "Inferred flat or slab-style roof with a one-block overhang. Exact slope is a design choice, not an image measurement."
    revised.revisions.append(
        PlanRevision(
            id=new_id("rev"),
            source=provider_label or revised.provider_used,
            instruction=instruction[:1000],
            summary=" ".join(summaries),
            created_at=now_iso(),
        )
    )
    revised.version = revised.version + 1
    revised.status = "draft"
    revised.approved_at = None
    revised.approved_by = None
    revised.approval_note = ""
    revised.updated_at = now_iso()
    refresh_gathering_plan(revised)
    return revised


def patch_plan_fields(plan: Plan, patch: dict[str, Any]) -> Plan:
    """Manual edits that require re-approval. Text fields are safe; geometry edits rebuild the plan."""
    revised = plan.model_copy(deep=True)
    changed_geometry = False
    if patch.get("title"):
        revised.title = patch["title"][:120]
    if patch.get("interpretation"):
        revised.design_interpretation = patch["interpretation"][:4000]
    if patch.get("style"):
        revised.title = revised.title  # style is recorded below
        revised.inferred_details.append(Evidence(label="User style edit", source="inference", detail=f"User selected style: {patch['style'][:120]}"))
    dims = revised.dimensions
    for src, dst in (("footprint_w", "width"), ("footprint_d", "depth"), ("height", "height")):
        if patch.get(src) is not None and patch[src] != getattr(dims, dst):
            setattr(dims, dst, int(patch[src]))
            changed_geometry = True
    if patch.get("palette_names"):
        new_palette: list[PaletteEntry] = []
        old_by_id = {e.minecraft_id.replace("minecraft:", ""): e for e in revised.palette}
        for i, name in enumerate(patch["palette_names"][:MAX_PALETTE]):
            mat = match_material(name)
            if mat is None or mat in {x.minecraft_id.replace("minecraft:", "") for x in new_palette}:
                continue
            prev = old_by_id.get(mat)
            role = prev.role if prev else infer_role(mat)
            new_palette.append(
                PaletteEntry(
                    material=CATALOG[mat].name,
                    minecraft_id=CATALOG[mat].minecraft_id,
                    role=role,
                    creative_slot=i + 1,
                    survival_slot=i + 1,
                    notes="Edited manually; review roles and geometry.",
                )
            )
        if new_palette:
            if {e.minecraft_id for e in new_palette} != {e.minecraft_id for e in revised.palette}:
                changed_geometry = True
            revised.palette = new_palette
    if patch.get("notes"):
        revised.uncertainties.append(f"User note: {patch['notes'][:600]}")
    if changed_geometry:
        variant = detect_variant(revised.prompt + " " + revised.title + " " + " ".join(e.material for e in revised.palette))
        phases = _phase_defs(revised.mode, dims)
        steps, materials, _counts, _notes = _compile(
            phases=phases, palette=revised.palette, dims=dims, mode=revised.mode, complexity="balanced", variant=variant
        )
        revised.phases = phases
        revised.steps = steps
        revised.materials = materials
        revised.layout = (
            f"Approximate footprint {dims.width}×{dims.depth} blocks, height about {dims.height}. Suggested layout: one open ground-floor room with the entrance centered on the front wall."
        )
        revised.structural_elements = [f"{ROLE_LABEL.get(e.role, e.role).capitalize()}: {e.material}" for e in revised.palette]
        revised.uncertainties.append("Manual dimension or palette edits rebuilt the steps and material estimates; review them before approval.")
    revised.revisions.append(
        PlanRevision(
            id=new_id("rev"),
            source="manual edit",
            instruction="Edited plan fields in the web UI",
            summary="Plan fields edited: " + ", ".join(sorted(k for k in patch.keys() if patch[k] not in (None, ""))),
            created_at=now_iso(),
        )
    )
    revised.version += 1
    unapprove_plan(revised)
    refresh_gathering_plan(revised)
    return revised


def apply_material_substitute(plan: Plan, requirement_id: str, substitute_id: str, substitute_name: str) -> Plan:
    revised = plan.model_copy(deep=True)
    revised.materials = apply_substitute(revised.materials, requirement_id, substitute_id, substitute_name, revised.mode)
    ready = recompute_plan_materials(revised.materials, revised.mode)
    revised.materials_ready = False  # always ask the user to confirm readiness again
    revised.revisions.append(
        PlanRevision(
            id=new_id("rev"),
            source="substitution",
            instruction=f"Substitute {substitute_id} for material {requirement_id}",
            summary=f"Approved substitute: {substitute_name}. Quantity kept; confirmed counts reset. Remaining is {0 if ready else 'recalculated'}.",
            created_at=now_iso(),
        )
    )
    revised.version += 1
    # The approved design changed: approval must be refreshed.
    if revised.status == "approved":
        unapprove_plan(revised)
    revised.updated_at = now_iso()
    refresh_gathering_plan(revised)
    return revised
