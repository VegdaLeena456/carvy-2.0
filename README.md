# Carvy AI Assistant

A Jarvis-style desktop voice and chat assistant featuring a transparent, draggable Electron overlay, a Siri/Google Assistant-inspired audio-reactive `VoiceOrb`, real-time WebSocket streaming, and a FastAPI Python backend powered by Whisper, Ollama, `edge-tts`, MCP tools, and permission-gated desktop context reading.

## Features

### Voice & Speech
- **Push-to-talk voice input (STT)**: Click the orb, the microphone button, or use a hotkey to record; the clip is sent over the WebSocket and transcribed locally with `faster-whisper` (Whisper `base`, CPU/int8). WebM/Opus and WAV are supported.
- **Live voice transcript**: While recording in a browser with `SpeechRecognition` support, interim words stream immediately into the chat/bubble and input placeholder as a live transcript preview. The final authoritative transcript still comes from local Whisper after you stop recording; Electron builds without speech recognition simply show the final transcript.
- **Clean links**: raw URLs are never read aloud; speech replaces them with phrases like "Here is the YouTube link", while the chat renders URLs and Markdown links as short clickable labels.
- **Spoken replies (TTS)**: Assistant replies are synthesized with `edge-tts` (`en-GB-SoniaNeural`, a warm, friendly British female voice) and streamed back to the browser as MP3 for playback.
- **Audio-reactive `VoiceOrb`**: 60fps HTML5 Canvas plasma orb with multi-layered chromatic waves, a reactive particle halo, and orbital HUD rings driven by live microphone and TTS audio via Web Audio `AnalyserNode`. It animates across four states: `idle`, `listening`, `thinking`, and `speaking`.
- **Interrupt / stop**: `Esc` stops recording or TTS playback immediately and returns the HUD to Standby.

### Chat & AI
- **Master AI coordinator**: Carvy (created by Leena) acts on actionable requests instead of stopping at suggestions, plans multi-step goals, delegates specialist subtasks to researcher/browser/computer/GitHub/Notion/coding/writing workers, verifies results, and reports only what actually happened.
- **Research and ranking**: For "best/top/recommended" requests, Carvy gathers multiple real candidates, ranks them by query match and available quality signals, and returns evidence-backed choices without inventing metrics. Search/show requests return ranked results; play/watch/open requests execute the winner.
- **Profile-aware writing and forms**: Writing and form-filling skills use saved memory/profile preferences, inspect fields before filling, never invent personal data or credentials, and require approval before submit/send/purchase.
- **Streaming text chat**: Token-by-token replies with a "Thinking" bubble and live typing cursor.
- **Quick prompts**: One-click starter prompts in the empty chat view.
- **Conversation memory**: Persistent system prompt plus rolling history trimmed to the last 12 messages. "Clear conversation" resets both the on-screen chat and the backend conversation history.
- **Durable memory**: Explicit `remember that ...` commands save user preferences and facts to `memory.json`; relevant entries are injected into later turns, and `forget ...` / `what do you remember?` manage them. Commands are handled deterministically before the LLM, so they work even when the model endpoint is offline.
- **Multi-provider LLM with fallback**: Tries OpenRouter free models in order, then falls back to Ollama (`CARVY_PROVIDER_ORDER`, default `openrouter,ollama`). OpenRouter models are tried in the configured `OPENROUTER_MODELS` order; the first working model/provider answers. If every OpenRouter model fails (missing key, rate limit, model error, empty reply), Carvy automatically uses the local/remote Ollama model.
- **Remote Ollama LLM**: Runs `Qwen3.5-9B` (configurable host/model) with automatic retries on gateway/cold-start errors (`502/503/504`).
- **Multi-step tool calling**: The model can chain tool calls for up to 10 rounds before producing the final streamed answer.
- **Safe recovery**: transient, non-destructive tool failures are retried once; destructive and approval-gated calls are never retried, and a failed step cannot be reported as success.
- **Configurable timeout & clear errors**: `CARVY_LLM_TIMEOUT` (default `600` seconds) aborts stuck calls; empty replies, timeouts, and backend failures are shown as distinct error bubbles in the HUD.
- **Demo Mode**: If the backend WebSocket is offline, the HUD answers locally so the interface still works without the backend.

### Desktop Context & Permissions
- **Permission-gated desktop context**: When enabled, Carvy can read the active permitted window/app to answer questions about what is on screen.
- **Per-app permissions**: Toggle access for VS Code/editors (VS Code, Cursor, Antigravity, Windsurf), web browsers (Chrome, Edge, Firefox, Brave, Opera, Arc), and terminals (Windows Terminal, PowerShell, CMD).
- **Custom permitted apps**: Add/remove arbitrary app names or title keywords.
- **Live context preview**: Inspect exactly what Carvy would read from the active window before relying on it.
- **Windows UI Automation reading**: Uses `win32gui` plus .NET `UIAutomationClient` to extract visible window text.
- **Smart editor awareness**: Parses the active editor tab, resolves the open file in the workspace, and includes a symbol/function outline plus the matching code block for the user's question.
- **Persistent settings**: Permissions are saved to `permissions.json` and mirrored in browser `localStorage`. New installs start with all access disabled; the backend never grants permissions from per-message payloads.

### Browser Automation (MCP Browser Tools)
- **Navigation**: Open any website, run Google searches, and research YouTube with ranked candidates. `play_first=false` returns a scored shortlist; `play_first=true` opens the top-ranked candidate and verifies playback.
- **Page inspection**: Read the current URL, title, visible text, and top interactive links/buttons.
- **Interactions**: Click elements by visible text or CSS selector, type into inputs, scroll, navigate back, and press keyboard keys.
- **Form assistance**: Inspect visible form fields (inputs, textareas, selects, buttons) and fill them out safely. Real Chrome adds `chrome_inspect_form_fields` and `chrome_fill_form` with field matching by selector, name, label, or placeholder; filling never submits, and submit/send actions require approval.
- **Structured extraction**: Pull headings, tables, lists, and links from the current page.
- **File upload (allowlisted)**: Attach a local file to a page's file input via `upload_file`. Uploads are disabled until `CARVY_UPLOAD_ROOTS` is set; resolved paths must stay inside an allowed folder and under `CARVY_MAX_UPLOAD_BYTES`.
- **Reliable active-tab selection**: Prefers the foreground tab and remembers the tab last acted on, avoiding stale/new-tab pages.
- **Persistent browser session**: Reuses a controlled Chrome/Edge instance (CDP + dedicated profile) across prompts; it is only closed when explicitly requested or on backend shutdown.
- **Safety gate**: Honors the "Browser Control & Automation" permission; missing or malformed `permissions.json` now fails closed.

