"""Event-driven, deduplicated design suggestions. Suggestions never execute actions."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from typing import Any

from . import planner
from .models import Plan, PlanRevision, Suggestion
from .providers.base import ProviderError
from .util import new_id, now_iso, redact, slug

DEFAULT_GENERAL = {
    "suggestion_interval_seconds": 300,
    "personality": "friendly_builder",
    "conversation_mode": "building_companion",
    "spoken_length": "normal",
}


class SuggestionError(Exception):
    def __init__(self, message: str, *, status: int = 409, code: str = "suggestion_error"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


class SuggestionService:
    def __init__(self, db, hub, providers, engine=None):
        self.db = db
        self.hub = hub
        self.providers = providers
        self.engine = engine
        self._lock = threading.RLock()
        self._last: dict[str, dict[str, Any]] = {}

    def _general(self) -> dict[str, Any]:
        return {**DEFAULT_GENERAL, **(self.db.get_setting("general_settings", {}) or {})}

    def _job_active(self, project_id: str) -> bool:
        for job in self.db.list_jobs(project_id, limit=10):
            if job["status"] in ("running", "waiting_approval", "paused"):
                return True
        return False

    def _fingerprint(self, project_id: str, plan: Plan) -> str:
        job = next((j for j in self.db.list_jobs(project_id, limit=5) if j["status"] in ("running", "waiting_approval", "paused", "completed")), None)
        statuses = [(s.get("dedupe_key"), s.get("status")) for s in self.db.list_suggestions(project_id, limit=200)]
        settings = self.providers.settings() if self.providers else {}
        payload = {
            "plan": plan.id,
            "version": plan.version,
            "mode": plan.mode,
            "steps": [(s.id, s.status, s.completed_iterations) for s in plan.steps if s.action is not None],
            "materials": [(m.id, m.remaining, m.status) for m in plan.materials if m.role == "finish"],
            "ready": plan.materials_ready,
            "job": (job["id"], job["status"], job.get("verified_actions")) if job else None,
            "provider": (settings.get("active_provider"), settings.get("freebuff_model"), settings.get("ollama_model"), settings.get("openai_model")),
            "suggestion_statuses": statuses,
            "protected": self.db.get_project(project_id).get("protected_structures", "") if self.db.get_project(project_id) else "",
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:20]

    def _rule_candidates(self, project: dict[str, Any], plan: Plan) -> list[dict[str, Any]]:
        mats = [e.minecraft_id.replace("minecraft:", "") for e in plan.palette]
        names = " ".join(mats)
        revision_blob = " ".join(r.instruction.lower() + " " + r.summary.lower() for r in plan.revisions)
        candidates: list[dict[str, Any]] = []
        if plan.mode == "survival":
            pending = [m for m in plan.materials if m.role == "finish" and m.remaining > 0]
            if pending and not all(x in revision_blob for x in ("cheaper palette applied",)):
                cheap_possible = any(m in names for m in ("lantern", "dark_oak_planks", "dark_oak_log", "stone_bricks", "quartz_block", "red_concrete"))
                if cheap_possible:
                    candidates.append(
                        {
                            "title": "Lower the Survival material cost",
                            "category": "materials",
                            "what": "Swap expensive palette blocks for cheaper catalog equivalents (for example lanterns → torches, dark oak → spruce, stone bricks → cobblestone).",
                            "why": f"{len(pending)} finish material line(s) are still missing. Cheaper substitutes reduce gathering and crafting effort.",
                            "expected_visual": "The silhouette stays the same; wood tones get lighter and lighting is less ornate.",
                            "material_impact": "The bill of materials, recipes and raw inputs are recalculated after you accept. Confirmed counts reset only for substituted items.",
                            "approval_required": True,
                            "plan_can_proceed": True,
                            "apply_instruction": "make the build cheaper in Survival mode",
                        }
                    )
        if "lantern" not in names and "torch" not in names:
            candidates.append(
                {
                    "title": "Add lantern lighting at the entrance",
                    "category": "lighting",
                    "what": "Add lanterns to the palette as exterior lighting for the entrance and corners.",
                    "why": "Well-lit entrances are easier to inspect in screenshots and safer in Survival at night.",
                    "expected_visual": "Warm light points at the entrance and roof corners; a more finished facade.",
                    "material_impact": "Adds lanterns (iron and torches). The Survival BOM shows the raw inputs; Creative needs no gathering.",
                    "approval_required": True,
                    "plan_can_proceed": True,
                    "apply_instruction": "add lantern lighting",
                }
            )
        if not any(x in names for x in ("red_concrete", "red_wool")) and plan.mode == "creative":
            candidates.append(
                {
                    "title": "Add restrained red accents",
                    "category": "design",
                    "what": "Add red concrete as an accent color for roof edges or entrance trim.",
                    "why": "A small accent separates the roof and entrance from the timber and stone masses.",
                    "expected_visual": "A red line at the roof edge or doorway that balances the dark palette.",
                    "material_impact": "Adds one palette type and accent blocks; quantities are recalculated by the planner.",
                    "approval_required": True,
                    "plan_can_proceed": True,
                    "apply_instruction": "add red accents",
                }
            )
        if not (project.get("protected_structures") or "").strip():
            candidates.append(
                {
                    "title": "Name the protected structures before starting",
                    "category": "safety",
                    "what": "Write down which nearby builds, chests, farms and paths must not be touched, and confirm the worksite footprint.",
                    "why": "The controller blocks every removal without approval, but a clear protected list makes the approved scope explicit.",
                    "expected_visual": "No visual change. The worksite confirmation becomes more specific.",
                    "material_impact": "None.",
                    "approval_required": False,
                    "plan_can_proceed": True,
                    "apply_instruction": None,
                }
            )
        if not candidates:
            candidates.append(
                {
                    "title": "Pause for an inspection angle after the roof",
                    "category": "inspection",
                    "what": "When the roof phase completes, capture a fresh inspection screenshot before lighting and windows.",
                    "why": "The roof silhouette and overhang are easier to judge before decorative details hide alignment problems.",
                    "expected_visual": "No immediate change; it adds a deliberate visual check point.",
                    "material_impact": "None.",
                    "approval_required": False,
                    "plan_can_proceed": True,
                    "apply_instruction": None,
                }
            )
        return candidates[:3]

    def _provider_candidates(self, project: dict[str, Any], plan: Plan) -> list[dict[str, Any]]:
        settings = self.providers.settings()
        provider = self.providers.get_provider(settings)
        if provider.name == "mock":
            return []
        job = next(iter(self.db.list_jobs(project["id"], limit=3)), None)
        context = {
            "project": {"name": project["name"], "mode": project["mode"], "protected": project.get("protected_structures", "")},
            "plan": {
                "title": plan.title,
                "version": plan.version,
                "interpretation": plan.design_interpretation[:900],
                "dimensions": plan.dimensions.model_dump(),
                "palette": [e.model_dump() for e in plan.palette],
                "roof": plan.roof,
                "phases": [{"title": p.title, "status": p.status} for p in plan.phases],
                "missing_materials": [
                    {"name": m.name, "remaining": m.remaining, "role": m.role} for m in plan.materials if m.remaining > 0
                ][:16],
                "uncertainties": plan.uncertainties[:6],
            },
            "latest_job": {"status": job["status"], "verified_actions": job.get("verified_actions", 0), "last_verified": job.get("last_verified_action", "")} if job else None,
        }
        system = (
            "You are a pragmatic Minecraft building companion reviewing a reviewed plan. "
            "Return ONLY JSON: {\"suggestions\": [{\"title\": string, \"what\": string, \"why\": string, "
            "\"expected_visual\": string, \"material_impact\": string, \"approval_required\": boolean, "
            "\"plan_can_proceed\": boolean, \"category\": one of design|lighting|materials|inspection|safety, "
            "\"apply_instruction\": string or null}]}. Give at most 3 high-value suggestions. "
            "apply_instruction must be a short imperative that one of these deterministic planners can apply: "
            "'make the roof taller', 'make the roof shorter', 'make it bigger', 'make it smaller', "
            "'make the build cheaper in Survival mode', 'add red accents', 'add lantern lighting', 'add more windows'. "
            "Use null if the suggestion is advisory. Never suggest commands, cheats, mods, RCON, schematic pasting, "
            "server changes, removing existing buildings, or anything outside normal visible player controls. "
            "Be honest about uncertainty and never invent exact observations."
        )
        images = None
        latest = self.db.latest_screenshot(project["id"])
        if latest and provider.supports_vision and (not provider.is_external or settings.get("allow_external_images")):
            try:
                from .imaging import prepare_for_model

                full = self.db.get_screenshot(latest["id"])
                with open(full["path"], "rb") as fh:
                    images = [prepare_for_model(fh.read())]
            except Exception:
                images = None
        try:
            data, _result = self.providers.complete_json(
                [{"role": "user", "content": "Project state JSON:\n" + json.dumps(context)[:8000] + "\nReview this plan and return suggestions."}],
                system=system,
                images=images,
                max_tokens=900,
            )
        except ProviderError as exc:
            self.hub.log(
                f"Suggestion review failed with {provider.label}: {exc}",
                level="warn",
                category="suggestion",
                project_id=project["id"],
                data={"provider": provider.name, "error_code": exc.code},
            )
            return []
        raw = data.get("suggestions")
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw[:3]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()[:140]
            what = str(item.get("what") or "").strip()[:800]
            if not title or not what:
                continue
            instr = item.get("apply_instruction")
            if not isinstance(instr, str) or not instr.strip():
                instr = None
            else:
                instr = instr.strip()[:300]
            category = str(item.get("category") or "design").lower()
            if category not in ("design", "lighting", "materials", "inspection", "safety"):
                category = "design"
            out.append(
                {
                    "title": title,
                    "what": what,
                    "why": str(item.get("why") or "").strip()[:800],
                    "expected_visual": str(item.get("expected_visual") or "").strip()[:800],
                    "material_impact": str(item.get("material_impact") or "").strip()[:400],
                    "approval_required": bool(item.get("approval_required", True)),
                    "plan_can_proceed": bool(item.get("plan_can_proceed", True)),
                    "category": category,
                    "apply_instruction": instr,
                }
            )
        return out

    def evaluate(self, project_id: str, trigger: str = "manual", *, force: bool = False) -> dict[str, Any]:
        with self._lock:
            project = self.db.get_project(project_id)
            if not project:
                raise SuggestionError("Project not found", status=404, code="not_found")
            plan_dict = self.db.get_project_plan(project_id)
            if not plan_dict:
                return {"suggestions": [], "evaluated": False, "note": "Generate a plan before asking for suggestions."}
            plan = Plan.model_validate(plan_dict)
            general = self._general()
            interval = int(general.get("suggestion_interval_seconds", 300) or 0)
            auto = trigger in ("phase_complete", "placement_batch", "job_complete", "auto")
            if auto and interval == 0:
                return {"suggestions": self.db.list_suggestions(project_id), "evaluated": False, "note": "Automatic suggestion interval is off (0)."}
            fp = self._fingerprint(project_id, plan)
            last = self._last.get(project_id)
            now = time.monotonic()
            if last and last.get("fingerprint") == fp and not (force and last.get("manual_force_pending")):
                return {
                    "suggestions": self.db.list_suggestions(project_id),
                    "evaluated": False,
                    "note": "Nothing changed since the last review. Existing suggestions were reused; no provider call was made.",
                }
            if auto and last and (now - last.get("monotonic", 0.0)) < interval:
                return {"suggestions": self.db.list_suggestions(project_id), "evaluated": False, "note": "Suggestion cooldown is active."}
            # Evaluate.
            provider_id = self.providers.settings().get("active_provider", "mock") if self.providers else "mock"
            try:
                if provider_id == "mock":
                    candidates = self._rule_candidates(project, plan)
                    source_label = "local rules"
                else:
                    candidates = self._provider_candidates(project, plan)
                    provider = self.providers.get_provider()
                    source_label = f"{provider.label} ({provider.model})"
            except ProviderError as exc:
                self._last[project_id] = {"fingerprint": fp, "monotonic": now}
                self.hub.log(f"Suggestion provider unavailable: {exc}", level="warn", category="suggestion", project_id=project_id)
                return {"suggestions": self.db.list_suggestions(project_id), "evaluated": False, "note": f"Provider unavailable: {exc}"}
            existing = {s.get("dedupe_key") for s in self.db.list_suggestions(project_id, limit=200)}
            new_items: list[Suggestion] = []
            timestamp = now_iso()
            for cand in candidates:
                title = str(cand.get("title") or "").strip()[:140]
                if not title:
                    continue
                category = str(cand.get("category") or "design")
                key = f"{slug(title)}_{category}@{plan.id}@{plan.version}"
                if key in existing:
                    continue
                instr = cand.get("apply_instruction")
                steps = [{"kind": "revise", "instruction": instr}] if isinstance(instr, str) and instr.strip() else []
                s = Suggestion(
                    id=new_id("sug"),
                    project_id=project_id,
                    dedupe_key=key,
                    status="new",
                    title=title,
                    what=str(cand.get("what") or "")[:800],
                    why=str(cand.get("why") or "")[:800],
                    expected_visual=str(cand.get("expected_visual") or "")[:800],
                    material_impact=str(cand.get("material_impact") or "")[:400],
                    approval_required=bool(cand.get("approval_required", True)),
                    plan_can_proceed=bool(cand.get("plan_can_proceed", True)),
                    category=category,
                    phase_id=None,
                    proposed_steps=steps,
                    created_at=timestamp,
                    updated_at=timestamp,
                )
                self.db.save_suggestion(s.model_dump())
                new_items.append(s)
            self._last[project_id] = {"fingerprint": fp, "monotonic": now, "manual_force_pending": False, "source": source_label}
            if new_items:
                self.hub.log(
                    f"AI suggestion review ({trigger}, {source_label}): {len(new_items)} new suggestion(s).",
                    level="info",
                    category="suggestion",
                    project_id=project_id,
                    data={"trigger": trigger, "source": source_label, "count": len(new_items), "titles": [s.title for s in new_items]},
                )
                self.hub.log(
                    f"Latest suggestion: {new_items[0].title} — {new_items[0].what}",
                    level="info",
                    category="suggestion",
                    project_id=project_id,
                    data={"suggestion_id": new_items[0].id, "speak": True},
                )
                self.hub.publish("suggestions", {"project_id": project_id, "count": len(new_items)})
            return {
                "suggestions": self.db.list_suggestions(project_id),
                "evaluated": True,
                "new_count": len(new_items),
                "note": "Review complete." if new_items else "Review complete; no new non-duplicate suggestions.",
                "source": source_label,
            }

    # ---- decisions ---------------------------------------------------------
    def _mark(self, suggestion: Suggestion, status: str) -> Suggestion:
        suggestion.status = status  # type: ignore[assignment]
        suggestion.updated_at = now_iso()
        self.db.save_suggestion(suggestion.model_dump())
        return suggestion

    def _require(self, suggestion_id: str) -> Suggestion:
        raw = self.db.get_suggestion(suggestion_id)
        if not raw:
            raise SuggestionError("Suggestion not found", status=404, code="not_found")
        return Suggestion.model_validate(raw)

    def reject(self, suggestion_id: str) -> dict[str, Any]:
        s = self._require(suggestion_id)
        if s.status != "new":
            raise SuggestionError("This suggestion has already been handled.", status=409, code="already_handled")
        self._mark(s, "rejected")
        self.hub.log(f"Suggestion rejected: {s.title}", level="info", category="suggestion", project_id=s.project_id, data={"suggestion_id": s.id})
        self.hub.publish("suggestions", {"project_id": s.project_id, "count": 1})
        return s.model_dump()

    def edit(self, suggestion_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        s = self._require(suggestion_id)
        if s.status != "new":
            raise SuggestionError("Only new suggestions can be edited.", status=409, code="already_handled")
        for field in ("title", "what", "why", "expected_visual", "material_impact"):
            if patch.get(field) is not None:
                setattr(s, field, str(patch[field])[:800])
        s.edited = True
        s.updated_at = now_iso()
        self.db.save_suggestion(s.model_dump())
        self.hub.log(f"Suggestion edited: {s.title}", level="info", category="suggestion", project_id=s.project_id, data={"suggestion_id": s.id})
        self.hub.publish("suggestions", {"project_id": s.project_id, "count": 1})
        return s.model_dump()

    def accept(self, suggestion_id: str) -> dict[str, Any]:
        s = self._require(suggestion_id)
        if s.status != "new":
            raise SuggestionError("This suggestion has already been handled.", status=409, code="already_handled")
        project = self.db.get_project(s.project_id)
        plan_dict = self.db.get_project_plan(s.project_id)
        if not project or not plan_dict:
            raise SuggestionError("Project plan not found.", status=404, code="not_found")
        if self._job_active(s.project_id):
            raise SuggestionError("Pause or stop the active job before accepting a design change.", status=409, code="job_active")
        plan = Plan.model_validate(plan_dict)
        instruction = next((p.get("instruction") for p in s.proposed_steps if p.get("kind") == "revise" and p.get("instruction")), None)
        if instruction:
            version = self.db.next_blueprint_version(s.project_id)
            bp_out: dict = {}
            revised = planner.revise_plan(plan, str(instruction), provider_label=f"accepted suggestion: {s.title}", blueprint_out=bp_out, blueprint_version=version)
            if bp_out:
                bp_out["project_id"] = s.project_id
                bp_out["source_plan_id"] = revised.id
                self.db.save_blueprint(bp_out)
            revised.revisions[-1].summary = f"Accepted suggestion '{s.title}': " + revised.revisions[-1].summary
        else:
            revised = plan.model_copy(deep=True)
            revised.uncertainties.append(f"Accepted suggestion: {s.title} — {s.what}")
            revised.revisions.append(
                PlanRevision(
                    id=new_id("rev"),
                    source=f"accepted suggestion: {s.title}",
                    instruction=s.what,
                    summary=f"Advisory note added to the plan: {s.title}",
                    created_at=now_iso(),
                )
            )
            revised.version += 1
            planner.unapprove_plan(revised)
            planner.refresh_gathering_plan(revised)
        self.db.save_plan(revised.model_dump())
        self._mark(s, "accepted")
        self.hub.log(
            f"Suggestion accepted: {s.title}. Plan revised to v{revised.version}; re-approval required before automation."
            + (" Survival materials were recalculated." if revised.mode == "survival" else ""),
            level="success",
            category="suggestion",
            project_id=s.project_id,
            data={"suggestion_id": s.id, "instruction": instruction, "applied": bool(instruction), "plan_version": revised.version},
        )
        self.hub.publish("plan", {"project_id": s.project_id, "plan_id": revised.id, "version": revised.version, "reason": "suggestion_accepted"})
        self.hub.publish("suggestions", {"project_id": s.project_id, "count": 1})
        self.hub.publish("project", {"project_id": s.project_id})
        return {"suggestion": s.model_dump(), "plan": revised.model_dump(), "applied_instruction": instruction}

    def ask_why(self, suggestion_id: str, question: str = "Why do you suggest this?") -> dict[str, Any]:
        s = self._require(suggestion_id)
        provider_label = "local rules"
        answer = ""
        provider_error = None
        if self.providers:
            try:
                provider = self.providers.get_provider()
                provider_label = f"{provider.label} ({provider.model})"
                if provider.name == "mock":
                    raise ProviderError("mock uses local explanation")
                result = self.providers.complete(
                    [
                        {"role": "user", "content": (
                            f"The user asks about this suggestion for their Minecraft project.\n"
                            f"Suggestion: {s.title}\nWhat: {s.what}\nWhy: {s.why}\nExpected visual: {s.expected_visual}\n"
                            f"Material impact: {s.material_impact}\nApproval required: {s.approval_required}. Plan can proceed without it: {s.plan_can_proceed}.\n"
                            f"User question: {question}\nAnswer in 2–4 short sentences. Do not claim the change is applied."
                        )}
                    ],
                    system="You are a concise, honest Minecraft building companion. Do not suggest cheats, commands, mods or hidden integrations.",
                    max_tokens=240,
                    temperature=0.3,
                )
                answer = result.text.strip()
            except ProviderError as exc:
                provider_error = str(exc)[:160]
                if "mock uses local explanation" not in provider_error:
                    self.hub.log(f"Ask Why provider error: {provider_error}", level="warn", category="suggestion", project_id=s.project_id)
                provider_label = "local explanation (provider unavailable)" if "mock uses local explanation" not in provider_error else "local rules"
        if not answer:
            answer = (
                f"{s.why or 'It should make the design clearer and easier to build.'} "
                f"Expected visual result: {s.expected_visual or 'not specified'}. "
                f"Material impact: {s.material_impact or 'none stated'}. "
                + ("This needs your approval and a plan re-approval before anything runs. " if s.approval_required else "No approval is needed for this advisory note. ")
                + ("The current plan can proceed without it." if s.plan_can_proceed else "The current plan should not proceed without a decision.")
            )
        message = self.db.add_chat(
            s.project_id,
            "assistant",
            answer,
            {"intent": "suggestion_why", "suggestion_id": s.id, "provider": provider_label, "source": "text", "speak_priority": "normal"},
        )
        self.hub.publish("chat", {"project_id": s.project_id, "message": message})
        self.hub.publish("suggestions", {"project_id": s.project_id, "count": 1})
        return {"answer": answer, "provider": provider_label, "provider_error": provider_error, "message": message}
