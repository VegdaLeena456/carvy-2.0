---
name: computer_control
description: Permissioned control of Windows apps, windows, mouse, keyboard, clipboard, screenshots, volume, brightness, and system settings for explicit user tasks.
triggers: computer, desktop, laptop, mouse, keyboard, click, type, drag, draw, sketch, line, shape, canvas, scroll, screenshot, clipboard, window, menu, file menu, focus, launch, open app, close app, minimize, maximize, notepad, wordpad, calculator, paint, file explorer, settings, vscode, spotify, terminal, powershell, volume, sound, louder, quieter, mute, unmute, brightness, brighter, dimmer, night light, dark mode, lock, sleep, hibernate, restart, shut down
mode: tools
---

# Computer Control Skill

Use these tools only when the user explicitly asks to control the computer and
computer control is enabled in Settings. Safe actions may run with permission;
risky actions require approval. Emergency stop must always be respected.

## Tools

- `computer_list_windows` — inspect open windows.
- `computer_open_app` / `computer_open_path` — open an app, file, folder, or URL.
- `computer_focus_window` — bring a window to the front.
- `computer_move_mouse`, `computer_click`, `computer_drag`, `computer_type`,
  `computer_press_hotkey`, `computer_scroll` — perform desktop actions.
  `computer_drag` draws strokes and drags objects with system mouse input.
- `computer_screenshot` — capture the screen for inspection.
- `computer_clipboard` — read or write clipboard text (sensitive content needs
  care).
- `computer_set_volume` — read volume with `{}`, or change it with `level`
  0-100, relative `delta`, or `muted`.
- `computer_media_control` — play/pause, next/previous track, or stop using
  Windows media keys.
- `computer_set_brightness` — read brightness with `{}`, or change it with
  `level` 0-100 or relative `delta` (for example "increase brightness" without a
  number). If WMI is unavailable on the display, report that clearly.
- `computer_set_night_light` / `computer_set_dark_mode` — toggle Windows
  Night Light or dark mode.
- `computer_open_app`, `computer_close_app`, `computer_focus_window` — manage
  desktop windows. `computer_open_app` also accepts custom installed apps.
- `computer_lock`, `computer_power` — lock, sleep, hibernate, restart, or
  shut down Windows (approval required).
- `computer_file_read` / `computer_file_write` — inspect or change files only
  inside the permitted roots.
- `computer_schedule_reminder`, `computer_list_reminders`, `computer_run_routine`
  — persistent reminders/alarms and saved automation routines.

## Rules

1. **Act on the real machine:** the runtime is Windows. Never ask which
   operating system the user has or ask for prose permission before calling a
   tool; the runtime approval gate handles sensitive actions.
2. **Check before acting:** identify the target window, coordinates, or element
   first. Prefer accessibility/UIA information when available. For relative
   volume or brightness changes, read the current value first when needed.
3. **Stay inside the task:** do not open, close, delete, send, submit, purchase,
   or change settings unless the user asked and approval policy allows it.
4. **Risky actions require approval:** closing apps, deleting/moving files,
   terminal commands, purchases, messages, form submission, credentials, and
   system/security changes.
5. **Emergency stop:** if the user cancels or emergency stop is triggered, stop
   immediately and report what was and was not completed.
6. **Verify:** take a screenshot or re-read window state after important actions.
7. **Paint and canvas apps:** open Paint with `computer_open_app` app `"Paint"`,
   focus its window, take a screenshot to find the canvas, and use
   `computer_drag` from `start_x/start_y` to `end_x/end_y` to draw a line.
   For clicking Paint tools, pass `use_system_input: true` to `computer_click`.
   `computer_drag` and system-input clicks move the real pointer for the action.
8. **Never** control login screens, password managers, payment pages, or other
   sensitive flows without explicit user approval.