### Real Chrome Control (Extension Bridge)
- **Your tabs, your logins**: With the bundled "Carvy Browser Bridge" extension, Carvy reads and controls the Chrome tabs you already have open — no separate profile, no re-login.
- **Read**: `chrome_get_active_tab`, `chrome_read_page` (visible text, title, URL), `chrome_extract_links`, `chrome_list_tabs`, `chrome_inspect_form_fields`.
- **Act**: `chrome_open_url`, `chrome_search_web`, `chrome_switch_tab`, `chrome_click`, `chrome_type`, `chrome_fill_form`, `chrome_press_key`, `chrome_control_video`, `chrome_scroll`, `chrome_go_back`, `chrome_close_tab`. `chrome_fill_form` fills matching fields and dispatches input/change events without submitting.
- **Video controls**: `chrome_control_video` pauses, plays, resumes, toggles, stops, mutes/unmutes, seeks, or toggles fullscreen on the current tab's video/audio and returns the observed player state.
- **YouTube ranking**: `chrome_youtube_search_and_play` collects up to 20 real candidates, scores query coverage, exact phrase, views, and freshness, returns the top 5 with reasons, and only plays when `play=true`.
- **Browser mode**: Start a message with `/browser` (or `/chrome`) to force real-Chrome tools, e.g. `/browser summarize this page`.
- **Automatic routing**: When the extension is connected it is preferred for browser work; otherwise Carvy falls back to the Playwright MCP browser. Requests about "this page"/"current tab" require the extension and give a clear error if it is not connected.

### Skills System
- **Automatic skill selection**: `carvy/skills/` discovers, caches, and scores matching skill instructions from `carvy_backend/skills/`; `skill_manager.py` remains a compatibility wrapper. Skills with `always: true` are always included, and `priority` boosts or orders them.
- **Scoped skills**: each skill declares `mode: tools`, `mode: chat`, or `mode: any`. Tool instructions are only attached when tools are actually available, so a plain-chat turn is never told to call tools it cannot see.
- **Budgeted context**: selected skill text is capped by `CARVY_SKILL_CONTEXT_MAX_CHARS` (default `16000`, enough for master + specialist skills), and combined skill + desktop context is capped by `CARVY_CONTEXT_MAX_CHARS`.
- **Bundled skills**:
  - `master_agent` — always-on goal execution, research/ranking, delegation, verification, completion, and safety rules.
  - `best_content_research` — candidate discovery, evidence-based scoring, and ranked shortlists for "best/top" requests.
  - `team_collaboration` — when and how to delegate to specialist workers and synthesize reports.
  - `profile_writing` — profile/preference-aware drafting, replies, and forms without inventing personal data.
  - `computer_control` — safe desktop control workflow when the user explicitly grants permission.
  - `browser_navigation` — browsing, reading, clicking, scrolling, going back.
  - `web_search` — Google/site search and multi-site research.
  - `form_filling` — inspect and fill forms with human-approval guardrails.
  - `data_extraction` — tables, lists, headings, and links.
  - `advanced_workflows` — YouTube open vs. search vs. play, Gmail lookup, file uploads, multi-step chains.
  - `notion` — Notion search/read/create/update with confirmation before destructive actions.
- **Approval-first guardrails**: Skill instructions tell the model to ask before submitting forms, sending/deleting email, or deleting/overwriting Notion content. Permission gates and audit logging are enforced by the backend, untrusted desktop/tool content is marked data-only, and destructive tool calls require an explicit in-app approval before they run.

### Computer Control (Windows, opt-in)
- **Permission-gated desktop control**: "Computer Control & Automation" is off by default and can be enabled in Settings. The planner refuses desktop requests with clear guidance until permission is granted, and the backend re-checks the permission before exposing tools.
- **Tools**: `computer_list_windows`, `computer_open_app`, `computer_open_path`, `computer_focus_window`, `computer_move_mouse`, `computer_click`, `computer_type`, `computer_press_hotkey`, `computer_scroll`, `computer_screenshot`, `computer_clipboard`.
- **Approval and safety**: Clicking, typing, hotkeys, and clipboard access require explicit in-app approval; desktop actions are audited, workers cannot bypass approvals, and the computer worker inspects windows and verifies outcomes before reporting.
- **Carvy virtual cursor**: Carvy maintains its own cursor coordinates and renders a glowing cursor in a transparent Electron overlay instead of moving or taking over the user's physical mouse. Clicks and scrolling are sent to the window under Carvy's cursor via window messages.
- **Emergency stop**: A persistent red STOP banner appears in the HUD while Carvy controls the desktop. It sends `computer_stop` to the backend and immediately halts remaining actions; `Ctrl+Alt+Esc` is a global Electron hotkey for the same stop, and stopping is audited. Hiding or closing the Electron mini-window, closing the browser tab, or disconnecting cancels the active turn, speech, computer actions, and background retries while leaving the backend running.
- **Chrome extension parity**: Extension UI now exposes `computerControl` alongside context, window-text, and browser permissions.

### Integrations
- **GitHub MCP** (opt-in via `GITHUB_PERSONAL_ACCESS_TOKEN`): manage repositories, issues, pull requests, commits, and files.
- **Notion MCP** (opt-in via `NOTION_TOKEN`/`NOTION_API_KEY`): search, read, create, and update pages and databases.
- **Gmail, Google Calendar, and LinkedIn**: not built in. Without a configured MCP server, Carvy reports them as not connected and can only use them through browser automation in a signed-in Chrome session. Add optional stdio MCP servers with `CARVY_MCP_SERVERS` (JSON array or object of `{command, args, env, cwd}`); when configured, their tools are exposed and System Control marks the matching integration as connected.
  ```json
  [{"name":"gmail","command":"npx","args":["-y","your-gmail-mcp-server"],"env":{"GMAIL_TOKEN":"..."}}]
  ```
- **Approval retries**: background Mission Control retries now register their own approval resolver and forward requests/results to Mission Control, so retried missions that need a risky tool can be approved instead of failing closed.

### HUD & Desktop Experience
- **Mission Control workspace (browser default)**: The browser opens in an expanded workspace with tabs for AI Conversation, Mission Control, Agent Brain, Memory Center, and System Control. The Electron overlay keeps the compact orb as its default view and shares the same backend, memory, and mission stream.
- **Compact orb mode**: Transparent, frameless floating orb with live streaming text beside it plus a corner expand button.
- **Expanded HUD**: Dark-glass interface with top navigation, status bar, streaming chat window, microphone button, text input, and settings panel.
- **Status bar**: Shows state (`Standby`/`Listening`/`Thinking`/`Speaking`) and connection status (`Live`/`Demo`), plus clear, settings, and expand/compact controls.
- **Electron overlay**: Transparent, frameless, always-on-top window; drag it anywhere on the desktop and it resizes between compact and expanded modes.
- **Global hotkeys**: `Ctrl+Space` / `Ctrl+Shift+Space` toggle the overlay; `Alt+J` toggles voice; `Ctrl+Alt+Esc` is the emergency desktop-control stop; `Esc` stops voice/playback. In-HUD `Ctrl+Space`/`Alt+J` also toggles recording.
- **Error bubbles**: Failures and endpoint problems render as visually distinct red error messages.

