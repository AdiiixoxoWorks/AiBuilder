"""Project-aware chat and voice-command handling. Chat can never bypass the approval gates."""
from __future__ import annotations

import re
from typing import Any, Callable

from . import planner
from .engine import ConfirmationRequired, EngineError
from .models import Plan, PlanRevision
from .providers.base import ProviderError
from .util import new_id, now_iso, redact

LOW_VOICE_CONFIDENCE = 0.6

PROTECTION_RE = re.compile(r"(don'?t|do not|never)\s+(touch|modify|change|remove|damage|alter)|protected structure", re.I)
REVISION_RE = re.compile(
    r"\b(make|add|change|increase|decrease|raise|lower|remove|use|more|smaller|bigger|taller|shorter|cheaper|cheap)\b.*"
    r"\b(roof|house|build|palette|red|accent|lantern|window|glass|garden|courtyard|bridge|storage|interior|materials?|it|plan|design)\b",
    re.I,
)
APPROVAL_WORDS = re.compile(r"^\s*(yes|yeah|yep|approve|approved|go ahead|do it|confirm|ok|okay)\b", re.I)


class ChatService:
    def __init__(self, db, hub, providers, engine, suggestions=None, generate_plan_callback: Callable[[str], dict[str, Any]] | None = None):
        self.db = db
        self.hub = hub
        self.providers = providers
        self.engine = engine
        self.suggestions = suggestions
        self.generate_plan_callback = generate_plan_callback

    # ---- helpers -----------------------------------------------------------
    def _general(self) -> dict[str, Any]:
        return {
            "personality": "friendly_builder",
            "conversation_mode": "building_companion",
            "spoken_length": "normal",
            **(self.db.get_setting("general_settings", {}) or {}),
        }

    def _provider_line(self) -> tuple[str, str, bool]:
        if not self.providers:
            return "Mock (local rules)", "mock-builder-rules-v1", False
        try:
            p = self.providers.get_provider()
            return p.label, p.model, p.name != "mock"
        except ProviderError as exc:
            return "Not configured", "", True

    def _has_blocking_job(self, project_id: str) -> bool:
        return any(j["status"] in ("running", "waiting_approval", "paused") for j in self.db.list_jobs(project_id, limit=10))

    def _add(self, project_id: str, role: str, content: str, meta: dict[str, Any]) -> dict[str, Any]:
        msg = self.db.add_chat(project_id, role, content, meta)
        self.hub.publish("chat", {"project_id": project_id, "message": msg})
        return msg

    def _reply(self, project_id: str, text: str, *, intent: str, source: str, extra: dict[str, Any] | None = None, level: str = "info") -> dict[str, Any]:
        label, model, _external = self._provider_line()
        meta = {
            "intent": intent,
            "source": source,
            "provider": label,
            "model": model,
            "speak_priority": "normal",
            **(extra or {}),
        }
        assistant = self._add(project_id, "assistant", text, meta)
        self.hub.log(
            f"Assistant ({intent}): {text[:500]}",
            level=level,
            category="voice" if source == "voice" else "chat",
            project_id=project_id,
            data={"message_id": assistant["id"], "intent": intent, "provider": meta.get("provider"), "source": source, "speak_priority": meta.get("speak_priority")},
        )
        return assistant

    def _context_summary(self, project: dict[str, Any], plan: Plan | None, job: dict[str, Any] | None) -> str:
        parts = [f"Project '{project['name']}' in {project['mode']} mode."]
        if plan:
            total = len([s for s in plan.steps if s.action is not None])
            done = len([s for s in plan.steps if s.action is not None and s.status == "completed"])
            pending_approval = self.db.list_approvals(project_id=project["id"], status="pending")
            pending_mats = [m.name for m in plan.materials if m.remaining > 0]
            parts.extend(
                [
                    f"Plan: '{plan.title}' v{plan.version}, status {plan.status}, {done}/{total} executable steps completed ({plan.dimensions.width}×{plan.dimensions.depth}, height {plan.dimensions.height}).",
                    f"Palette: {', '.join(e.material for e in plan.palette)}.",
                    f"Missing materials: {', '.join(pending_mats[:10]) if pending_mats else ('none' if plan.mode == 'survival' else 'not applicable in Creative')}.",
                    f"Materials marked ready: {plan.materials_ready}. Pending approvals: {len(pending_approval)}.",
                ]
            )
        else:
            parts.append("No plan exists yet.")
        if job:
            parts.append(
                f"Latest job {job['status']}, {job.get('verified_actions', 0)} verified actions in this run, last verified: {job.get('last_verified_action') or 'none'}."
            )
        parts.append(f"Controller: {self.engine.state}, owner {self.engine.owner}.")
        return " ".join(parts)

    # ---- revision / protection --------------------------------------------
    def _revise(self, project: dict[str, Any], message: str, source: str) -> dict[str, Any] | None:
        plan_dict = self.db.get_project_plan(project["id"])
        if not plan_dict:
            return None
        if self._has_blocking_job(project["id"]):
            return self._reply(
                project["id"],
                "A job is active or paused. Stop it first before changing the plan. I did not modify the plan.",
                intent="plan_revision_blocked",
                source=source,
            )
        plan = Plan.model_validate(plan_dict)
        was_approved = plan.status == "approved"
        label, _model, _ = self._provider_line()
        version = self.db.next_blueprint_version(project["id"])
        bp_out: dict = {}
        revised = planner.revise_plan(plan, message, provider_label=label, blueprint_out=bp_out, blueprint_version=version)
        if bp_out:
            bp_out["project_id"] = project["id"]
            bp_out["source_plan_id"] = revised.id
            self.db.save_blueprint(bp_out)
        self.db.save_plan(revised.model_dump())
        summary = revised.revisions[-1].summary
        self.hub.log(
            f"Plan revised by {source} instruction: '{message[:200]}'. Plan v{revised.version} is now draft; re-approval required."
            + (f" Summary: {summary}" if summary else ""),
            level="success",
            category="plan",
            project_id=project["id"],
            data={"plan_id": revised.id, "version": revised.version, "was_approved": was_approved, "instruction": message[:300]},
        )
        self.hub.publish("plan", {"project_id": project["id"], "plan_id": revised.id, "version": revised.version, "reason": "revised_via_chat"})
        self.hub.publish("project", {"project_id": project["id"]})
        text = (
            f"Plan updated to v{revised.version}: {summary} "
            + ("The earlier approval is no longer valid. Review and approve the revised plan before starting. " if was_approved else "Review and approve the revised plan before starting. ")
            + ("Survival materials were recalculated. " if revised.mode == "survival" else "")
            + "No game input was sent."
        )
        return self._reply(project["id"], text, intent="plan_revision", source=source, extra={"plan_version": revised.version, "plan_id": revised.id})

    def _record_protection(self, project: dict[str, Any], message: str, source: str) -> dict[str, Any]:
        if self._has_blocking_job(project["id"]):
            return self._reply(project["id"], "A job is active or paused. Stop it before changing protected-structure rules. I did not change anything.", intent="protection_blocked", source=source)
        protected = (project.get("protected_structures") or "").strip()
        combined = (protected + " " + message.strip()).strip()[:1000]
        self.db.update_project(project["id"], {"protected_structures": combined})
        plan_dict = self.db.get_project_plan(project["id"])
        if plan_dict:
            plan = Plan.model_validate(plan_dict)
            plan.safety_considerations.insert(0, f"User protection instruction: {message.strip()[:400]}")
            plan.revisions.append(
                PlanRevision(
                    id=new_id("rev"),
                    source=f"{source} instruction",
                    instruction=message.strip()[:600],
                    summary="Protected-structure instruction recorded; approval reset for review.",
                    created_at=now_iso(),
                )
            )
            plan.version += 1
            planner.unapprove_plan(plan)
            plan.updated_at = now_iso()
            self.db.save_plan(plan.model_dump())
            self.hub.publish("plan", {"project_id": project["id"], "plan_id": plan.id, "version": plan.version, "reason": "protection_updated"})
        self.hub.log(f"Protection instruction recorded for project '{project['name']}': {message[:250]}", level="info", category="plan", project_id=project["id"])
        self.hub.publish("project", {"project_id": project["id"]})
        return self._reply(
            project["id"],
            "Recorded in the project's protected structures and added to the plan safety notes. Removal still needs approval for each action. "
            + ("The plan is now draft again; review and approve it before starting." if plan_dict else ""),
            intent="protection_recorded",
            source=source,
        )

    # ---- command handlers --------------------------------------------------
    def _materials_text(self, plan: Plan) -> str:
        if plan.mode == "creative":
            return (
                f"Creative mode needs no gathering. The palette has {len(plan.palette)} block types and the plan estimates "
                f"{sum(m.required for m in plan.materials if m.role == 'finish')} blocks including any reserve. "
                "Use the Materials tab to see the full list; quantities are estimates, not observations."
            )
        pending = [m for m in plan.materials if m.remaining > 0]
        if not pending:
            return "Every bill-of-materials line is marked Ready. Review the readiness report and press Ready to Build if you have not already."
        finish = [m for m in pending if m.role == "finish"]
        raw = [m for m in pending if m.role == "input"]
        lines = []
        if finish:
            lines.append("Still needed (finish): " + ", ".join(f"{m.name} ×{m.remaining}" for m in finish[:10]) + ("…" if len(finish) > 10 else "") + ".")
        if raw:
            lines.append("Still needed (gathering/crafting inputs): " + ", ".join(f"{m.name} ×{m.remaining}" for m in raw[:10]) + ("…" if len(raw) > 10 else "") + ".")
        ready_note = "Materials are marked ready." if plan.materials_ready else "Materials are not marked ready yet. Use the Materials tab; I will not start gathering without approval."
        return " ".join(lines + [ready_note])

    def _local_answer(self, project: dict[str, Any], plan: Plan | None, job: dict[str, Any] | None, message: str) -> str:
        text = message.lower().strip()
        summary = self._context_summary(project, plan, job)
        if any(k in text for k in ("suggest", "idea", "improve", "better")):
            return "Ask for a suggestion review from the Suggestions panel or by clicking Review now. I only raise suggestions that explain what changes, why, the expected look, material impact and whether the plan can proceed." if self.suggestions is None else "Use the suggestion review result shown on the dashboard. Accepting a suggestion updates the plan and requires re-approval."
        if any(k in text for k in ("help", "what can you do", "commands")):
            return (
                "I can explain the project state, revise the plan (for example 'make the roof taller', 'make it smaller', 'make the build cheaper in Survival mode', "
                "'add red accents', 'add lantern lighting', 'add more windows'), show missing materials, review progress, and handle pause, resume or stop commands. "
                "Risky actions, approvals and voice approvals must use the buttons in the UI. I cannot run commands or bypass the safety controller."
            )
        if any(k in text for k in ("hello", "hi ", "hey", "thanks", "thank you")):
            return "Hello. " + summary + " Ask me about the plan, materials, progress or a specific design change."
        return (
            summary
            + " I am the local Mock provider, so I answer from rule-based logic and project state rather than a language model. "
            "Switch to the official Freebuff API or a local Ollama model in AI Providers for open-ended design discussion."
        )

    def _llm_answer(self, project: dict[str, Any], plan: Plan | None, job: dict[str, Any] | None, message: str, source: str) -> dict[str, Any]:
        general = self._general()
        personality = general.get("personality", "friendly_builder")
        style = {
            "friendly_builder": "Warm, encouraging and plain-spoken. Use short sentences.",
            "technical_architect": "Precise and structured. Mention dimensions, phases and constraints when relevant. Avoid fluff.",
            "creative_companion": "Imaginative and visual, but grounded in the real plan state.",
            "quiet_assistant": "Very brief and calm. One or two sentences unless asked for detail.",
        }.get(personality, "Warm and concise.")
        if not self.providers:
            raise ProviderError("No provider registry configured")
        context = self._context_summary(project, plan, job)
        system = (
            f"You are Minecraft Builder AI, a project-aware construction companion. Personality: {style} "
            "You may advise, explain, and answer questions about this project. You cannot execute actions, approve requests, or change game state directly. "
            "Never claim something was built or observed unless the project state says it was verified. Clearly say when information is Unknown. "
            "All game control uses normal visible keyboard and mouse input through a deterministic safety controller; never suggest mods, hacked clients, "
            "server commands (/fill, /setblock), command blocks, RCON, world-file edits, memory reading, schematic pasting, cheats, or bypassing Survival rules. "
            "Removal of existing blocks, combat, caves, travel, rare resources and design changes require explicit approval in the UI. "
            "If asked to approve, say approvals must use the Approval Center buttons. Answer in at most "
            + {"short": "2 short sentences", "normal": "4 short sentences", "detailed": "7 short sentences"}.get(general.get("spoken_length"), "4 short sentences")
            + ". The following project state is authoritative:\n"
            + context
        )
        history = self.db.list_chat(project["id"], limit=14)
        msgs: list[dict[str, str]] = []
        for m in history[-10:]:
            if m["id"] == self._current_user_message_id:
                continue
            if m["role"] in ("user", "assistant"):
                msgs.append({"role": m["role"], "content": m["content"][:1500]})
        msgs.append({"role": "user", "content": message})
        result = self.providers.complete(msgs, system=system, max_tokens=450, temperature=0.4)
        assistant = self._reply(
            project["id"],
            result.text.strip() or "The provider returned an empty response. No action was taken.",
            intent="conversation",
            source=source,
            extra={"model": result.model, "provider": result.provider, "latency_ms": result.latency_ms},
        )
        return assistant

    def handle(self, project_id: str, message: str, *, source: str = "text", confidence: float | None = None) -> dict[str, Any]:
        project = self.db.get_project(project_id)
        if not project:
            raise EngineError("Project not found", status=404, code="not_found")
        message = redact(message.strip())[:2000]
        general = self._general()
        user_meta = {"source": source, "confidence": confidence, "input": "voice" if source == "voice" else "text"}
        user_msg = self._add(project_id, "user", message, user_meta)
        self._current_user_message_id = user_msg["id"]
        self.hub.log(
            ("Voice transcription: " if source == "voice" else "Chat command: ") + message[:500],
            level="info",
            category="voice" if source == "voice" else "chat",
            project_id=project_id,
            data={"message_id": user_msg["id"], "source": source, "confidence": confidence},
        )

        # Uncertain speech: ask for clarification and do nothing consequential.
        if source == "voice" and confidence is not None and confidence < LOW_VOICE_CONFIDENCE:
            assistant = self._reply(
                project_id,
                f"I may have misheard you (recognition confidence {confidence:.0%}). I did not change anything. Please repeat the command or type it.",
                intent="clarify",
                source=source,
                extra={"requires_clarification": True},
            )
            return {"user_message": user_msg, "assistant_message": assistant, "reply": assistant["content"], "requires_clarification": True}

        text = message.lower().strip()
        plan_dict = self.db.get_project_plan(project_id)
        plan = Plan.model_validate(plan_dict) if plan_dict else None
        job = next(iter(self.db.list_jobs(project_id, limit=3)), None)

        def done(assistant: dict[str, Any]) -> dict[str, Any]:
            return {"user_message": user_msg, "assistant_message": assistant, "reply": assistant["content"]}

        # Stop Speaking is audio-only and handled in the browser. Never treat it as automation stop.
        if "stop speaking" in text or "stop talking" in text:
            return done(self._reply(project_id, "Stop Speaking only controls audio in the browser. It does not pause or stop automation. Use Pause or the emergency Stop button for the job.", intent="speak_help", source=source, extra={"speak_priority": "low", "do_not_speak": True}))

        # Chat/voice approvals are never accepted.
        if APPROVAL_WORDS.match(text) and (self.engine.state == "waiting_approval" or "approve" in text or "confirm" in text):
            return done(
                self._reply(
                    project_id,
                    "I can't approve from chat or voice, even if the command sounds clear. Open the Approval Center, read the exact proposed action and attestation, then use its Approve button. Nothing was approved.",
                    intent="approval_refused",
                    source=source,
                    extra={"speak_priority": "high"},
                    level="warn",
                )
            )

        # Emergency stop via text or confident voice.
        if re.search(r"\b(emergency stop|abort|stop building|stop the job|stop everything|^stop$)\b", text):
            res = self.engine.emergency_stop("Stop command via " + source)
            return done(
                self._reply(
                    project_id,
                    "Emergency stop pressed. Queued actions are cancelled and all held inputs are released. Automation is latched off until you press Reset Stop. "
                    + (f"Job state: {self.engine.state}." if res.get("job_id") else "No job was active."),
                    intent="emergency_stop",
                    source=source,
                    extra={"speak_priority": "high", "action": "emergency_stop"},
                    level="warn",
                )
            )
        if re.search(r"\bpause\b", text):
            if self.engine.state in ("running", "waiting_approval"):
                self.engine.pause(f"Paused via {source} command")
                return done(self._reply(project_id, "Paused. Held inputs are released, the pending approval is expired and a checkpoint was saved. Press Resume when you are ready.", intent="pause", source=source, extra={"speak_priority": "high"}, level="warn"))
            return done(self._reply(project_id, "Nothing is running right now, so there is nothing to pause. No input was sent.", intent="pause_noop", source=source))
        if re.search(r"\bresume\b", text) and not any(k in text for k in ("show", "what", "materials", "progress")):
            try:
                self.engine.resume(confirm=False)
                return done(self._reply(project_id, "Resumed after rechecking the screenshot, focus, mode and safety state. Inputs are re-armed; approvals still apply.", intent="resume", source=source, extra={"speak_priority": "high"}))
            except ConfirmationRequired as exc:
                return done(self._reply(project_id, "Resume needs your confirmation first: " + exc.message + " Use the Resume button and confirm the fresh screenshot in the control panel.", intent="resume_needs_confirmation", source=source, extra={"speak_priority": "high"}, level="warn"))
            except EngineError as exc:
                return done(self._reply(project_id, "I can't resume: " + exc.message, intent="resume_failed", source=source, extra={"speak_priority": "high"}, level="warn"))

        # Protection instructions.
        if PROTECTION_RE.search(message):
            return done(self._record_protection(project, message, source))

        # Explicit plan generation by chat if no plan exists.
        if plan is None:
            if self.generate_plan_callback and re.search(r"\b(build|create|make|design|generate|plan)\b", text):
                try:
                    if not (project.get("description") or "").strip():
                        self.db.update_project(project_id, {"description": message})
                    result = self.generate_plan_callback(project_id)
                    new_plan = result.get("plan") or result
                    summary = (
                        f"Plan generated: {new_plan.get('title', 'build plan')} with {len(new_plan.get('palette', []))} palette types and "
                        f"{sum(1 for s in new_plan.get('steps', []) if s.get('action'))} executable steps. Review it and approve it before I can control Minecraft. Nothing has started."
                    )
                    return done(self._reply(project_id, summary, intent="plan_generated", source=source, extra={"plan_id": new_plan.get("id"), "speak_priority": "normal"}))
                except Exception as exc:
                    return done(self._reply(project_id, f"I could not generate a plan: {type(exc).__name__}: {str(exc)[:160]}. Nothing has started.", intent="plan_generation_failed", source=source, level="error", extra={"speak_priority": "high"}))
            return done(self._reply(project_id, "There is no plan for this project yet. Tell me what to build in a new message (for example 'Build a Japanese-style house') or use New Build to set the footprint, palette and reference images first.", intent="no_plan", source=source))

        # Regenerate plan.
        if re.search(r"\b(regenerate|new plan|regenerate the plan|start over)\b", text):
            if self._has_blocking_job(project_id):
                return done(self._reply(project_id, "A job is active or paused. Stop it before regenerating the plan. Nothing changed.", intent="plan_blocked", source=source, level="warn"))
            if not self.generate_plan_callback:
                return done(self._reply(project_id, "Plan regeneration is not available right now.", intent="plan_generation_failed", source=source))
            result = self.generate_plan_callback(project_id)
            new_plan = result.get("plan") or result
            return done(self._reply(project_id, f"Plan regenerated as v{new_plan.get('version', 1)}: {new_plan.get('title')}. It is a draft until you approve it. No game input was sent.", intent="plan_generated", source=source))

        # Specific intents.
        if any(k in text for k in ("materials", "still need", "resource", "gather", "shopping", "bill of")):
            if "gather" in text and self.engine.state not in ("running", "waiting_approval"):
                extra = " Gathering starts only from the Materials tab with explicit approval; I will not mine from chat."
            else:
                extra = ""
            return done(self._reply(project_id, self._materials_text(plan) + extra, intent="materials", source=source, extra={"speak_priority": "normal"}))
        if any(k in text for k in ("completed", "progress", "how far", "done so far", "status", "checkpoint", "what next", "what are you about", "explain what")):
            return done(self._reply(project_id, self._explain(project, plan, job), intent="progress", source=source))
        if "inspect" in text:
            return done(
                self._reply(
                    project_id,
                    "Inspection steps are scheduled at the end of the approved plan: three screenshots plus bounded turns. For a custom view right now, use the Creative movement and look controls; they pause AI automation and switch control to you. I did not move the camera.",
                    intent="inspect_help",
                    source=source,
                    extra={"speak_priority": "normal"},
                )
            )
        if any(k in text for k in ("suggest", "improvement", "ideas to improve", "review the design", "design review", "give me ideas")):
            if self.suggestions is None:
                return done(self._reply(project_id, "Suggestions are not available right now.", intent="suggestions_unavailable", source=source))
            try:
                result = self.suggestions.evaluate(project_id, trigger="chat", force=False)
                fresh = [s for s in result.get("suggestions", []) if s.get("status") == "new"][:3]
                if fresh:
                    lines = [f"{s['title']}: {s['what']} Why: {s['why']}" for s in fresh]
                    text_out = "Suggestion review: " + " ".join(lines) + " Use Accept, Reject, Ask Why or Edit in the Suggestions card. Accepting changes the plan and requires re-approval."
                else:
                    text_out = result.get("note") or "No new suggestions right now. The existing suggestions on the dashboard are still open."
                return done(self._reply(project_id, text_out, intent="suggestions", source=source, extra={"speak_priority": "normal"}))
            except Exception as exc:
                return done(self._reply(project_id, f"I could not review suggestions: {type(exc).__name__}: {str(exc)[:140]}. The plan can still proceed.", intent="suggestions_failed", source=source, level="warn"))

        # Plan revision commands.
        if REVISION_RE.search(message) and re.search(r"\b(make|add|change|increase|decrease|raise|lower|remove|more|smaller|bigger|taller|shorter|cheaper|cheap|use)\b", text):
            # Avoid treating "show materials" as revision.
            if not any(k in text for k in ("show ", "what ", "list ", "how many", "still need")):
                reply = self._revise(project, message, source)
                if reply is not None:
                    return done(reply)

        # General conversation via provider or local rules.
        label, _model, external = self._provider_line()
        provider_id = self.providers.settings().get("active_provider", "mock") if self.providers else "mock"
        if provider_id == "mock":
            assistant = self._reply(project_id, self._local_answer(project, plan, job, message), intent="conversation_local", source=source)
            return done(assistant)
        try:
            assistant = self._llm_answer(project, plan, job, message, source)
            return done(assistant)
        except ProviderError as exc:
            self.hub.log(f"AI provider error during chat: {exc}", level="error", category="error", project_id=project_id, data={"provider": label})
            fallback = (
                f"I could not get an answer from the configured provider ({label}): {str(exc)[:180]}. No action was taken and I did not switch to another model. "
                + self._context_summary(project, plan, job)
            )
            return done(self._reply(project_id, fallback, intent="provider_error", source=source, extra={"provider_error": str(exc)[:200], "speak_priority": "high"}, level="error"))

    def _explain(self, project: dict[str, Any], plan: Plan, job: dict[str, Any] | None) -> str:
        pending = self.db.list_approvals(project_id=project["id"], status="pending")
        parts = [self._context_summary(project, plan, job)]
        if self.engine.state == "waiting_approval" and pending:
            ap = pending[0]
            parts.append(f"Waiting for your approval: {ap['title']}. Proposed action: {ap['proposed_action']} It needs approval because: {ap['reason']} Nothing runs until you approve it in the Approval Center.")
        elif self.engine.state == "running" and job:
            parts.append(f"Current task: {job.get('current_task') or 'next step'}. The controller validates each action, captures a screenshot, verifies the visible change and saves a checkpoint.")
        elif self.engine.state == "paused":
            parts.append("The job is paused. Review the screenshot and reason, fix the issue, then use Resume. Resume rechecks focus, mode, plan approval and the visible view.")
        elif self.engine.state == "stopped":
            parts.append("Emergency stop is latched. Press Reset Stop, verify the world, then start again. Nothing resumes automatically.")
        elif self.engine.state == "completed":
            parts.append("The last job completed all planned steps. Review the inspection screenshots and compare them with your references.")
        elif plan.status != "approved":
            parts.append("The plan is not approved yet. Review the plan, revise it if needed, then approve it. No game input has been sent.")
        else:
            parts.append("The approved plan is ready. In Creative, calibrate the inventory points if needed. In Survival, verify materials and press Ready to Build. Then press Start and switch to Minecraft when prompted.")
        return " ".join(parts)
