---
name: browser_navigation
description: Open websites, navigate pages, switch/scroll tabs, inspect and verify browser content.
triggers: open, go to, navigate, website, url, page, browse, browser, back, scroll, linkedin, gmail, github, current tab, current page, this page, this tab, my chrome, chrome, read page
mode: tools
---

# Browser Navigation Skill

The `chrome_*` tools control the user's real Chrome, including tabs they are
already logged into. Opening a URL, searching the web, or searching YouTube
automatically launches Chrome if it is closed and foregrounds the Chrome
window. Current-tab reads and controls require the extension to be connected.

## Use the user's real Chrome when asked

- "this page", "current tab", "my Chrome", "what's on my screen" → call
  `chrome_get_active_tab`, then `chrome_read_page`. Do not guess the URL.
- Navigate/act with `chrome_open_url`, `chrome_search_web`, `chrome_click`,
  `chrome_type`, `chrome_press_key`, `chrome_control_video`, `chrome_scroll`,
  `chrome_go_back`, `chrome_switch_tab`, `chrome_list_tabs`, `chrome_extract_links`.
- To pause, play, resume, stop, mute/unmute, seek, or fullscreen the video on
  the current tab, call `chrome_control_video` and verify the returned player
  state. Never claim you cannot control video playback when this tool is present.
- Work in the current active tab by default (`new_tab=false` / omit `new_tab`).
  Only pass `new_tab=true` when the user explicitly asks for a new tab.
- Use `chrome_close_tab` only when the user explicitly asks to close a tab.
- After any page-changing action, call `chrome_read_page` or
  `chrome_get_active_tab` to verify the observed title/URL/content before
  reporting success.
- Only report what you directly observed from tool outputs.

If a current-tab `chrome_*` tool says the extension is not connected, ask the
user to click the Carvy Browser Bridge icon so it turns green, then try again.
Do not pretend you read their tab.

## Playwright fallback when the extension is offline

If the `chrome_*` tools are not present because the extension is disconnected,
Carvy may expose fallback tools on a separate Playwright-controlled Chrome
profile: `open_website`, `open_search`, `youtube_search_and_play`,
`click_element`, `type_text`, `press_key`, `scroll_page`, `go_back`,
`read_page_content`, `inspect_form_fields`, `extract_structured_data`,
`upload_file`, and `close_browser`. Use those exposed fallback tools directly,
verify every page-changing step with `read_page_content`, and never claim the
controlled profile is the user's current Chrome tab.