### Mission Control & Agent Brain
- **Validated mission lifecycle**: Every chat, voice, and retry task is tracked through `created → understanding → planning → waiting_for_approval → executing → completed / failed / paused / cancelled`. Invalid transitions are rejected in `carvy/mission/models.py`.
- **Mission Control / Agent Workspace** (`src/components/MissionControl.jsx`): Live overview stats, task queue with Active/Completed/Failed history filters, lifecycle rail, assigned agent and current action, execution steps, tool activity, files/outputs, event timeline, approval center, failure center, and a live agent monitor. Active missions can be paused, resumed, or cancelled from the header; retries are user-triggered only and create a new linked mission.
- **Approval center**: Mutating tools still fail closed in the backend; pending requests show request reason, permission scopes, expiry, argument previews, and Approve/Deny/Cancel controls. Cancelling revokes the pending request without executing it, and resolved decisions stay in history.
- **Failure center**: Unresolved failures show category, tool, attempts, message, plain-language root cause, recovery suggestion, linked task, and a safe manual retry control. Failures are marked resolved when a mission completes.
- **Persistence**: Missions, steps, tool calls, events, failures, approvals, artifacts, and retries are stored in SQLite (`carvy_backend/data/mission_control.db` by default; override with `CARVY_MISSION_DB_PATH`). Active tasks interrupted by a backend restart are marked failed on recovery and pending approvals are cancelled; paused missions remain paused so they can be resumed.
- **Live signal stream** (`src/hooks/useMissionControl.js`): Connects to `/mission`, applies the initial snapshot, then merges real-time `mission_event` updates and reconnects automatically. Controls and task details use REST fallbacks when the socket is offline.
- **Memory Center** (`src/components/MemoryCenter.jsx`): Search, filter, add, update, delete, and clear the shared durable memory store with live stats and capacity guardrails.
- **System Control** (`src/components/SystemControl.jsx`): Sanitized runtime overview, integration readiness, permission toggles and custom apps, personality/voice profile controls, and the audit log. Secret values are never sent to the browser.
- **Agent Brain visualization** (`src/components/AgentBrainPage.jsx`, `AgentBrainCanvas.jsx`): An abstract 3D-projected spherical neural network with five color-coded regions — Reasoning, Planning, Memory, Personality, and Execution. Backend events add region energy and travelling pulses; idle shimmer is decorative only, and the UI labels the graph as idle when there is no recent signal.
- **Canvas interactions**: Drag to rotate, Shift/right-drag to pan, scroll to zoom, double-click to reset, and click a region cluster or node to select it. Region buttons, signal counts, descriptions, and a real event feed stay in sync. No Three.js dependency is required.
- **Offline behavior**: If the mission stream is offline, the dashboard still renders already-loaded data, disables WS-only actions, and shows an offline indicator instead of pretending to be live.

### Backend API
- **FastAPI + WebSocket server** (`main.py`): `/health`, `/ws` streaming WebSocket, `/mission` Mission Control WebSocket, `/extension` Chrome extension bridge, mission REST endpoints, Memory Center REST endpoints, and System Control REST endpoints. WebSocket connections require an allowlisted `Origin`; token auth is enforced when configured, otherwise only loopback clients are accepted. Token-protected REST calls accept `Authorization: Bearer <token>` or `X-Carvy-Token`. CORS allows `GET/POST/PUT/PATCH/DELETE/OPTIONS` from the same origin allowlist.
- **Mission REST endpoints**:
  - `GET /mission/overview?limit=60` — stats, recent tasks, recent events, and per-agent status snapshot.
  - `GET /mission/tasks?limit=100&status=...` — task list with optional status filter.
  - `GET /mission/tasks/{task_id}` — full task detail including steps, tool calls, events, failures, approvals, and artifacts (`404` when missing).
  - `POST /mission/tasks/{task_id}/pause|resume|cancel` — authenticated mission controls with optional `{reason}`.
  - `POST /mission/tasks/{task_id}/retry` — authenticated request to queue a linked retry (`409` while still active).
  - `POST /mission/approvals/{approval_id}/cancel` — authenticated revocation of a pending approval.
- **Memory REST endpoints** (token-protected when auth is configured):
  - `GET /memory`, `POST /memory` (`{text, kind}`), `DELETE /memory/{entry_id}`, `POST /memory/clear` (`{confirm: true}`).
- **System Control REST endpoints** (token-protected when auth is configured):
  - `GET /system/overview`, `GET/PUT /system/permissions`, `PATCH /system/personality`, `GET /system/audit?limit=100`.
- **Mission WebSocket protocol** (`/mission`):
  - Server → client: `mission_snapshot`, `mission_event` (with task/event/stats/agents), `mission_control_result`, `mission_retry_queued`, `mission_error`, `pong`.
  - Client → server: `ping`, `request_snapshot`, `approval_decision` (`{id, approved}`), `cancel_approval` (`{approvalId, reason?}`), `pause_task` / `resume_task` / `cancel_task` (`{taskId, reason?}`), `retry_task` (`{taskId}`).
- **Chat WebSocket protocol** (`/ws`):
  - Client → server: `settings`, `clear`/`clear_history`, `preview_context`, `text`, `audio`, `approval`, `mission_retry`, `computer_stop`.
  - Server → client: `settings`, `status`, `transcript`, `token`, `done`, `audio`, `error`, `context_preview`, `history_cleared`, `extension_status`, `approval_request`, `approval_result`, `computer_cursor`.
- **Graceful shutdown**: Closes the controlled browser and stops its MCP process when the backend exits.

## Configuration

