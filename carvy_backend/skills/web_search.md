---
name: web_search
description: Search the web, gather multiple sources, rank the best matches, and synthesize verified findings.
triggers: search, google, find, lookup, look up, latest, news, compare, across multiple, websites, research, best, top, recommend
mode: tools
---

# Web Search & Research Skill

Backend: use `chrome_search_web`, `chrome_open_url`, `chrome_read_page`, and
`chrome_extract_links` in the user's real Chrome, reusing their current active
tab unless they ask for a new tab. These tools launch Chrome automatically when
it is closed and bring the browser window to the front.

1. **Clarify the outcome:** search/find/show means return verified results;
   play/open/buy/apply means select and execute.
2. Use `chrome_search_web` / `open_search(query)` to find candidates. For "best"
   or "recommended" requests, collect several candidates instead of trusting the
   first result.
3. Read candidate pages (`chrome_read_page` or `read_page_content`) to verify
   titles, content, dates, and available quality signals. Compare relevance
   first, then source quality, engagement/reviews, recency, and fit.
4. Present a concise answer with the top pick, a one-line reason, and links.
   Never invent ratings, views, prices, or review counts.
5. For multi-website research, open each URL, read it, and cite what you directly
   observed. If a site shows a CAPTCHA or human-verification gate, ask the user
   to complete it in the visible browser.
