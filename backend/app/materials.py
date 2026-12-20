"""Block catalog, recipe expansion and Survival bill-of-materials calculations.

All quantities are estimates from the approved design, not observations of the game.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .models import MaterialRequirement, Mode, Recipe
from .util import new_id


@dataclass(frozen=True)
class MaterialDef:
    id: str
    name: str
    category: str = "block"
    gathering_method: str = "Mine or collect through normal Survival gameplay"
    tools: tuple[str, ...] = ()
    processing: str = ""
    recipe: dict[str, Any] | None = None  # {"ingredients": {id: qty}, "output": n, "station": "...", "note": "..."}
    substitutes: tuple[tuple[str, str, str], ...] = ()  # (id, name, note)
    priority: int = 2
    needs_approval: bool = False
    approx_color: tuple[int, int, int] = (128, 128, 128)
    search_query: str = ""

    @property
    def minecraft_id(self) -> str:
        return self.id if ":" in self.id else f"minecraft:{self.id}"


CATALOG: dict[str, MaterialDef] = {}


def _add(m: MaterialDef) -> None:
    CATALOG[m.id] = m


# ---- base / raw resources -------------------------------------------------
_add(MaterialDef("oak_log", "Oak Log", "raw", "Chop oak trees with an axe (never buildings or farms)", ("axe",), substitutes=(("spruce_log", "Spruce Log", "Any overworld log works for planks."),), priority=1, approx_color=(102, 80, 48)))
_add(MaterialDef("spruce_log", "Spruce Log", "raw", "Chop spruce trees with an axe", ("axe",), substitutes=(("oak_log", "Oak Log", "Any overworld log works."),), priority=1, approx_color=(70, 50, 31)))
_add(MaterialDef("dark_oak_log", "Dark Oak Log", "raw", "Chop dark oak trees with an axe (dark oak grows in dark forests)", ("axe",), substitutes=(("spruce_log", "Spruce Log", "Darker substitute for framing."), ("oak_log", "Oak Log", "Lighter substitute.")), priority=1, approx_color=(58, 40, 24)))
_add(MaterialDef("stone", "Stone", "raw", "Mine natural stone with a pickaxe; do not quarry builds, paths or farms", ("pickaxe",), substitutes=(("cobblestone", "Cobblestone", "Available from natural stone or cobblestone generators; different texture."),), processing="Stone must be mined with a pickaxe; it drops cobblestone unless mined with Silk Touch.", priority=1, approx_color=(125, 125, 125)))
_add(MaterialDef("cobblestone", "Cobblestone", "raw", "Mine natural stone with a pickaxe", ("pickaxe",), substitutes=(("stone", "Stone", "Needs Silk Touch to collect as stone."),), priority=1, approx_color=(110, 110, 110)))
_add(MaterialDef("deepslate", "Deepslate", "raw", "Mine deepslate below the surface with a pickaxe", ("pickaxe",), substitutes=(("cobblestone", "Cobblestone", "Surface alternative."),), priority=2, approx_color=(78, 78, 82)))
_add(MaterialDef("andesite", "Andesite", "raw", "Mine natural andesite with a pickaxe", ("pickaxe",), substitutes=(("stone", "Stone", "Common grey alternative."),), priority=2, approx_color=(136, 136, 136)))
_add(MaterialDef("sand", "Sand", "raw", "Dig sand with a shovel near water or in deserts", ("shovel",), substitutes=(), priority=2, approx_color=(219, 207, 163)))
_add(MaterialDef("gravel", "Gravel", "raw", "Dig gravel with a shovel; flint may drop", ("shovel",), priority=3, approx_color=(130, 126, 124)))
_add(MaterialDef("coal", "Coal", "raw", "Mine coal ore with a pickaxe; charcoal from smelting logs is a substitute", ("pickaxe",), substitutes=(("charcoal", "Charcoal", "Smelt any log in a furnace for charcoal."),), priority=2, approx_color=(40, 40, 40)))
_add(MaterialDef("raw_iron", "Raw Iron", "raw", "Mine iron ore with a stone pickaxe or better", ("stone pickaxe or better",), substitutes=(), processing="Smelt raw iron in a furnace to make iron ingots.", priority=2, approx_color=(190, 150, 120)))
_add(MaterialDef("nether_quartz", "Nether Quartz", "raw", "Mine nether quartz ore with a wooden pickaxe or better in the Nether — only with explicit approval", ("wooden pickaxe or better",), substitutes=(("quartz_block", "Quartz Block", "Use if quartz blocks are already available."),), priority=4, needs_approval=True, approx_color=(235, 230, 220)))
_add(MaterialDef("clay_ball", "Clay Ball", "raw", "Dig clay near water with a shovel", ("shovel",), priority=3, approx_color=(158, 164, 176)))

# ---- intermediates --------------------------------------------------------
_add(MaterialDef("oak_planks", "Oak Planks", "processed", "Craft from oak logs", ("axe", "crafting table"), processing="Crafting: 1 oak log → 4 oak planks.", recipe={"ingredients": {"oak_log": 1}, "output": 4, "station": "Crafting Table", "note": "Planks can also be crafted from any overworld log."}, substitutes=(("spruce_planks", "Spruce Planks", "Different tone."),), priority=1, approx_color=(162, 130, 78)))
_add(MaterialDef("spruce_planks", "Spruce Planks", "processed", "Craft from spruce logs", ("axe", "crafting table"), processing="Crafting: 1 spruce log → 4 spruce planks.", recipe={"ingredients": {"spruce_log": 1}, "output": 4, "station": "Crafting Table"}, substitutes=(("oak_planks", "Oak Planks", "Lighter tone."),), priority=1, approx_color=(115, 82, 50)))
_add(MaterialDef("dark_oak_planks", "Dark Oak Planks", "processed", "Craft from dark oak logs", ("axe", "crafting table"), processing="Crafting: 1 dark oak log → 4 dark oak planks.", recipe={"ingredients": {"dark_oak_log": 1}, "output": 4, "station": "Crafting Table"}, substitutes=(("spruce_planks", "Spruce Planks", "Darker, easier to find wood."), ("oak_planks", "Oak Planks", "Starter substitute.")), priority=1, approx_color=(70, 46, 26)))
_add(MaterialDef("stick", "Stick", "processed", "Craft from planks", ("crafting table",), processing="Crafting: 2 planks → 4 sticks.", recipe={"ingredients": {"#planks": 2}, "output": 4, "station": "Crafting Table", "note": "Any wood planks work."}, priority=3, approx_color=(122, 90, 52)))
_add(MaterialDef("iron_nugget", "Iron Nugget", "processed", "Craft from an iron ingot", ("crafting table",), processing="Crafting: 1 iron ingot → 9 iron nuggets.", recipe={"ingredients": {"iron_ingot": 1}, "output": 9, "station": "Crafting Table"}, priority=3, approx_color=(190, 190, 195)))
_add(MaterialDef("iron_ingot", "Iron Ingot", "processed", "Smelt raw iron", ("furnace", "fuel"), processing="Smelting: 1 raw iron + fuel → 1 iron ingot.", recipe={"ingredients": {"raw_iron": 1}, "output": 1, "station": "Furnace", "note": "Requires fuel such as coal or charcoal."}, priority=3, approx_color=(210, 210, 215)))

# ---- building blocks ------------------------------------------------------
_add(MaterialDef("stone_bricks", "Stone Bricks", "block", "Mine stone with a pickaxe, then craft stone bricks", ("pickaxe", "crafting table"), processing="Crafting: 4 stone → 4 stone bricks.", recipe={"ingredients": {"stone": 4}, "output": 4, "station": "Crafting Table"}, substitutes=(("deepslate_bricks", "Deepslate Bricks", "Darker foundation option."), ("stone", "Stone", "Plain alternative; no crafting needed."), ("cobblestone", "Cobblestone", "Rustic alternative.")), priority=1, approx_color=(122, 122, 122)))
_add(MaterialDef("deepslate_bricks", "Deepslate Bricks", "block", "Mine deepslate with a pickaxe, then craft deepslate bricks", ("pickaxe", "crafting table"), processing="Crafting: 4 deepslate → 4 deepslate bricks.", recipe={"ingredients": {"deepslate": 4}, "output": 4, "station": "Crafting Table"}, substitutes=(("stone_bricks", "Stone Bricks", "Lighter, easier to gather."),), priority=2, approx_color=(72, 72, 78)))
_add(MaterialDef("polished_andesite", "Polished Andesite", "block", "Mine andesite, then craft polished andesite", ("pickaxe", "crafting table"), processing="Crafting: 4 andesite → 4 polished andesite.", recipe={"ingredients": {"andesite": 4}, "output": 4, "station": "Crafting Table"}, substitutes=(("stone", "Stone", "Plain grey substitute."),), priority=2, approx_color=(132, 134, 134)))
_add(MaterialDef("smooth_stone", "Smooth Stone", "block", "Smelt stone in a furnace", ("furnace", "pickaxe"), processing="Smelting: 1 stone + fuel → 1 smooth stone.", recipe={"ingredients": {"stone": 1}, "output": 1, "station": "Furnace", "note": "Requires fuel."}, substitutes=(("stone", "Stone", "Unsmelted alternative."),), priority=2, approx_color=(160, 160, 160)))
_add(MaterialDef("quartz_block", "Block of Quartz", "block", "Craft from nether quartz", ("pickaxe", "crafting table"), processing="Crafting: 4 nether quartz → 1 block of quartz.", recipe={"ingredients": {"nether_quartz": 4}, "output": 1, "station": "Crafting Table"}, substitutes=(("smooth_stone", "Smooth Stone", "Overworld substitute; no Nether trip needed."),), priority=4, approx_color=(235, 230, 220)))
_add(MaterialDef("glass", "Glass", "block", "Dig sand with a shovel, then smelt it in a furnace", ("shovel", "furnace", "fuel"), processing="Smelting: 1 sand + fuel → 1 glass.", recipe={"ingredients": {"sand": 1}, "output": 1, "station": "Furnace", "note": "Requires fuel. Use Silk Touch to collect glass without breaking it."}, substitutes=(("glass_pane", "Glass Pane", "Not equivalent to a full glass block; not a 1:1 substitute."),), priority=2, approx_color=(170, 210, 220)))
_add(MaterialDef("dark_oak_stairs", "Dark Oak Stairs", "block", "Craft from dark oak planks", ("axe", "crafting table"), processing="Crafting: 6 dark oak planks → 4 dark oak stairs.", recipe={"ingredients": {"dark_oak_planks": 6}, "output": 4, "station": "Crafting Table"}, substitutes=(("spruce_stairs", "Spruce Stairs", "Easier wood to gather."),), priority=2, approx_color=(66, 43, 24)))
_add(MaterialDef("spruce_stairs", "Spruce Stairs", "block", "Craft from spruce planks", ("axe", "crafting table"), processing="Crafting: 6 spruce planks → 4 spruce stairs.", recipe={"ingredients": {"spruce_planks": 6}, "output": 4, "station": "Crafting Table"}, substitutes=(("oak_stairs", "Oak Stairs", "Lighter alternative."),), priority=2, approx_color=(108, 77, 46)))
_add(MaterialDef("oak_stairs", "Oak Stairs", "block", "Craft from oak planks", ("axe", "crafting table"), processing="Crafting: 6 oak planks → 4 oak stairs.", recipe={"ingredients": {"oak_planks": 6}, "output": 4, "station": "Crafting Table"}, priority=2, approx_color=(156, 125, 75)))
_add(MaterialDef("dark_oak_slab", "Dark Oak Slab", "block", "Craft from dark oak planks", ("axe", "crafting table"), processing="Crafting: 3 dark oak planks → 6 dark oak slabs.", recipe={"ingredients": {"dark_oak_planks": 3}, "output": 6, "station": "Crafting Table"}, substitutes=(("spruce_slab", "Spruce Slab", "Easier wood."),), priority=2, approx_color=(68, 45, 25)))
_add(MaterialDef("dark_oak_door", "Dark Oak Door", "block", "Craft from dark oak planks", ("axe", "crafting table"), processing="Crafting: 6 dark oak planks → 3 dark oak doors.", recipe={"ingredients": {"dark_oak_planks": 6}, "output": 3, "station": "Crafting Table"}, substitutes=(("spruce_door", "Spruce Door", "Different tone."),), priority=3, approx_color=(60, 40, 24)))
_add(MaterialDef("dark_oak_trapdoor", "Dark Oak Trapdoor", "block", "Craft from dark oak planks", ("axe", "crafting table"), processing="Crafting: 6 dark oak planks → 2 dark oak trapdoors.", recipe={"ingredients": {"dark_oak_planks": 6}, "output": 2, "station": "Crafting Table"}, substitutes=(("spruce_trapdoor", "Spruce Trapdoor", "Different tone."),), priority=3, approx_color=(66, 44, 25)))
_add(MaterialDef("dark_oak_fence", "Dark Oak Fence", "block", "Craft from dark oak planks and sticks", ("axe", "crafting table"), processing="Crafting: 4 dark oak planks + 2 sticks → 3 dark oak fences.", recipe={"ingredients": {"dark_oak_planks": 4, "stick": 2}, "output": 3, "station": "Crafting Table"}, substitutes=(("spruce_fence", "Spruce Fence", "Easier wood."),), priority=3, approx_color=(64, 42, 24)))
_add(MaterialDef("torch", "Torch", "utility", "Craft from coal or charcoal and sticks", ("crafting table",), processing="Crafting: 1 coal + 1 stick → 4 torches.", recipe={"ingredients": {"coal": 1, "stick": 1}, "output": 4, "station": "Crafting Table"}, substitutes=(("lantern", "Lantern", "Brighter but costs iron."),), priority=3, approx_color=(250, 180, 80)))
_add(MaterialDef("lantern", "Lantern", "utility", "Craft from iron nuggets and a torch", ("crafting table", "furnace", "pickaxe"), processing="Crafting: 8 iron nuggets + 1 torch → 1 lantern.", recipe={"ingredients": {"iron_nugget": 8, "torch": 1}, "output": 1, "station": "Crafting Table", "note": "Requires smelting raw iron and fuel."}, substitutes=(("torch", "Torch", "Much cheaper; less light per block."),), priority=3, approx_color=(250, 170, 60)))
_add(MaterialDef("red_concrete", "Red Concrete", "block", "Craft red concrete powder from sand, gravel and red dye, then smelt it", ("shovel", "crafting table", "furnace"), processing="Crafting + smelting: 4 sand + 4 gravel + 1 red dye → 8 red concrete powder; smelt powder → concrete.", recipe=None, substitutes=(("red_wool", "Red Wool", "Different texture; craft from wool and red dye."), ("dark_oak_planks", "Dark Oak Planks", "Cheap dark accent.")), priority=3, approx_color=(142, 33, 33)))
_add(MaterialDef("red_wool", "Red Wool", "block", "Shear sheep or craft from wool and red dye", ("shears", "crafting table"), processing="Dye white wool red, or craft red wool from red dye.", recipe=None, substitutes=(("red_concrete", "Red Concrete", "Smoother accent."),), priority=4, approx_color=(160, 40, 40)))

BASE_RAW = {
    "oak_log",
    "spruce_log",
    "dark_oak_log",
    "stone",
    "cobblestone",
    "deepslate",
    "andesite",
    "sand",
    "gravel",
    "coal",
    "raw_iron",
    "nether_quartz",
    "clay_ball",
    "charcoal",
    "glass_pane",
    "spruce_stairs",
    "oak_stairs",
    "spruce_slab",
    "spruce_door",
    "spruce_trapdoor",
    "spruce_fence",
}

WOOD_OF = {
    "dark_oak_planks": "dark_oak",
    "spruce_planks": "spruce",
    "oak_planks": "oak",
    "dark_oak_stairs": "dark_oak",
    "dark_oak_slab": "dark_oak",
    "dark_oak_door": "dark_oak",
    "dark_oak_trapdoor": "dark_oak",
    "dark_oak_fence": "dark_oak",
    "spruce_stairs": "spruce",
    "oak_stairs": "oak",
}


def display_name(material_id: str) -> str:
    if material_id in CATALOG:
        return CATALOG[material_id].name
    return material_id.replace("_", " ").title()


def approx_color(material_id: str) -> tuple[int, int, int]:
    m = CATALOG.get(material_id)
    return m.approx_color if m else (128, 128, 128)


def nearest_materials(rgb: tuple[int, int, int], limit: int = 3, category: str | None = None) -> list[str]:
    def dist(c: tuple[int, int, int]) -> float:
        # Weighted perceptual-ish distance; grey blocks should not win for saturated colors.
        rmean = (c[0] + rgb[0]) / 2
        dr, dg, db = c[0] - rgb[0], c[1] - rgb[1], c[2] - rgb[2]
        return math.sqrt((2 + rmean / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rmean) / 256) * db * db)

    candidates = [
        m for m in CATALOG.values()
        if m.id not in BASE_RAW or m.id in ("oak_log", "spruce_log", "dark_oak_log", "stone")
        if category is None or m.category == category
    ]
    candidates.sort(key=lambda m: dist(m.approx_color))
    return [m.id for m in candidates[:limit]]


def palette_from_colors(colors: list[tuple[int, int, int]], text: str = "") -> list[str]:
    """Suggest a small, buildable palette from dominant reference colors + text hints."""
    chosen: list[str] = []
    for rgb in colors:
        for candidate in nearest_materials(rgb, limit=2):
            if candidate not in chosen:
                chosen.append(candidate)
                break
    blob = text.lower()
    hints: list[tuple[tuple[str, ...], list[str]]] = [
        (("japanese", "samurai", "pagoda", "torii", "zen"), ["dark_oak_planks", "dark_oak_log", "stone_bricks", "red_concrete", "dark_oak_stairs", "lantern", "glass"]),
        (("white", "quartz", "marble", "mediterranean"), ["quartz_block", "smooth_stone", "glass", "dark_oak_planks"]),
        (("stone", "castle", "fortress", "keep"), ["stone_bricks", "deepslate_bricks", "dark_oak_log", "dark_oak_planks", "lantern"]),
        (("cabin", "rustic", "cottage", "village", "shelter"), ["cobblestone", "oak_log", "oak_planks", "spruce_planks", "glass", "torch"]),
        (("modern", "minimal", "villa"), ["smooth_stone", "glass", "quartz_block", "red_concrete"]),
        (("red", "crimson", "accent"), ["red_concrete", "red_wool"]),
        (("garden", "bridge", "courtyard"), ["stone_bricks", "spruce_planks", "lantern"]),
    ]
    for keywords, materials in hints:
        if any(k in blob for k in keywords):
            # Text hints are authoritative for style; blend after image colors.
            if not chosen:
                chosen.extend(materials)
            else:
                for m in materials:
                    if len(chosen) < 7 and m not in chosen and any(m in materials for _ in [0]):
                        # Add style anchors that make the design readable.
                        if m in ("dark_oak_planks", "stone_bricks", "red_concrete", "lantern", "glass", "torch", "quartz_block", "cobblestone", "oak_planks"):
                            chosen.append(m)
            break
    # Ensure core structural materials are present and the palette fits 9 hotbar slots.
    for anchor in ("stone_bricks", "dark_oak_planks", "glass", "lantern"):
        if anchor in blob or anchor in ("stone_bricks", "dark_oak_planks") and ("house" in blob or "shelter" in blob or "castle" in blob or "build" in blob):
            if anchor not in chosen:
                chosen.append(anchor)
    if not chosen:
        chosen = ["stone_bricks", "dark_oak_planks", "dark_oak_log", "glass", "lantern", "dark_oak_stairs"]
    seen: list[str] = []
    for m in chosen:
        if m in CATALOG and m not in seen:
            seen.append(m)
    return seen[:8]


def build_recipe(material_id: str) -> Recipe | None:
    m = CATALOG.get(material_id)
    if not m or not m.recipe:
        return None
    rec = m.recipe
    ingredients = []
    for ing, qty in rec["ingredients"].items():
        ingredients.append(
            {
                "material_id": ing.replace("#planks", "any_planks"),
                "name": "Any Wood Planks" if ing == "#planks" else display_name(ing),
                "quantity": qty,
            }
        )
    return Recipe(
        station=rec.get("station", "Crafting Table"),
        ingredients=ingredients,
        output_quantity=int(rec.get("output", 1)),
        steps=rec.get("note", ""),
    )


def gather_raw_inputs(material_id: str, quantity: int, _depth: int = 0, wood_hint: str | None = None) -> dict[str, int]:
    """Flatten a crafting tree to base raw inputs. Avoids adding processed items as raw needs."""
    if quantity <= 0 or _depth > 8:
        return {}
    m = CATALOG.get(material_id)
    if m is None:
        return {material_id: quantity}
    if material_id in BASE_RAW or not m.recipe:
        return {} if material_id.startswith("#") else {material_id: quantity}
    rec = m.recipe
    output = int(rec.get("output", 1)) or 1
    crafts = math.ceil(quantity / output)
    wood = WOOD_OF.get(material_id, wood_hint or "oak")
    raw: dict[str, int] = {}
    for ing, per_craft in rec["ingredients"].items():
        ingredient = ing.replace("#planks", f"{wood}_planks") if ing == "#planks" else ing
        sub = gather_raw_inputs(ingredient, crafts * int(per_craft), _depth + 1, wood_hint=wood)
        for k, v in sub.items():
            raw[k] = raw.get(k, 0) + v
    return raw


def _finish_entry(req_id: str, material_id: str, qty: int, *, phase_id: str, intended_use: str, reserve: int = 0, source: str = "plan", role: str = "finish") -> MaterialRequirement:
    m = CATALOG.get(material_id)
    if m is None:
        m = MaterialDef(material_id, display_name(material_id))
    base = MaterialRequirement(
        id=req_id,
        material_id=material_id,
        name=m.name,
        required=qty,
        unit="items" if m.id in ("torch", "lantern", "stick", "iron_ingot", "iron_nugget") else "blocks",
        role=role,  # type: ignore[arg-type]
        category=m.category,  # type: ignore[arg-type]
        gathering_method=m.gathering_method,
        tools=list(m.tools),
        recipe=build_recipe(material_id),
        processing=m.processing,
        substitutes=[{"material_id": sid, "name": sname, "note": note} for sid, sname, note in m.substitutes],
        priority=m.priority,
        intended_use=intended_use,
        phase_id=phase_id,
        reserve=reserve,
        requires_approval=m.needs_approval,
        source=source,
    )
    return base


def build_materials(
    usage: dict[str, dict[str, Any]],
    mode: Mode,
    *,
    phase_order: list[str] | None = None,
) -> list[MaterialRequirement]:
    """Build finish lines plus (Survival only) raw input lines from a usage map."""
    finish: list[MaterialRequirement] = []
    for material_id, info in usage.items():
        qty = int(info.get("quantity", 0))
        if qty <= 0:
            continue
        extra = int(info.get("reserve", 0))
        req = _finish_entry(
            new_id("mat"),
            material_id,
            qty + extra,
            phase_id=info.get("phase_id", ""),
            intended_use=info.get("intended_use", ""),
            reserve=extra,
            source=info.get("source", "plan"),
        )
        finish.append(req)
    # Stable ordering by first construction phase, then priority.
    order = {pid: i for i, pid in enumerate(phase_order or [])}
    finish.sort(key=lambda r: (order.get(r.phase_id, 99), r.priority, r.name))
    materials = list(finish)
    if mode == "survival":
        materials.extend(_derive_inputs(finish))
    recompute_materials(materials)
    return materials


def _derive_inputs(finish: list[MaterialRequirement]) -> list[MaterialRequirement]:
    inputs: list[MaterialRequirement] = []
    for req in finish:
        if req.role != "finish":
            continue
        wood = WOOD_OF.get(req.material_id)
        raw = gather_raw_inputs(req.material_id, req.required, wood_hint=wood)
        for raw_id, qty in sorted(raw.items(), key=lambda kv: (CATALOG.get(kv[0], MaterialDef(kv[0], kv[0])).priority, kv[0])):
            if qty <= 0:
                continue
            md = CATALOG.get(raw_id) or MaterialDef(raw_id, display_name(raw_id), "raw")
            # Raw input lines are estimates; tools/method come from the raw material.
            entry = _finish_entry(
                new_id("inp"),
                raw_id,
                qty,
                phase_id=req.phase_id,
                intended_use=f"Crafting input for {req.required}× {req.name} ({req.intended_use})",
                source="recipe-calculation",
            )
            entry.role = "input"
            entry.category = md.category if md.category in ("raw", "processed", "block", "utility", "lighting") else "raw"  # type: ignore[assignment]
            entry.derived_for = req.id
            entry.gathering_method = md.gathering_method
            entry.tools = list(md.tools)
            entry.processing = md.processing or "Used as a crafting/smelting input."
            entry.recipe = build_recipe(raw_id)
            entry.substitutes = [{"material_id": sid, "name": sname, "note": note} for sid, sname, note in md.substitutes]
            entry.requires_approval = md.needs_approval
            inputs.append(entry)
    return inputs


def rebuild_materials_inputs(materials: list[MaterialRequirement], mode: Mode) -> list[MaterialRequirement]:
    """Recompute raw input lines after finish quantities or substitutes changed."""
    finish = [m for m in materials if m.role == "finish"]
    for m in finish:
        m.role = "finish"
    ordered = sorted(finish, key=lambda m: (m.priority, m.name))
    rebuilt = ordered + (_derive_inputs(ordered) if mode == "survival" else [])
    recompute_materials(rebuilt)
    return rebuilt


def _basis(m: MaterialRequirement) -> int:
    confirmed = max(m.visually_confirmed or 0, m.user_confirmed or 0)
    return min(m.required, confirmed)


def _estimate(m: MaterialRequirement) -> int | None:
    # Estimates are shown separately and never subtracted from confirmed stock.
    return m.estimated_quantity


def recompute_materials(materials: list[MaterialRequirement]) -> None:
    inputs_by_parent: dict[str, list[MaterialRequirement]] = {}
    for m in materials:
        if m.role == "input" and m.derived_for:
            inputs_by_parent.setdefault(m.derived_for, []).append(m)
    for m in materials:
        basis = _basis(m)
        m.confirmed_quantity = basis
        m.remaining = max(0, m.required - basis)
        if m.visually_confirmed is not None:
            m.freshness = "visual"
        elif m.user_confirmed is not None:
            m.freshness = "user"
        elif m.estimated_quantity is not None:
            m.freshness = "estimated"
        else:
            m.freshness = "estimate"
        if m.blocked_reason:
            m.status = "Blocked"
        elif m.pending_substitute:
            m.status = "Substitute proposed"
        elif m.remaining == 0:
            m.status = "Ready"
        elif m.requires_approval:
            m.status = "Requires approval"
        elif m.confirmed_quantity > 0:
            m.status = "Partially collected"
        elif m.role == "finish" and m.recipe:
            ins = inputs_by_parent.get(m.id, [])
            if ins and all(i.remaining == 0 and i.blocked_reason is None for i in ins):
                m.status = "Processing"
            else:
                m.status = "Needed"
        else:
            m.status = "Needed"


def recompute_plan_materials(materials: list[MaterialRequirement], mode: Mode) -> bool:
    """Recalculate statuses/readiness. Returns True when every finish line is Ready."""
    recompute_materials(materials)
    finish = [m for m in materials if m.role == "finish"]
    return bool(finish) and all(m.remaining == 0 and m.status == "Ready" for m in finish)


def apply_substitute(materials: list[MaterialRequirement], requirement_id: str, substitute_id: str, substitute_name: str, mode: Mode) -> list[MaterialRequirement]:
    target = next((m for m in materials if m.id == requirement_id), None)
    if target is None:
        raise KeyError(requirement_id)
    if target.role != "finish":
        raise ValueError("Only finish materials can be substituted")
    md = CATALOG.get(substitute_id) or MaterialDef(substitute_id, substitute_name)
    target.material_id = md.id
    target.name = substitute_name or md.name
    target.category = md.category if md.category in ("block", "processed", "raw", "utility", "lighting") else "block"  # type: ignore[assignment]
    target.gathering_method = md.gathering_method
    target.tools = list(md.tools)
    target.recipe = build_recipe(md.id)
    target.processing = md.processing
    target.substitutes = [{"material_id": sid, "name": sname, "note": note} for sid, sname, note in md.substitutes]
    target.requires_approval = md.needs_approval
    target.priority = md.priority
    target.visually_confirmed = None
    target.user_confirmed = None
    target.estimated_quantity = None
    target.pending_substitute = None
    target.blocked_reason = None
    target.freshness = "estimate"
    target.source = "substitute"
    return rebuild_materials_inputs(materials, mode)


def generate_gathering_plan(materials: list[MaterialRequirement]) -> list[dict[str, Any]]:
    """Ordered checklist for materials still missing. Raw inputs and processed crafts are listed separately."""
    pending = [m for m in materials if m.remaining > 0 and not m.pending_substitute]
    pending.sort(key=lambda m: (m.priority, 0 if m.role == "input" else 1, m.name))
    plan: list[dict[str, Any]] = []
    for index, m in enumerate(pending, start=1):
        if m.role == "finish" and m.recipe:
            action = (
                f"Gather the ingredients, then craft {m.name}. "
                f"{m.processing or ''} Enter the finished quantity after crafting."
            ).strip()
        elif m.role == "input":
            action = f"Gather/craft {m.name} as an input. {m.processing or m.gathering_method}".strip()
        else:
            action = f"Gather {m.name}: {m.gathering_method}"
        plan.append(
            {
                "order": index,
                "requirement_id": m.id,
                "material_id": m.material_id,
                "name": m.name,
                "role": m.role,
                "remaining": m.remaining,
                "status": m.status,
                "gathering_method": m.gathering_method,
                "tools": m.tools,
                "processing": m.processing,
                "action": action,
                "priority": m.priority,
                "requires_approval": m.requires_approval,
                "derived_for": m.derived_for,
                "intended_use": m.intended_use,
            }
        )
    return plan


def substitute_options(material_id: str) -> list[dict[str, str]]:
    m = CATALOG.get(material_id)
    if not m:
        return []
    options = [{"material_id": sid, "name": sname, "note": note} for sid, sname, note in m.substitutes]
    # Recommend low-cost alternatives when a material is expensive or restricted.
    if material_id == "lantern":
        options.insert(0, {"material_id": "torch", "name": "Torch", "note": "Cheapest lighting; 4 torches per coal + stick."})
    return options