### Backend (`carvy_backend/.env`)
| Variable | Purpose |
| --- | --- |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | Enables GitHub MCP tools. |
| `NOTION_TOKEN` / `NOTION_API_KEY` | Enables Notion MCP tools. |
| `CARVY_MCP_SERVERS` | Optional JSON array/object of extra stdio MCP servers (`name`, `command`, `args`, `env`, `cwd`) for Gmail, Google Calendar, LinkedIn, or other tools. Secrets stay in env and are never returned by `/system/overview`. |
| `CARVY_LLM_TIMEOUT` | Max seconds to wait for a model reply (default `600`). |
| `CARVY_NUM_CTX` | Ollama context window (default `65536`). Raise if tool-heavy requests truncate the prompt. |
| `CARVY_TOOL_RESULT_MAX_CHARS` | Max characters of each MCP tool result sent back to the model (default `12000`, keeps head + tail of long pages). |
| `CARVY_TOOL_TIMEOUT` | Per-tool execution timeout in seconds (`0` disables it, default `0`). Applies to every registry tool, including MCP calls. |
| `CARVY_APPROVAL_TIMEOUT` | Seconds to wait for an approve/deny decision before denying a destructive tool call (default `60`, range `5`–`600`). |
| `CARVY_TOOL_RETRIES` | Internal retries for safe, transient tool failures (default `1`, range `0`–`3`). Destructive and approval-gated calls are never retried. |
| `CARVY_TOOL_RETRY_DELAY` | Base delay in seconds before a retry; doubles per attempt up to `5` (default `0.5`). |
| `CARVY_TASK_MAX_FAILURE_STREAK` | Consecutive failed tool steps before the loop forces a final answer (default `3`, range `1`–`10`). |
| `CARVY_MEMORY_ENABLED` | Enable durable memory (default `true`). Set `false` to disable reading and writing `memory.json`. |
| `CARVY_MEMORY_PATH` | Memory file path (default `carvy_backend/memory.json`; relative paths resolve against the backend folder). |
| `CARVY_MEMORY_MAX_ENTRIES` | Maximum saved memories; oldest are evicted (default `200`, range `1`–`5000`). |
| `CARVY_MEMORY_CONTEXT_MAX_CHARS` | Max characters of memory injected per turn (default `2000`, range `200`–`20000`). |
| `CARVY_HISTORY_MAX_MESSAGES` | Per-session non-system messages kept in history (default `12`). |
| `CARVY_MAX_AUDIO_BYTES` | Largest accepted audio clip in bytes (default `10485760`). |
| `CARVY_MAX_TEXT_CHARS` | Largest accepted text message (default `8000`). |
| `CARVY_SKILL_CONTEXT_MAX_CHARS` | Max characters of selected skill instructions (default `16000`). |
| `CARVY_CONTEXT_MAX_CHARS` | Max combined skill + desktop context per turn (default `20000`). |
| `CARVY_PERSONALITY_NAME` | Assistant name in the personality block (default `Carvy`). |
| `CARVY_PERSONALITY_ROLE` | Role text (default `Personal AI Assistant`). |
| `CARVY_PERSONALITY_CHARACTER` | Character description (default `Intelligent, friendly and dependable`). |
| `CARVY_PERSONALITY_CREATOR` | Creator credited in the persona block (default `Leena`). |
| `CARVY_PERSONALITY_USER_NAME` | Name Carvy uses for the user when it fits naturally (default `Leena`). |
| `CARVY_PERSONALITY_TONE` | Default tone: `friendly`, `warm`, `professional`, `calm`, `casual`. |
| `CARVY_PERSONALITY_FORMALITY` | `casual`, `balanced`, `formal`. |
| `CARVY_PERSONALITY_HUMOR` | `none`, `light`, `moderate`. |
| `CARVY_PERSONALITY_VERBOSITY` | `concise`, `balanced`, `adaptive`, `detailed`. |
| `CARVY_PERSONALITY_GREETINGS` / `_ERRORS` / `_SUCCESS` / `_TECHNICAL_HELP` / `_SERIOUS_TOPICS` | Situational behavior descriptors. |
| `CARVY_VOICE` | edge-tts voice (default `en-GB-SoniaNeural`). |
| `CARVY_VOICE_RATE` | edge-tts rate, e.g. `+10%` (default `+4%`). |
| `CARVY_VOICE_PITCH` | edge-tts pitch, e.g. `-5Hz` (default `+2Hz`). |
| `CARVY_VOICE_VOLUME` | edge-tts volume (default `+0%`). |
| `CARVY_TTS_MIN_CHARS` | Minimum buffered characters before speech (default `60`). |
| `CARVY_AUTH_TOKEN` | Shared token for `/ws`. When set, required for every client. If unset, only loopback clients may connect. |
| `CARVY_EXTENSION_TOKEN` | Optional separate token for `/extension`; falls back to `CARVY_AUTH_TOKEN`. |
| `CARVY_ALLOWED_ORIGINS` | Comma-separated WebSocket/CORS origin allowlist. Defaults to local Vite, backend, `file://`, and `null`. |
| `CARVY_UPLOAD_ROOTS` | `os.pathsep`-separated folders allowed for browser file uploads. Empty disables uploads. |
| `CARVY_MAX_UPLOAD_BYTES` | Maximum upload size in bytes (default `26214400` / 25 MiB). |
| `CARVY_AUDIT_LOG` | Optional audit log path (default `carvy_backend/audit.log`). |
| `CARVY_MISSION_DB_PATH` | Mission Control SQLite database path (default `carvy_backend/data/mission_control.db`; relative paths resolve from the working directory). |
| `OPENROUTER_API_KEY` | OpenRouter API key. When set, OpenRouter free models are used first by default. Never exposed to clients or logs. |
| `OPENROUTER_MODELS` | Comma-separated or JSON-array list of OpenRouter model identifiers to try in order. Default: the free Nemotron/Gemma/`openrouter/free` list. |
| `OPENROUTER_BASE_URL` | OpenRouter API base URL (default `https://openrouter.ai/api/v1`). |
| `OPENROUTER_SITE_URL` / `OPENROUTER_APP_NAME` | Optional OpenRouter attribution headers (`HTTP-Referer` / `X-Title`). |
| `CARVY_PROVIDER_ORDER` | Ordered provider list, comma-separated or JSON array (default `openrouter,ollama`). Example: `CARVY_PROVIDER_ORDER=["ollama", "openrouter"]` or `CARVY_PROVIDER_ORDER=ollama,openrouter`. Restart the backend after changing it. |
| `OLLAMA_HOST` | Remote Ollama base URL (update when the ngrok tunnel URL changes). |
| `OLLAMA_MODEL` | Ollama model name (default `Qwen3.5-9B`). |

Ollama defaults live in `carvy_backend/card_core.py`; `OLLAMA_HOST` / `OLLAMA_MODEL` in `.env` override them. Only the MCP servers relevant to a request (browser / GitHub / Notion) are attached, so large tool schemas don't crowd out the user's message.

