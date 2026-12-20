# Voice & chat

Chat and voice share the same project state as plans, approvals and jobs. Both are handled by `backend/app/chat.py`; neither can approve restricted actions or execute system commands.

## Browser speech support

Speech recognition uses the browser Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`) and speech synthesis uses `speechSynthesis`. Support depends on the browser:

- **Chrome / Edge**: speech recognition and synthesis supported.
- **Safari**: partial support; recognition may require enabling dictation.
- **Firefox**: speech synthesis usually works; recognition is often unavailable.

The Voice tab shows whether STT and TTS are supported and reports permission or microphone errors. If speech is unavailable, typed chat still works.

## Push-to-talk and continuous listening

- **Press to talk** starts one recognition session. The transcript is sent with `source: "voice"` and the recognition confidence.
- **Continuous listening** (optional, off by default) keeps recognition active between phrases. It is paused while the assistant speaks to avoid feedback loops.
- **Stop Speaking** only cancels audio playback. It never pauses or stops automation. Use **Pause** or **STOP** for the job.
- **Mute** disables spoken output; **Auto-speak** controls whether replies and important events are read aloud.

## Low-confidence speech

If a voice transcript has confidence below 0.60, the assistant asks you to repeat or type the command and **changes nothing**. The UI shows a warning toast. You can also edit the transcript in the Voice tab before sending.

## What voice can do

- Ask for explanations, progress, remaining materials, or suggestions.
- Request plan revisions ("make the roof taller", "add more windows").
- Pause or resume the approved plan (resume still requires explicit confirmation in the UI/API).
- Say "stop", "stop building" or "emergency stop" to trigger the same emergency stop as the STOP button.
- Ask to stop speaking (audio only).

## What voice/chat cannot do

- **Approve** a plan, worksite, placement, removal, mining or gathering request. Approval words are refused with an explanation; use the Approval Center buttons.
- Run shell commands, code, file operations or Minecraft commands.
- Bypass the safety validator or the approval model.

## Spoken events

When auto-speak is on and not muted, the UI speaks:

- assistant replies to chat/voice;
- approval requests (in building companion and conversational modes);
- job completion and phase completion;
- pause reasons;
- safety warnings, errors and emergency stop messages;
- suggestions in conversational mode.

Quiet mode suppresses non-critical announcements. All speech is local browser synthesis; no audio is uploaded by this app.

## Settings

Available in **Voice Settings** and **Settings**:

- personality, conversation mode (`conversational`, `building_companion`, `quiet`), spoken length (`short`, `normal`, `detailed`);
- TTS enabled, muted, auto-speak, voice, rate, pitch, volume, language;
- continuous listening;
- suggestion interval and screenshot interval.

Voice state (`idle`, `listening`, `recognizing`, `speaking`, `error`, `unsupported`) is reported to the controller for diagnostics only; it never gates the safety controller.
