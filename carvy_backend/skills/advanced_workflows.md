---
name: advanced_workflows
description: YouTube search vs play rules, best-video selection, email automation, uploads, and multi-step workflows.
triggers: youtube, video, play, watch, gmail, email, mail, upload, attach, file, workflow
mode: tools
---

# Advanced Workflows Skill

Backend: use the `chrome_*` tools to control the user's real Chrome in their
current active tab (only pass `new_tab=true` when they explicitly ask for one).
When Chrome is closed or the extension is still reconnecting, navigation tools
automatically launch Chrome with the requested page and bring it to the front.

## YouTube: open vs search vs play

1. **"Open YouTube"** without a topic → `chrome_open_url("https://www.youtube.com")`
   (or `open_website`); do not search or auto-play.
2. **Search/find/show/recommend videos** → call
   `chrome_youtube_search_and_play(query=..., play=false)`. The backend collects
   candidates, ranks them by relevance and available quality signals, and returns
   the ranked shortlist. Do not auto-play.
3. **Play/watch the best/first video** → call
   `chrome_youtube_search_and_play(query=..., play=true)`. The backend selects
   the top-ranked candidate, opens it, starts playback, and verifies the player.
4. **"Find and play the best ..."** is a play request: research/rank first, then
   play the winner. If playback fails, try the next candidate.
5. Afterward verify with `chrome_get_active_tab` / `chrome_read_page` and report
   the observed title, URL, and whether playback started.
6. **Pause/play/resume/mute/seek the current video** → call
   `chrome_control_video(action=...)` on the user's current Chrome tab. Use
   `toggle` for "pause or play", `pause`, `play`, `mute`, `unmute`, `seek`
   (seconds), or `fullscreen`. Verify the returned `paused`/`muted` state before
   responding. Do not tell the user you cannot control playback.

## Email automation (Gmail)

Open Gmail, inspect/search emails, and always require approval before sending,
replying, deleting, or changing mailbox state.

## File uploads

Use `upload_file(selector, file_path)` only when the user supplies the file path
and explicitly asks to upload/attach it.

## Multi-step workflows

Chain tools step by step, verify each page-changing action, and confirm before
irreversible actions. Never close the browser unless explicitly asked.