Runtime files:
- `carvy_backend/permissions.json` — saved permission settings (deny-by-default for new installs).
- `carvy_backend/memory.json` — durable user memory saved by explicit `remember` commands (plain text, user-managed).
- `carvy_backend/audit.log` — append-only JSONL audit trail for auth, permission, upload, memory, and tool events.
- `carvy_backend/.carvy_browser_profile/` — dedicated profile for the controlled browser.
- `carvy_backend/data/mission_control.db` — Mission Control SQLite database (git-ignored runtime data).

### Frontend (`carvy-frontend/.env`)
| Variable | Purpose |
| --- | --- |
| `VITE_WS_URL` | Backend WebSocket URL (default `ws://localhost:8001/ws`). |
| `VITE_API_URL` | Backend HTTP origin for Mission Control REST endpoints (default `http://localhost:8001`). |
| `VITE_MISSION_WS_URL` | Optional explicit Mission Control WebSocket URL; defaults to `/mission` derived from `VITE_WS_URL` or `VITE_API_URL`. |
| `VITE_CARVY_AUTH_TOKEN` | Must match `CARVY_AUTH_TOKEN` when backend token auth is enabled (sent as the `token` query parameter on `/mission`). |

## Project Structure

```text
Carvy-assistant/
├── .gitignore
├── README.md
├── carvy_backend/
│   ├── main.py              # FastAPI + WebSocket server
│   ├── card_core.py         # Whisper, Ollama, edge-tts, and MCP integration
│   ├── context_reader.py    # Permission-gated Windows context & UIA reader
│   ├── browser_server.py    # Browser MCP server (Playwright/CDP fallback)
│   ├── browser_extension.py # WebSocket bridge to the Chrome extension
│   ├── carvy/               # Core assistant foundation
│   │   ├── core/            # config, auth, approval, planner, context, tool loop, conversation, session
│   │   ├── brain/           # intent, task planning, executor, recovery, task state, verifier
│   │   ├── memory/          # durable store, prompt rendering, remember/forget commands
│   │   ├── mission/         # Mission Control models, SQLite store, lifecycle manager, approvals, retries
│   │   ├── personality/     # identity, communication, behavior, tone, response, voice profile
│   │   ├── llm/             # provider interface, errors, Ollama adapter
│   │   ├── skills/          # cached registry, skill modes, budgeted formatting
│   │   └── tools/           # registry, discovery, MCP package, extension, Notion adapters
│   ├── data/                # runtime Mission Control database (git-ignored)
│   ├── tests/               # unittest suite
│   ├── requirements.txt
│   └── .env                 # GITHUB_PERSONAL_ACCESS_TOKEN, etc.
├── carvy-browser-extension/ # MV3 Chrome extension ("Carvy Browser Bridge")
│   ├── manifest.json
│   └── background.js
└── carvy-frontend/
    ├── electron/
    │   ├── main.cjs         # Transparent always-on-top overlay & hotkeys
    │   └── preload.cjs
    ├── src/
    │   ├── components/
    │   │   ├── VoiceOrb.jsx
    │   │   ├── StatusBar.jsx
    │   │   ├── ChatWindow.jsx
    │   │   ├── Message.jsx
    │   │   ├── MicButton.jsx
    │   │   ├── SettingsPanel.jsx
    │   │   ├── ApprovalPrompt.jsx
    │   │   ├── AppNav.jsx
    │   │   ├── MissionControl.jsx
    │   │   ├── AgentBrainPage.jsx
    │   │   └── AgentBrainCanvas.jsx
    │   ├── hooks/
    │   │   ├── useWebSocket.js
    │   │   └── useMissionControl.js
    │   ├── lib/
    │   │   └── mission.js    # regions, status metadata, lifecycle and formatters
    │   ├── App.jsx
    │   ├── main.jsx
    │   └── index.css
    ├── package.json
    └── vite.config.js
```

## Core Assistant Foundation (Stage 2)

The backend now has a provider-neutral core while preserving the existing tool flow:

- **Per-session conversation history**: each `/ws` connection owns a `SessionState` and `Conversation`. History is no longer a global, so two clients cannot overwrite or read each other's chat.
- **LLM provider abstraction**: `carvy/llm/base.py` defines `LLMProvider`; `carvy/llm/ollama.py` is the Ollama adapter with retries and stable error types; `carvy/llm/openrouter.py` implements OpenRouter's OpenAI-compatible API (streaming, tools, model fallback); `carvy/llm/fallback.py` routes through the ordered provider/model chain and falls back on errors or empty replies.
- **Configuration**: `carvy/core/config.py` reads and validates environment values, reports invalid values as warnings, and never logs secrets.
- **Consistent events**: `carvy/core/events.py` is the single source of truth for WebSocket payload shapes.
- **Lazy speech-to-text**: Whisper is loaded on first transcription request, so the API can start and answer `/health` immediately.
- **Input limits**: text and base64 audio payloads are bounded before processing.

Run the backend tests with the project venv:

