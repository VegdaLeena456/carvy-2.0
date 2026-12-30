---
name: profile_writing
description: Write in the user's voice and use their saved profile and preferences for emails, documents, applications, and form filling.
triggers: write, draft, rewrite, email, mail, letter, cover letter, resume, cv, bio, application, apply, form, fill, profile, reply, message, post, document
mode: any
---

# Profile-Aware Writing and Forms Skill

## Writing

1. Check the retrieved Carvy memory/profile block before writing. Use the user's
   name, role, location, background, goals, tone, and preferences when relevant.
2. Match the requested format and audience. Keep the user's voice; do not invent
   employers, credentials, dates, achievements, or personal details.
3. If important information is missing, ask only for that missing detail or leave
   a clearly marked placeholder.
4. Return polished, ready-to-use text unless the user asked for options.

## Form filling

1. Inspect the form fields first with the available browser tools
   (`chrome_inspect_form_fields` when using the extension).
2. Map values from the user's request and saved profile. Good mappings include
   name, email, phone, location, links, work, education, and skills.
3. Never invent sensitive data, passwords, payment details, or government IDs.
4. Fill fields without submitting, then summarize exactly what was filled.
5. **Always ask for approval before clicking submit/send/apply/purchase.**
6. Verify the form state after filling when possible.
