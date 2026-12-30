---
name: form_filling
description: Identify form fields, fill them from the user's request and saved profile, and require approval before submission.
triggers: fill, form, register, registration, signup, sign up, login, apply, application, submit, profile, enter details
mode: tools
---

# Form Filling Skill

Backend: if `chrome_*` tools are available, use `chrome_get_active_tab`,
`chrome_inspect_form_fields`, `chrome_fill_form`, `chrome_read_page` on the
user's real Chrome. Otherwise use the Playwright form tools.

1. **Inspect first.** Open the target form and inspect all visible inputs,
   textareas, selects, checkboxes, and submit buttons. Identify each field's
   label, name, type, placeholder, and required state.
2. **Use the user's saved profile.** The memory/profile block may contain the
   user's name, email, phone, location, work, education, skills, links, and
   preferences. Map them to matching fields.
3. **Never invent personal data.** If a required value is missing, ask the user
   for that field. Never fabricate credentials, payment details, or government
   IDs.
4. **Fill without submitting.** Fill available fields and avoid pressing Enter or
   clicking Submit. Summarize exactly what was entered.
5. **Mandatory approval before submission.** NEVER click Submit, Register, Sign
   Up, Send, Apply, or Purchase automatically. Explicitly ask the user for
   approval and wait.