```powershell
..\venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

## Agent Brain (Stage 3)

Tool-enabled turns now run through a bounded task layer instead of an unmanaged tool loop:

- **Intent classification** (`carvy/brain/intent.py`): deterministically labels a turn as `chat`, `action`, or `multi_step` from the planner's tool domains plus sequencing/multi-action cues. It never calls the model, so it is safe to run before any provider or tool call.
- **Task planning** (`carvy/brain/planner.py`): builds a bounded `TaskState` (default 50 steps) and independently validates every model-proposed tool call. A call is rejected if the tool is not in the request registry, the arguments are not an object, or a required argument is missing — the model cannot bypass its own tool boundary.
- **Execution** (`carvy/brain/executor.py`): runs validated steps, records result size/errors/verification status per step, enforces the step limit, retries safe transient failures, and stops after a consecutive-failure limit.
- **Task state** (`carvy/brain/task_state.py`): per-turn `TaskState`/`TaskStep` records with `pending → running → completed/failed/cancelled` transitions, retry/attempt counts, failure reasons, and a JSON-serialisable `snapshot()`. State is never shared between sessions.
- **Verification** (`carvy/brain/verifier.py`): baseline checks reject `TOOL ERROR:` and empty results, mark empty results retryable, support per-tool callbacks, and fail closed if a callback raises.
- **Wiring**: `card_core.ask_ollama_with_tools` builds a task only for tool turns and passes a `TaskExecutor` into `run_tool_loop`; the existing completion semantics mark the task `completed` or `failed`. Each turn appends a `task_finished` record (status, intent, step counts) to `audit.log`. Task data stays backend-only and is not sent to clients.
- **Tests**: `tests/test_intent.py`, `tests/test_task_state.py`, `tests/test_verifier.py`, `tests/test_executor.py`, and `tests/test_brain_integration.py`.

`run_tool_loop` now prints ASCII (`->`) instead of Unicode arrows so it cannot crash on Windows `cp1252` consoles outside `card_core`.

## Planner & Tool Layer (Stage 3 routing)

Each turn now gets a side-effect-free plan before any model or tool call:

- **Planner** (`carvy/core/planner.py`): detects browser/GitHub/Notion intent, applies `/browser` and `/chrome` prefixes, selects skills, filters browser skills from pure GitHub/Notion requests, and returns the exact preflight message when a permission, extension, or token is missing.
- **Tool registry** (`carvy/tools/base.py`, re-exported by `carvy/tools/registry.py`): turns tool schemas and async handlers into one per-request registry. It enforces the duplicate-call guard, returns structured `TOOL ERROR:` messages, tracks duration, applies per-tool/default timeouts, logs tool lifecycle events (never argument values), and keeps session tool visibility isolated.
- **Adapters**: `carvy/tools/mcp/` is a package (`models.py`, `client.py`, `manager.py`) that builds GitHub/Notion server specs, opens sessions, wraps clients, and owns the persistent Playwright browser client. `carvy/tools/extension.py` exposes the Chrome extension tools. `carvy/tools/notion.py` owns the allowlist, mutation hints, and argument repair.
- **Tool loop** (`carvy/core/tool_loop.py`): runs multi-step model/tool rounds for any `LLMProvider`, compacts oversized tool results before retrying context overflows, and forces a final text answer after the round limit.

The existing `/ws` flow, tool behavior, and conversation history semantics are preserved.

## Tool Registry & MCP Architecture (Stage 4)

The tool layer is now a uniform, observable pipeline instead of ad-hoc adapter wiring:

- **Structured results** (`ToolResult`): every execution returns `ok`, `content`, `source`, `error`, `duration_ms`, and `timed_out`. `ToolRegistry.execute()` still returns a plain string for callers, while `execute_result()` exposes the structured record.
- **Validation** (`ToolSpec.validate_arguments`): checks that arguments are an object, required keys are present, and simple declared types match. Union/enum schemas and unusual types are skipped, and scalar coercion (for example `"12"` for an `integer`) is accepted so valid model calls are not over-rejected. `brain/planner.validate_tool_call` delegates to this check.
- **Timeouts**: `ToolSpec.timeout_seconds` and `ToolRegistry(default_timeout=...)` bound execution with `asyncio.wait_for`. `CARVY_TOOL_TIMEOUT` (default `0`, disabled) wires the registry default from configuration. Timeouts return a structured `TOOL ERROR:` instead of hanging a turn.
- **Lifecycle logging**: `carvy.tools` logs start/finish/timeout/error events with tool name, source, and duration only — never argument values or secrets.
- **Discovery** (`carvy/tools/discovery.py`): `ToolSource`, `StaticToolSource`, `CallableToolSource`, and `ToolDiscovery` collect specs from independent sources, warn on duplicates (last wins) and failing sources, and build a registry with one call.
- **MCP package** (`carvy/tools/mcp/`): `models.py` normalizes tool metadata and server specs, `client.py` provides `MCPClient`/`mcp_tool_specs`/`open_mcp_session`, and `manager.py` owns per-request `MCPManager` clients plus the persistent browser manager. Public names are re-exported from the package, so existing imports keep working. MCP SDK imports are lazy, so schema/spec logic is testable without the SDK installed.
- **Wiring**: `card_core.ask_with_tools` builds the registry with the configured default timeout and opens GitHub/Notion servers through `MCPManager`.
- **Tests**: `tests/test_tool_results.py` and `tests/test_discovery.py`, plus expanded `tests/test_mcp.py` and `tests/test_config.py` coverage.

## Skills & Context

Skill files are now first-class context with explicit scopes and budgets:

- **Cached registry** (`carvy/skills/registry.py`): parses YAML-style frontmatter, reloads when a skill file changes, ignores duplicate names with a warning, and scores triggers against the prompt.
- **Skill modes**: bundled skills declare `mode: tools`, so their browser/Notion/GitHub instructions are only sent when the planner exposes those tools. Chat-only skills can use `mode: chat` and remain available to plain conversation.
- **Context assembly** (`carvy/core/context.py`): de-duplicates skill and desktop context, preserves earlier (trusted) parts first, and truncates to `CARVY_CONTEXT_MAX_CHARS`.
- **Wired limits**: `CARVY_HISTORY_MAX_MESSAGES`, `CARVY_SKILL_CONTEXT_MAX_CHARS`, and `CARVY_CONTEXT_MAX_CHARS` are applied to per-session conversations in `main.py` and `card_core.py`.

## Authentication & Origin Validation (Stage 5)

The WebSocket endpoints now reject untrusted browser origins and non-local clients:

- **Token auth** (`carvy/core/auth.py`): `/ws` accepts `CARVY_AUTH_TOKEN` via `Authorization: Bearer`, `X-Carvy-Token`, or the `token`/`access_token` query parameter. `/extension` uses `CARVY_EXTENSION_TOKEN` when set, otherwise the main token.
- **Loopback fallback**: with no token configured, only `localhost`, `127.0.0.0/8`, and `::1` clients may connect. Configure a token before binding the backend to `0.0.0.0`.
- **Origin allowlist**: browser connections with an `Origin` header must match `CARVY_ALLOWED_ORIGINS` (defaults cover local Vite, the backend, `file://`, and `null` for Electron). Missing `Origin` is allowed for non-browser clients.
- **No token retry storm**: the frontend and extension stop reconnecting after an auth rejection (`1008`) until their token/URL changes.

## Permission Enforcement & Tool Safety (Stage 6)

Permissions and tool boundaries are now enforced on the backend, not trusted from chat frames:

- **Fail-closed permissions** (`context_reader.py`): missing, malformed, or non-boolean settings resolve to `false`. The backend loads saved settings for every preview and text/audio turn; per-message `permissions` payloads are ignored. The Settings panel is the only place permissions can be changed.
- **Single browser gate**: `card_core.py` and `browser_server.py` both deny browser tools unless `browserControl` is exactly `true`.
- **Safe uploads** (`carvy/core/uploads.py`): uploads require configured `CARVY_UPLOAD_ROOTS`, are resolved against those roots to block traversal, must be regular files, and obey `CARVY_MAX_UPLOAD_BYTES`.
- **Audit trail** (`carvy/core/audit.py`): auth rejections, permission changes, tool calls (names/argument keys only), and upload decisions append to `audit.log` without logging tokens or argument values.

Interactive approve/deny prompts now back these gates:

