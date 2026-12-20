# Limitations

## Automation scope

- **Guided aim only.** Every placement in a generated plan is a guided `place_at_crosshair` step: the human aims the crosshair and approves each placement. The controller does not compute 3D camera angles or automatically aim at arbitrary world coordinates. This is a deliberate safety/reliability limit for this version.
- **No autonomous structure assembly.** The planner compiles phases and guided steps, but it does not build arbitrary 3D geometry block-by-block from a schematic or model. Steps describe placement batches and hotbar selections; each placement is a separate approval and click at the crosshair.
- **No AI-assisted gathering navigation.** Survival gathering authorization covers only safe gathering steps present in the approved plan. Automatic ore search, travel, cave entry, combat and mining of existing structures are not implemented and are explicitly not authorized. Each removal/mining action still requires its own approval.
- **No mods, RCON, commands, world files, schematics, protocol bots or anti-cheat bypasses.** Only visible GUI input is used.
- **No jump or flight controls in Survival.** Creative movement includes ascend/descend; Survival has ground movement only.
- **No automatic building or mining in the background.** Minecraft must be frontmost for input; the browser and Minecraft cannot both be foreground, so the UI prompts you to switch windows.

## Platform

- The real GUI backend is **macOS only** (PyAutoGUI + Cocoa queries + `osascript`). Other platforms can run the simulated backend for development only.
- **Minecraft Java Edition** is the primary target. **Blockintosh Minecraft Bedrock** on macOS is recognized by window name (`Blockintosh` / `wine`), but real input with Blockintosh has not been verified yet. Bedrock's Creative inventory layout may differ from Java, so recalibrate and test one placement first.
- Calibration points are stored as fractions of the screenshot. If the window size, resolution or GUI scale changes, recalibrate.
- Creative block selection relies on the Creative inventory search box and first result; it verifies a visible hotbar change afterwards. If the inventory layout differs from the calibrated points, selection fails safely.

## AI & vision

- **Freebuff official API is text-only in this app.** Image input is not documented for the official API, so no images are ever sent to Freebuff.
- **NVIDIA NIM (build.nvidia.com) is a cloud API, not offline.** It needs internet and an NVIDIA API key. The free trial tier has rate limits and NVIDIA's trial terms apply. For offline use, use Ollama (local) or Mock (local rules).
- Vision analysis (reference images, screenshot interpretation, inventory counts) requires a vision-capable provider (local Ollama vision model or a custom OpenAI-compatible provider with vision enabled and external image sharing allowed). With Mock or text-only providers, counts remain Unknown and must be entered manually.
- Plan quantities are estimates from footprint, height, style and palette, not measurements. Add a reserve.
- The local Mock provider uses deterministic rules; it is intended for demos, tests and offline use, not for high-quality design reasoning.
- Provider failures do not silently switch providers; the app reports the error and takes no action.

## Voice

- Browser speech recognition support varies (best in Chrome/Edge). Firefox often lacks recognition; Safari support is partial.
- Speech recognition accuracy depends on microphone, language and environment. Low-confidence transcripts ask for clarification and change nothing.
- Voice/chat cannot approve any restricted action.

## Verification & recovery

- Placement verification compares before/after screenshots for a visible change. It cannot prove the placed block is the exact planned block at the exact planned coordinate; the human aim and attestation are part of the loop.
- Recovery loads the last checkpoint as **paused** and requires a fresh screenshot and explicit confirmation. It never auto-resumes.
- A job is marked completed only when every executable step is verified; otherwise it ends paused, stopped, failed or interrupted.

## Single-user local app

- One controller process per data folder; one active job at a time.
- No multi-user accounts, remote access, cloud sync or telemetry.
- Deleting a project removes its local data; this cannot be undone.
