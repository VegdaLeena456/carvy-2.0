---
name: best_content_research
description: Research candidates and select the best video, website, article, course, tool, or product for the user's exact intent.
triggers: best, top, recommended, recommend, compare, review, vs, video, videos, youtube, watch, play, article, website, course, tutorial, tool, product, research, find
mode: tools
---

# Best Content Research Skill

Use this skill whenever the user asks for the best, top, recommended, or most
useful result, or asks you to research options before choosing.

## 1. Determine the requested outcome

- **Informational/search request** ("find the best AI video", "recommend a
  course", "compare tools", "show me tutorials"): research and return ranked
  results. Do **not** auto-play or auto-open the winner.
- **Action request** ("play/find and play the best AI video", "open the top
  result"): research, select the winner, and execute it.
- **Open-only request** ("open YouTube"): open the site and stop.

When the request is ambiguous between search and play, prefer search-only and do
not start playback.

## 2. Gather candidates

- For YouTube, use `chrome_youtube_search_and_play` with `play=false` first. It
  returns ranked candidates collected from the user's real Chrome tab.
- For the web, search and inspect multiple result pages or candidate pages using
  the available browser tools. Collect title, URL, source, and available
  quality signals.
- Do not rely on a single search snippet or the first link.

## 3. Rank the candidates

Score relevance to the topic first, then use available signals:

1. Exact fit to the user's topic, level, and constraints.
2. Quality/authority: channel or source reputation, ratings, reviews, useful
   detail, and whether the page actually covers the topic.
3. Engagement: views, likes, citations, or other available evidence.
4. Recency when the topic is time-sensitive.
5. Practical fit: duration, difficulty, accessibility, or format.

Never invent metrics. If metadata is missing, say what is known and avoid
pretending it was measured.

## 4. Respond or execute

- Search-only: give a concise ranked shortlist (usually 3–5 items) with a
  one-line reason and a link for each; identify the top pick.
- Play/open: select the highest-ranked candidate, open or play it with the
  browser tool, then verify the active page/video state. If playback or loading
  fails, try the next candidate.

## 5. Verify and report

- After browser actions, re-read the active tab and report the observed title
  and URL. State whether playback actually started when the user asked to play.