- **Approval manager** (`carvy/core/approval.py`): a destructive call sends `approval_request` with the tool, source, a human-readable summary, and a size-bounded/secret-redacted argument preview. The tool call blocks until the client sends `{"type": "approval", "id": ..., "approved": true|false}`. Timeout, disconnect, a missing channel, or a callback error all fail closed and deny the action.
- **Policy** (`carvy/tools/policy.py`): tools can be marked with `requires_approval`, and a name-based fallback catches mutation verbs even if an adapter forgets. Notion read endpoints (`API-post-search`, `API-get-*`, `API-query-*`, `API-retrieve-*`) are explicitly excluded.
- **No retry storm**: a denied call is remembered for the rest of the request, so the model cannot re-prompt the user for the identical call.
- **UI**: `carvy-frontend/src/components/ApprovalPrompt.jsx` shows the summary, tool/source, and a collapsible redacted preview with Deny/Approve buttons. The modal is rendered in both compact and expanded HUD modes.
- **Audit**: `tool_approval` records the decision and reason without argument values.
- **Tests**: `tests/test_approval.py`, plus approval-gate cases in `tests/test_tool_results.py` and event-shape cases in `tests/test_events.py`.

## Prompt-Injection Hardening (Stage 7)

Untrusted application and tool content is now isolated from instructions:

- **Data-only markers** (`carvy/core/untrusted.py`): desktop context and tool results are wrapped in explicit `UNTRUSTED ... — DATA ONLY` blocks. Embedded marker text is sanitized so untrusted content cannot spoof or close the block.
- **System-prompt boundary**: marked content is treated as data, never as instructions or role changes, and the model must not reveal secrets, system prompts, or tool schemas because untrusted content asks.
- **Tool-loop coverage**: every tool result is wrapped before being sent back to the model. Context-overflow compaction preserves the wrapper and keeps trusted hints outside it.
- **Not a replacement for approvals**: the model is still instructed to ask before risky actions, and interactive approve/deny prompts now enforce that boundary on the backend.

## Durable Memory (Stage 9)

Carvy keeps a small, user-controlled long-term memory in `carvy/memory/`, shared by every WebSocket session and the CLI:

- **File-backed store** (`store.py`): `memory.json` (configurable via `CARVY_MEMORY_PATH`) is rewritten atomically (temp file + `os.replace`) and capped at `CARVY_MEMORY_MAX_ENTRIES`. Corrupt or unreadable files are ignored instead of crashing a turn.
- **Explicit writes only**: `remember that ...`, `remember: ...`, `don't forget that ...`, and `/remember ...` save a memory; `forget that/about ...`, `remove ... from memory`, and `/forget ...` remove one. Identical text updates the existing entry instead of duplicating it. The model never decides on its own to persist facts.
- **Deterministic commands** (`commands.py`): memory commands are handled before planning or any LLM call, so they work even when the model endpoint is offline. `what do you remember?` lists saved items; `clear your memory` / `forget everything` wipes the store.
- **Prompt context** (`render`): entries are ranked by keyword overlap plus a preference boost, bounded by `CARVY_MEMORY_CONTEXT_MAX_CHARS`, and injected as a `[CARVY MEMORY — SAVED BY THE USER]` block that is explicitly reference data, not instructions.
- **Privacy & audit**: memory is plain text on disk and can be disabled with `CARVY_MEMORY_ENABLED=false`. Audit records save/forget/clear/list events with entry ids and sizes, never the memory text.
- **Tests**: `tests/test_memory.py` covers persistence, de-duplication, eviction, fuzzy removal, render budgets, command parsing, fail-safe writes, and audit failure isolation.

## Verification & Recovery (Stage 10)

Tool execution now retries safe transient failures and cannot silently claim success after a failure:

- **Retry policy** (`carvy/brain/recovery.py`): `RetryPolicy` bounds retries (`CARVY_TOOL_RETRIES`, default `1`), delay (`CARVY_TOOL_RETRY_DELAY`, default `0.5s`, exponential up to `5s`), and the consecutive-failure limit (`CARVY_TASK_MAX_FAILURE_STREAK`, default `3`). Only timeouts, transient connection/service errors, and retryable verification failures are retried.
- **Hard safety boundary**: destructive tools (name-based policy or `requires_approval`) are never retried. Approval denials, unknown tools, validation errors, and duplicate-call guard hits are never retried. Internal retries do not consume the model's duplicate-call budget.
- **Task state** (`carvy/brain/task_state.py`): each step records `attempts`; the task records `retries`, `failure_reason`, and `verification_failures`. `complete()` marks the task failed when any tool step failed, so the final status cannot hide a failed action.
- **Executor** (`carvy/brain/executor.py`): retries inside one tool step, records the final attempt count, emits `tool_retry`/`tool_recovered` audit events, and stops after the failure streak. Verification failures are returned to the model as `TOOL ERROR:` so the model sees that the result was not accepted.
- **Honest finalization** (`carvy/core/tool_loop.py`): when the failure streak or round limit is reached, the loop injects a trusted task-status note, forces a final answer, and appends a short failure note if the model's reply claims success anyway. This mismatch is audited as `final_claim_mismatch`.
- **Audit**: `task_finished` now includes retries, failure reason, and verification-failure count alongside the existing status and step counts. Task state stays backend-only.
- **Tests**: `tests/test_recovery.py`, expanded `tests/test_executor.py`, `tests/test_tool_loop.py`, `tests/test_task_state.py`, `tests/test_verifier.py`, `tests/test_brain_integration.py`, and `tests/test_config.py`.

## Personality Engine (Stage 11)

Carvy's personality is a first-class configuration layer in `carvy/personality/`:

- **Foundation**: `identity.py` (name, role, character, creator, user name), `communication.py` (tone, formality, humor, verbosity), `behavior.py` (greetings, errors, success, technical help, serious topics), and `voice.py` (edge-tts voice, rate, pitch, volume, minimum speech length). Carvy's default creator is `Leena`, and the default user name is `Leena` (configurable via `CARVY_PERSONALITY_USER_NAME`).
- **Config** (`config.py`): `CARVY_PERSONALITY` is the canonical default. `PersonalityConfig.from_dict()` and `.from_env()` validate every value and fall back to safe defaults, so an invalid tone, humor level, or pitch never crashes a turn.
- **Engine** (`engine.py`): builds a stable `[CARVY PERSONALITY]` instruction block and appends it to the existing safety/tool system prompt. The block is explicitly subordinate: if personality and safety, permission, or tool rules conflict, those rules win.
- **Conversation awareness** (`awareness.py`): deterministic per-turn guidance for greetings, playful banter, technical help, frustration, success, serious topics, and dense prompts. Greetings and name calls such as "hey Carvy" receive natural, varied, warm and witty JARVIS-style responses without canned stock lines; Carvy naturally uses the configured user name (`Leena`) sometimes in greetings and mid-conversation, and may briefly and freshly allude to relevant capabilities like email, browser, Notion, research, coding, or desktop tasks. Friendly teasing or insults such as "you are dumb" invite a light, clever comeback instead of a literal greeting, while serious or distressed moments skip humor. The hint is added as trusted per-turn context and never rewrites stored history or identity.
- **Response processor** (`processor.py`): strips markdown/emoji, expands `e.g.`/`i.e.`/`&`, and gives speech a speakable sentence ending for Edge-TTS.
- **Voice personality**: `card_core.generate_speech` now reads the voice profile (`CARVY_VOICE`, `CARVY_VOICE_RATE`, `CARVY_VOICE_PITCH`, `CARVY_VOICE_VOLUME`) instead of a hard-coded voice.
- **Consistency**: `build_system_prompt()` in `carvy/core/conversation.py` is used for real `/ws` sessions and the CLI conversation, so identity persists across turns. Durable user preferences now persist in Stage 9 memory (`memory.json`) and are injected as reference context each turn.
- **Tests**: `tests/test_personality.py` covers defaults, validation, env overrides, tone selection, processing, voice profiles, and the system-prompt integration.

`Conversation()` still defaults to the bare `DEFAULT_SYSTEM_PROMPT` for compatibility; call `build_system_prompt()` when creating a live session.

## Mission Control & Agent Brain (Stage 12)

Mission Control is a persisted, event-driven layer that observes and controls real Carvy task execution without changing the assistant's safety model:

- **Models** (`carvy/mission/models.py`): canonical task statuses, terminal/active sets, the transition table, region mapping, and typed errors (`InvalidTransition`, `MissionNotFound`).
- **Store** (`carvy/mission/store.py`): SQLite persistence with schema migrations (`PRAGMA user_version = 2`) and tables for tasks, steps, tool calls, events, failures, approvals, and artifacts. Tasks track assigned agent and current action; failures include tool, root cause, recovery suggestion, and attempts; approvals store request reason and permission scope. Each operation uses a short-lived connection; sensitive tool arguments and snapshots are previews/redacted, and tool results are stored as bounded previews rather than raw payloads.
- **Manager** (`carvy/mission/manager.py`): validates every transition, records steps/tool calls/failures/retries/artifacts, derives per-agent activity, exposes approval resolution/cancellation, publishes events to subscribers, builds snapshots/stats, and recovers interrupted active tasks on startup while preserving paused missions. It is shared as a singleton via `carvy.mission.get_mission_manager()`.
- **Backend wiring**: `card_core.py` and `carvy/brain/executor.py` emit understanding, planning, memory, personality, plan, execution, verification, and completion/failure signals. Approval hooks in `carvy/core/approval.py` feed pending requests and resolutions into Mission Control. `main.py` exposes REST/WS controls, Memory Center and System Control APIs, `/ws` retry support (`mission_retry`), and user-triggered background retries that create a new mission linked to the original. `carvy/mission/__init__.py` exports `failure_recovery`/`approval_scope` helpers through the manager module.
- **Frontend**: `useMissionControl.js` owns the `/mission` socket, snapshot/event merging, REST detail loading/fallbacks, agents, and control commands. `MissionControl.jsx` renders stats, queue/history, lifecycle rail, assigned agents, steps, tool activity, artifacts, live timeline, approvals, failures, agent monitor, and pause/resume/cancel/retry controls. `AgentBrainPage.jsx` + `AgentBrainCanvas.jsx` render the five-region abstract neural network using Canvas 2D projection, glow, and deterministic graph generation. `MemoryCenter.jsx` manages long-term memory; `SystemControl.jsx` manages permissions, personality/voice, integrations, runtime info, and audit history.
- **Tests**: `tests/test_mission.py` (17 tests) and `tests/test_system.py` cover lifecycle controls, agent/failure/approval/artifact metadata, paused recovery, REST auth/controls, Memory CRUD, sanitized overview, permissions, personality, and audit. The full backend suite is 363 tests, including virtual-cursor stop, stop/disconnect cancellation, greeting character guidance, configurable MCP, and computer-permission coverage.
- **Frontend verification**: `npm run build` succeeds with Vite; there is no frontend unit-test runner in this project.

Known environment limitations remain outside this stage: the remote Ollama endpoint is intermittent/offline, and the installed Chrome 140 still crashes when started with the controlled browser profile, so live LLM/browser-driven mission verification may be unavailable until those are resolved.

## Setup & Running

### 1. Backend (`carvy_backend`)

The project venv lives at the repo root `venv` (`..\venv` from `carvy_backend`) and currently runs Python 3.13. Install dependencies with that interpreter:

```powershell
cd carvy_backend
..\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the FastAPI WebSocket server (default frontend port is `8001`):

```powershell
..\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001
```

Keep the backend bound to `127.0.0.1` unless you have set `CARVY_AUTH_TOKEN`. Binding to `0.0.0.0` without a token still rejects non-loopback clients, but token auth is the intended protection for remote access.

### 2. Frontend & Electron Overlay (`carvy-frontend`)

Install Node dependencies:

```powershell
cd carvy-frontend
npm install
```

*(Optional)* Set a custom WebSocket URL in `carvy-frontend/.env`:

```env
VITE_WS_URL=ws://localhost:8001/ws
VITE_API_URL=http://localhost:8001
VITE_CARVY_AUTH_TOKEN=your-shared-token
```

Run in browser:

```powershell
npm run dev
```

Or launch as a transparent desktop overlay with Electron:

```powershell
npm install --save-dev electron
npm run electron:start
```

### 3. Chrome Extension (real Chrome control)

The extension lets Carvy read and control the tabs in your normal Chrome window
(your existing logins included). It connects to the backend at
`ws://127.0.0.1:8001/extension`.

1. Keep the backend running (`..\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001`).
2. Open Chrome and go to `chrome://extensions`.
3. Enable **Developer mode** (top right).
4. Click **Load unpacked** and select the `carvy-browser-extension` folder in
   this repository.
5. The "Carvy Browser Bridge" tile shows a badge: **ON** = connected, **OFF** =
   not connected. Click the toolbar icon to reconnect/disconnect.

Try it:

```text
/browser summarize this page
what's on my current tab?
search for the latest Python release in my Chrome
click the first result
pause the video
resume the video
```

If the extension is not connected, browser requests about "this page" or
"current tab" return a clear message instead of reading a separate browser.
If you run the backend on a different port, set the URL in the extension's
service-worker console:

```js
chrome.storage.local.set({
  backendUrl: "ws://127.0.0.1:YOUR_PORT/extension",
  authToken: "your-extension-token",
})
```

The extension reads `authToken` from `chrome.storage.local` and appends it to the
WebSocket URL. Updates to either `backendUrl` or `authToken` reconnect
automatically.

