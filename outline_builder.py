"""
OUTLINE BUILDER — Automated V6.1 Two-Stage Pipeline
=====================================================
Mirrors the exact AI Studio workflow:

  STAGE 1 — ANALYSIS (visible, approve before proceeding):
    → SerpAPI fetches SERP JSON
    → Scrape top 5 competitor URLs for headings
    → Gemini runs full data distillation:
        - Primary searcher intent
        - Key user pain points (exhaustive, all 5 lenses)
        - Non-negotiable key concepts
        - Content gaps competitors missed
    → You review and approve (or edit)

  STAGE 2 — OUTLINE (only after your approval):
    → Gemini builds skyscraper outline from approved distillation
    → Meta title generated independently (no competitor copying)
    → Compliance validation + auto-fix loop
    → Full outline displayed
    → Feedback mode: refine iteratively

Goal: Beat every competitor by exhaustively satisfying reader intent.

Usage:
  export OPENROUTER_API_KEY="your_key"
  export SERPAPI_KEY="your_key"
  python outline_builder.py
"""

import os
import re
import sys
import json
import time
import requests
from datetime import datetime
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from dotenv import load_dotenv
load_dotenv()

try:
    from outline_compliance import (
        validate_brief, print_validation_report,
        build_rewrite_prompt, parse_brief
    )
    VALIDATOR_AVAILABLE = True
except ImportError:
    VALIDATOR_AVAILABLE = False
    print("⚠️  outline_compliance.py not found — validation disabled")

# ============================================================================
# CONFIG
# ============================================================================

GEMINI_API_KEY     = os.getenv("GEMINI_API_KEY")
SERPAPI_KEY        = os.getenv("SERPAPI_KEY")
AI_MODEL           = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_API_URL     = f"https://generativelanguage.googleapis.com/v1beta/models/{AI_MODEL}:generateContent"
SCRAPE_TIMEOUT     = 15
MAX_COMPETITORS    = 5
FALLBACK_URL       = "https://r.jina.ai/"

SKIP_DOMAINS = {
    "reddit.com","quora.com","facebook.com","twitter.com",
    "instagram.com","youtube.com","tiktok.com","pinterest.com",
    "wikipedia.org","cdc.gov","nih.gov","who.int",
    "medlineplus.gov","pubmed.ncbi.nlm.nih.gov"
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


# ============================================================================
# UTILITY: AI CALL (Google Gemini API — direct, free tier)
# ============================================================================

def _build_gemini_url(model_name):
    """Build Gemini API URL for a given model."""
    return f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"


def call_ai(system_prompt, user_message, temperature=0.2, max_tokens=8192):
    """Call Google Gemini API directly with automatic retry and model fallback."""
    body = {
        "contents": [
            {"role": "user", "parts": [{"text": user_message}]}
        ],
        "systemInstruction": {
            "parts": [{"text": system_prompt}]
        },
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
    }

    # Try primary model, then fallback if rate-limited
    models_to_try = [AI_MODEL]
    if AI_MODEL != "gemini-2.5-flash-lite":
        models_to_try.append("gemini-2.5-flash-lite")

    for model in models_to_try:
        url = _build_gemini_url(model)
        is_fallback = (model != AI_MODEL)

        for attempt in range(4):  # 4 attempts per model
            try:
                r = requests.post(
                    url,
                    headers={"Content-Type": "application/json"},
                    json=body,
                    timeout=180
                )
                r.raise_for_status()
                data = r.json()
                result = data["candidates"][0]["content"]["parts"][0]["text"]
                if is_fallback:
                    print(f"   ℹ️  Used fallback model: {model}")
                return result
            except Exception as e:
                is_rate_limit = False
                wait_time = 10
                detail = ""
                try:
                    err_body = r.json().get("error", {})
                    detail = err_body.get("message", "")
                    if r.status_code == 429:
                        is_rate_limit = True
                        retry_match = re.search(r'retry in ([\d.]+)s', detail)
                        if retry_match:
                            wait_time = int(float(retry_match.group(1))) + 3
                        else:
                            wait_time = 45
                except:
                    pass

                if is_rate_limit and attempt < 3:
                    print(f"   ⏳ Rate limited ({model}) — waiting {wait_time}s (attempt {attempt+1}/4)...")
                    time.sleep(wait_time)
                elif not is_rate_limit and attempt < 3:
                    print(f"   ⚠️  Attempt {attempt+1} failed ({e}) — retrying in 5s...")
                    time.sleep(5)
                else:
                    if is_rate_limit and not is_fallback and len(models_to_try) > 1:
                        print(f"   ⚠️  {model} rate limited after 4 attempts — trying fallback model...")
                        break  # Break inner loop to try fallback model
                    elif is_rate_limit:
                        return f"ERROR: Rate limited on all models. Wait 1-2 minutes and try again."
                    else:
                        return f"ERROR: {e}"

    return "ERROR: All models exhausted. Wait 1-2 minutes and try again."


# ============================================================================
# STEP 1: SERPAPI
# ============================================================================

def fetch_serp(topic, location="United States"):
    print(f"\n🔍 Fetching SERP data for: '{topic}'")
    params = {
        "q": topic, "location": location,
        "hl": "en", "gl": "us", "google_domain": "google.com",
        "num": 10, "api_key": SERPAPI_KEY, "engine": "google",
    }
    try:
        r = requests.get("https://serpapi.com/search", params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        print(f"   ✅ {len(data.get('organic_results',[]))} organic results, "
              f"{len(data.get('related_questions',[]))} PAA questions")
        return data
    except Exception as e:
        print(f"   ❌ SerpAPI error: {e}")
        sys.exit(1)


# ============================================================================
# STEP 2: COMPETITOR SCRAPING
# ============================================================================

def extract_competitors(serp_data):
    competitors = []
    for result in serp_data.get("organic_results", []):
        url   = result.get("link", "")
        title = result.get("title", "")
        if not url:
            continue
        domain = urlparse(url).netloc.lower().replace("www.", "")
        if not any(b in domain for b in SKIP_DOMAINS):
            competitors.append({"url": url, "title": title, "domain": domain})
        if len(competitors) >= MAX_COMPETITORS:
            break
    print(f"\n🎯 Competitors identified: {len(competitors)}")
    for c in competitors:
        print(f"   • {c['domain']} — {c['title'][:65]}")
    return competitors


def scrape_headings_primary(url):
    r = requests.get(url, headers=HEADERS, timeout=SCRAPE_TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.content, "lxml")
    return [
        {"level": tag.name.upper(), "text": tag.get_text(separator=" ", strip=True)}
        for tag in soup.find_all(["h1","h2","h3","h4"])
        if len(tag.get_text(strip=True)) > 3
    ]


def scrape_headings_fallback(url):
    r = requests.get(f"{FALLBACK_URL}{url}", headers={"Accept":"text/plain"}, timeout=30)
    r.raise_for_status()
    headings = []
    for line in r.text.split("\n"):
        line = line.strip()
        for prefix, level in [("#### ","H4"),("### ","H3"),("## ","H2"),("# ","H1")]:
            if line.startswith(prefix):
                headings.append({"level": level, "text": line[len(prefix):].strip()})
                break
    return headings


def scrape_competitor(comp):
    url, domain = comp["url"], comp["domain"]
    print(f"\n   📄 Scraping: {domain}")
    try:
        h = scrape_headings_primary(url)
        if h:
            print(f"      ✅ Primary: {len(h)} headings")
            return {"url": url, "domain": domain, "headings": h}
    except Exception as e:
        print(f"      ⚠️  Primary failed ({type(e).__name__}) — trying fallback...")
    try:
        h = scrape_headings_fallback(url)
        if h:
            print(f"      ✅ Fallback (Jina): {len(h)} headings")
            return {"url": url, "domain": domain, "headings": h}
        print(f"      ❌ Fallback returned nothing — skipping")
    except Exception as e:
        print(f"      ❌ Fallback failed ({type(e).__name__}) — skipping")
    return {"url": url, "domain": domain, "headings": []}


def scrape_all_competitors(competitors):
    print(f"\n🕷️  SCRAPING {len(competitors)} COMPETITORS...")
    results = [scrape_competitor(c) for c in competitors]
    time.sleep(1)
    successful = sum(1 for r in results if r["headings"])
    print(f"\n   📊 Successfully scraped: {successful}/{len(competitors)}")
    return results


def format_competitor_log(scraped):
    log = ""
    for comp in scraped:
        if not comp["headings"]:
            log += f"\n### {comp['url']}\n[Failed to scrape]\n"
            continue
        log += f"\n### {comp['url']}\n"
        for h in comp["headings"]:
            indent = {"H1":"","H2":"  ","H3":"    ","H4":"      "}.get(h["level"],"")
            log += f"{indent}{h['level']}: {h['text']}\n"
    return log


def format_serp_summary(serp_data):
    summary = ""
    for q in serp_data.get("related_questions", []):
        summary += f"PAA: {q.get('question','')}\n"
    for r in serp_data.get("related_searches", []):
        summary += f"RELATED: {r.get('query','')}\n"
    ab = serp_data.get("answer_box", {})
    if ab:
        summary += f"FEATURED SNIPPET: {ab.get('answer', ab.get('snippet',''))}\n"
    return summary


# ============================================================================
# STAGE 1: DATA DISTILLATION PROMPT
# ============================================================================

STAGE1_SYSTEM = """You are running STAGE 1 of the OUTLINE BUILDER V6.1 pipeline.

Your job: analyse the SERP data and competitor structures, then produce a
DATA DISTILLATION REPORT that will be the sole foundation of a skyscraper outline.

THE GOAL: Build an outline that BEATS every competitor by exhaustively satisfying
reader intent. Google rewards complete semantic coverage — not keyword matching.
The reader should finish this article with EVERY question about the topic answered.

CRITICAL OUTPUT RULE: Do NOT re-list or echo the competitor headings back.
The raw headings are already provided in the user message. Your job is to
ANALYZE them and produce INSIGHTS — not to copy them into your output.
Every token of your output must be original analysis.

EXECUTE THIS ANALYSIS NOW — go directly to your insights:

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SECTION 1 — COMPETITOR PATTERN ANALYSIS
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
DO NOT list out individual competitor headings. Instead, provide ONLY:
- Topics appearing in 3+ competitors (non-negotiable, must cover)
- Dominant narrative structure used by top competitors
- Depth level: are they surface, moderate, or deep?
- What they ALL do well — and what they ALL miss

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SECTION 2 — MASTER TOPIC LEDGER
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
A flat, de-duplicated, CONCISE list of unique topics synthesized from:
- All competitor headings (H1-H4)
- All PAA questions
- All related searches
Each entry should be a SHORT topic phrase (not a full heading). Remove
duplicates and near-duplicates. Aim for 20-40 unique topics max.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SECTION 3 — DATA DISTILLATION REPORT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

PRIMARY SEARCHER INTENT:
One precise sentence: what is this person trying to achieve or understand?

KEY USER PAIN POINTS — use all 5 lenses, be exhaustive and specific:

  LENS A — IMMEDIATE REALITY:
  What stressed question do they have right NOW? What do they need to know
  tonight? What action do they need to take tomorrow? What misconceptions
  are driving their search? Be specific — not generic.

  LENS B — LONG-TERM JOURNEY:
  What practical/logistical hurdles will they face over weeks and months?
  Navigating medical systems, managing ongoing treatment, finding the right
  specialist, insurance/cost concerns, monitoring progress?

  LENS C — HOLISTIC & HUMAN ANGLE:
  What are the unspoken fears? Impact on relationships, work, identity?
  Caregiver burden? Emotional toll of living with this condition?
  Stigma? What do they feel embarrassed to ask their doctor?

  LENS D — PROFESSIONAL STANDARD:
  What would a doctor or therapist need to see to recommend this article?
  Nuanced complexities? Co-occurring conditions? When standard treatments
  fail? Edge cases? What distinguishes expert guidance from generic advice?

  LENS E — EMPOWERMENT & ACTIONABILITY:
  What specific tools, checklists, or frameworks embedded in the article
  would make it indispensable? Be concrete:
  e.g. "Questions to ask your doctor about iron levels"
  e.g. "Symptom diary template for tracking anemia vs anxiety episodes"
  e.g. "Step-by-step guide to reading your CBC results"

NON-NEGOTIABLE KEY CONCEPTS:
Topics appearing in 3+ competitors that are central to user intent.
Their absence = content failure. List each with a brief note on why.

CONTENT GAPS — WHAT COMPETITORS MISSED:
This is the skyscraper advantage. Be specific and detailed.
For each gap:
  • What is the gap
  • Why the reader desperately needs it
  • What depth/angle would fully satisfy them
These must be SPECIFIC missing subtopics — not generic observations.
Aim for 8-12 strategic gaps. Group related minor points together
rather than listing every individual symptom, scenario, or variation
as a separate gap. Each gap should be substantial enough to warrant
its own section in an article — not a single bullet point."""


def run_stage1_distillation(topic, serp_data, competitor_log, serp_summary):
    print(f"\n{'='*70}")
    print(f"🔬 STAGE 1 — DATA DISTILLATION")
    print(f"   Analysing {len(competitor_log.split(chr(10)))} lines of competitor data...")
    print(f"   Running all 5 intent lenses...")
    print(f"   (30-60 seconds)")
    print(f"{'='*70}")

    # Extract only useful SERP signals — not the full JSON blob
    paa_list = "\n".join(f"- {q.get('question','')}"
                         for q in serp_data.get("related_questions", []))
    related_list = "\n".join(f"- {r.get('query','')}"
                             for r in serp_data.get("related_searches", []))
    organic_titles = "\n".join(
        f"- {r.get('title','')}: {r.get('snippet','')[:120]}"
        for r in serp_data.get("organic_results", [])[:10]
    )
    ab = serp_data.get("answer_box", {})
    featured = ab.get("answer", ab.get("snippet", "")) if ab else ""

    user_message = f"""TOPIC: {topic}

=== PEOPLE ALSO ASK ===
{paa_list or "(none)"}

=== RELATED SEARCHES ===
{related_list or "(none)"}

=== TOP 10 ORGANIC TITLES + SNIPPETS ===
{organic_titles}

=== FEATURED SNIPPET ===
{featured or "(none)"}

=== COMPETITOR STRUCTURE LOG (headings extracted from top 5) ===
{competitor_log}

IMPORTANT: Do NOT re-list these headings in your output. Analyze them
and produce original insights only. Go directly to your analysis.

Run the full Stage 1 analysis. Be exhaustive on content gaps — these are
the difference between an outline that just covers the topic and one that
dominates the SERP."""

    raw = call_ai(STAGE1_SYSTEM, user_message, temperature=0.2, max_tokens=8192)
    if raw.startswith("ERROR"):
        return raw

    # Strip any Gemini preamble before the first real section header
    # e.g. "Okay, I've analyzed..." or "Sure! Here's the report:"
    preamble_match = re.search(r'(SECTION 1|━{3,}|\*\*SECTION)', raw)
    if preamble_match and preamble_match.start() > 0:
        stripped = raw[preamble_match.start():]
        if len(stripped) > 200:
            raw = stripped

    return raw


# ============================================================================
# STAGE 1 DISPLAY + APPROVAL
# ============================================================================

def display_and_approve_distillation(distillation, topic):
    print(f"\n{'='*70}")
    print(f"📊 STAGE 1 — DATA DISTILLATION REPORT")
    print(f"{'='*70}\n")
    print(distillation)
    print(f"\n{'='*70}")
    print(f"Options:")
    print(f"  [Enter]  → Approve — proceed to outline")
    print(f"  e        → Edit distillation before proceeding")
    print(f"  r        → Re-run Stage 1 analysis")
    print(f"  q        → Quit")
    print(f"{'='*70}")

    while True:
        choice = input("\nYour choice: ").strip().lower()

        if not choice:
            print("\n✅ Approved. Building outline...")
            return distillation

        elif choice == "r":
            print("\n🔄 Re-running Stage 1...")
            return None

        elif choice == "q":
            sys.exit(0)

        elif choice == "e":
            print("\nPaste your edited distillation.")
            print("Type END on its own line when done:")
            lines = []
            while True:
                line = input()
                if line.strip().upper() == "END":
                    break
                lines.append(line)
            edited = "\n".join(lines).strip()
            return edited if edited else distillation

        else:
            print("Press Enter, 'e', 'r', or 'q'.")


# ============================================================================
# META TITLE GENERATION
# ============================================================================

META_TITLE_SYSTEM = """You are a specialist meta title writer following the V6.1 Four-Stage Protocol.

STAGE 1 — QUERY DECONSTRUCTION:
What is the literal query? What is the UNSPOKEN question behind it?
For health: "Is this connected?", "Am I at risk?", "What can I do?"

STAGE 2 — STRATEGIC PROMISE:
Dual promise: what the article IS + what it DOES for the reader.

STAGE 3 — ASSEMBLY:
Lead with topic keywords. Append dual promise. Count every character.
Target: EXACTLY 50-60 characters including spaces and punctuation.

STAGE 4 — AUDIT:
[ ] Mirrors user's internal question?
[ ] Clinical/expert tone (not salesy)?
[ ] Instantly clear in under 2 seconds?
[ ] EXACTLY 50-60 chars? (count again)
[ ] NOT copied from any competitor title?

Return ONLY this JSON, nothing else:
{"title": "Your Title Here", "chars": 52, "rationale": "Why this works"}"""


def generate_meta_title(topic, serp_data, competitor_log, distillation):
    comp_titles = [
        f"  - {r.get('title','')}"
        for r in serp_data.get("organic_results", [])[:5] if r.get("title")
    ]
    paa = [q.get("question","") for q in serp_data.get("related_questions", [])]

    # Extract intent line from distillation
    intent_line = ""
    lines = distillation.split("\n")
    for i, line in enumerate(lines):
        if "primary searcher intent" in line.lower():
            for l in lines[i+1:]:
                if l.strip() and not l.startswith("━"):
                    intent_line = l.strip()
                    break
            break

    user_message = f"""TOPIC: {topic}

PRIMARY SEARCHER INTENT:
{intent_line}

COMPETITOR TITLES — DO NOT COPY OR ECHO:
{chr(10).join(comp_titles)}

PAA QUESTIONS (intent signals):
{chr(10).join(f"  - {q}" for q in paa)}

Generate an original high-CTR meta title.
- EXACTLY 50-60 characters (count every space)
- Does NOT copy any competitor title above
- Leads with topic keywords
- No question mark format
- No power words (ultimate, complete, amazing, comprehensive)
Return ONLY the JSON."""

    print(f"\n🎯 Generating original meta title...")
    best_title, best_dist = None, 999

    for attempt in range(2):  # 2 attempts max to conserve API budget
        raw = call_ai(META_TITLE_SYSTEM, user_message,
                      temperature=0.3, max_tokens=1000)
        if raw.startswith("ERROR"):
            continue
        try:
            # Strip code fences, preamble text, etc.
            cleaned = re.sub(r'```json\s*|```\s*', '', raw).strip()
            # Try to extract JSON from anywhere in the response (DOTALL for multi-line)
            json_match = re.search(r'\{.*?\}', cleaned, re.DOTALL)
            if json_match:
                cleaned = json_match.group(0)
            data = json.loads(cleaned)
            title = data.get("title", "").strip()
            chars = len(title)
            print(f"   Attempt {attempt+1}: '{title}' ({chars} chars)")
            if 50 <= chars <= 60:
                print(f"   ✅ Accepted")
                return title
            d = abs(chars - 55)
            if d < best_dist:
                best_dist, best_title = d, title
        except Exception as e:
            # Last resort: try to extract a quoted title from the raw text
            title_match = re.search(r'"title"\s*:\s*"([^"]+)"', raw)
            if title_match:
                title = title_match.group(1).strip()
                chars = len(title)
                print(f"   Attempt {attempt+1} (regex): '{title}' ({chars} chars)")
                if 50 <= chars <= 60:
                    print(f"   ✅ Accepted")
                    return title
                d = abs(chars - 55)
                if d < best_dist:
                    best_dist, best_title = d, title
            else:
                print(f"   ⚠️  Parse error: {e}")
                print(f"      Raw response: {raw[:150]}...")
        time.sleep(2)

    if best_title:
        print(f"   ⚠️  Best: '{best_title}' ({len(best_title)} chars)")
        return best_title
    # Topic-aware fallback instead of generic template
    fallback = f"{topic.title()}: How It Works and What to Expect"[:60]
    print(f"   ⚠️  Fallback: '{fallback}'")
    return fallback


# ============================================================================
# STAGE 2: OUTLINE GENERATION
# ============================================================================

STAGE2_SYSTEM = """You are running STAGE 2 of the OUTLINE BUILDER V6.1 pipeline.

You have an approved DATA DISTILLATION REPORT. Your job is to build a
SKYSCRAPER OUTLINE that covers the topic better than any competitor.

SKYSCRAPER STANDARD:
- Cover all non-negotiable concepts from the distillation
- Address key content gaps from the distillation
- Consolidate related minor points as body text — NOT as separate headings
- Prioritize reader clarity over exhaustive heading coverage
- Narrative flow: What → Why → Who is at risk → How to diagnose →
  How to treat → Deeper context → Practical tools → Long-term → Action

ANTI-BLOAT MANDATE (CRITICAL — read carefully):
The outline must be LEAN and FOCUSED. Every heading must earn its place.

RULES:
- H4s are ONLY for genuinely distinct subtopics that need their own
  multi-paragraph section. Individual items (symptoms, foods, vitamins,
  medications) belong as body text bullet points, NOT headings.
- FORBIDDEN H4 patterns:
  × Single symptoms as H4s (e.g., "Fatigue and weakness", "Headaches")
  × Formulaic pairs repeated across H3s (e.g., every type gets
    "H4: Symptoms" + "H4: Treatment" — this is template padding)
  × Individual items from a list (e.g., "H4: Vitamin C", "H4: Zinc")
- If an H3 has fewer than 3 paragraphs of content, it does NOT need H4s.
- Think: "Would a writer create a separate section for this, or would
  they cover it as a paragraph or bullet list within the parent section?"

ANTI-BLOAT EXAMPLE — what NOT to do vs what TO do:

  WRONG (bloated):
  **H2:** Types of anemia
    - **H3:** Iron-deficiency anemia
      - **H4:** Symptoms of iron deficiency     ← list items as headings
      - **H4:** Treatment for iron deficiency    ← formulaic pair
    - **H3:** B12 deficiency anemia
      - **H4:** Symptoms of B12 deficiency       ← same template repeated
      - **H4:** Treatment for B12 deficiency      ← padding

  RIGHT (lean):
  **H2:** Types of anemia that cause anxiety
    - **H3:** Iron-deficiency anemia and its anxiety link
    - **H3:** Vitamin B12 and folate deficiency
    - **H3:** Anemia of chronic disease
  (Symptoms and treatments for each type are covered as body text
   within each H3 — no H4s needed here.)

HEADING COMPLIANCE (zero tolerance):
- FORBIDDEN verbs: define, explain, understand, show, list
- H1: Title Case (identical to provided meta title)
- H2-H6: Sentence case (first word + proper nouns only)
- Max heading length: 65 characters
- Max 50% of H2s end with "?" — this must be a narrative guide, not FAQ

STRUCTURAL RULES:
- Target 8-10 H2s (absolute max: 10)
- Max 7 H3s per H2
- Max 5 H4s per H3
- Use H4s sparingly — only when a subtopic genuinely needs its own
  multi-paragraph section
- Rule of Two: never exactly 1 H3 under H2, never exactly 1 H4 under H3
- Definitional H2 (What is X?): either 0 H3s OR 2+ specific H3s that add NEW info
  FORBIDDEN under definitional H2: "Defining X", "Understanding X", "What is X?"

REDUNDANCY RULE:
If H2 = "What is X?", then H3s must NOT define or restate X.
They must add specific new information: types, causes, who gets it, risk factors.

META TAG:
- Use provided meta title EXACTLY
- Meta description: 140-160 chars, neutral informative tone, active voice, avoid motivational CTAs, no question start

OUTPUT FORMAT — ONLY this, nothing else:

---
**Meta Title:** [provided title] ([X] chars)
**Meta Description:** [description] ([X] chars)
---

# H1: [Identical to Meta Title]

**H2:** [heading]
  - **H3:** [heading]
    - **H4:** [heading]
    - **H4:** [heading]
  - **H3:** [heading]

**H2:** [heading]

---
**Word Count Target:** [leave blank — calculated by system]
**Primary Keyword:** [keyword]
**Secondary Keywords:** [list]
---"""


def strip_code_fences(text):
    """Remove markdown code fences that Gemini sometimes wraps around output."""
    text = re.sub(r'^```(?:markdown|md|json)?\s*\n?', '', text)
    text = re.sub(r'\n?```\s*$', '', text)
    return text.strip()


def run_stage2_outline(topic, distillation, meta_title):
    today = datetime.now().strftime("%Y-%m-%d")

    user_message = f"""TOPIC: {topic}
DATE: {today}

META TITLE (use exactly as written):
{meta_title}

APPROVED DATA DISTILLATION REPORT:
{distillation}

Build the skyscraper outline now.
Cover all non-negotiable concepts and key content gaps from the distillation.
Minor related points should be consolidated as body text within sections, not separate headings.
Prioritize reader clarity and lean structure over exhaustive heading coverage.
Every heading must earn its place — if it would only contain a sentence or a list item, it belongs as body text."""

    print(f"\n{'='*70}")
    print(f"🏗️  STAGE 2 — BUILDING SKYSCRAPER OUTLINE")
    print(f"   Building from approved distillation...")
    print(f"   (30-60 seconds)")
    print(f"{'='*70}")

    raw = call_ai(STAGE2_SYSTEM, user_message, temperature=0.2, max_tokens=8192)
    return strip_code_fences(raw)


# ============================================================================
# WORD COUNT
# ============================================================================

def calculate_word_count(parsed_brief):
    h2s = sum(1 for l, _ in parsed_brief.headings if l == "H2")
    h3s = sum(1 for l, _ in parsed_brief.headings if l == "H3")
    h4s = sum(1 for l, _ in parsed_brief.headings if l == "H4")
    return round((250 + h2s*100 + h3s*150 + h4s*80) / 50) * 50


def inject_word_count(brief_text, word_count):
    result = re.sub(
        r'\*\*Word Count Target:\*\*.*',
        f'**Word Count Target:** {word_count:,}',
        brief_text
    )
    if "Word Count Target" not in result:
        result = result.rstrip() + f'\n\n**Word Count Target:** {word_count:,}'
    return result


def inject_meta_title(brief, meta_title):
    """Force our pre-generated meta title into the brief, update H1 to match."""
    brief = re.sub(
        r'\*\*Meta Title:\*\*.*',
        f'**Meta Title:** {meta_title} ({len(meta_title)} chars)',
        brief, count=1
    )
    brief = re.sub(
        r'(# H1:\s*)(.+)',
        f'# H1: {meta_title}',
        brief, count=1
    )
    return brief


# ============================================================================
# VALIDATION + FIX LOOP
# ============================================================================

def run_validation_and_fix(brief, meta_title, topic, max_fixes=2):
    brief = inject_meta_title(brief, meta_title)

    if VALIDATOR_AVAILABLE:
        parsed = parse_brief(brief)
        wc = calculate_word_count(parsed)
        brief = inject_word_count(brief, wc)
        print(f"   📊 Word count: {wc:,} words")

    if not VALIDATOR_AVAILABLE:
        return brief

    for fix_num in range(max_fixes + 1):
        result, parsed = validate_brief(brief, topic)
        print_validation_report(result, parsed)

        if result.passed:
            print(f"✅ All compliance checks passed")
            return brief

        if fix_num < max_fixes:
            print(f"\n🔧 Fix attempt {fix_num+1}/{max_fixes} — "
                  f"{len(result.violations)} violations")
            print(f"   Brief only ({len(brief)} chars) — SERP data NOT resent")

            fix_system = STAGE2_SYSTEM + f"""

COMPLIANCE FIX — LOCKED CONSTRAINTS:
- Meta title is LOCKED: "{meta_title}" — do NOT change it
- Fix ONLY the listed violations. Keep everything else identical.
- FORBIDDEN under definitional H2: "Defining X", "Understanding X"
- Max 50% of H2s end with "?" — rephrase questions as declarative headings
- Meta description: 140-160 chars exactly — count every character"""

            brief = call_ai(
                fix_system,
                build_rewrite_prompt(result.violations, brief),
                temperature=0.1,
                max_tokens=8192
            )
            brief = strip_code_fences(brief)
            if brief.startswith("ERROR"):
                print(f"❌ Fix failed: {brief}")
                break

            brief = inject_meta_title(brief, meta_title)
            parsed_fix = parse_brief(brief)
            wc = calculate_word_count(parsed_fix)
            brief = inject_word_count(brief, wc)
            print(f"   📊 Word count: {wc:,} words")
        else:
            print(f"\n⚠️  Max fix attempts reached. "
                  f"{len(result.violations)} violations remain.")

    return brief


# ============================================================================
# CLEAN PLAIN-TEXT FORMATTER (for Google Docs / Word)
# ============================================================================

def format_for_docs(brief_text):
    """Convert markdown outline to clean indented plain text for Google Docs."""
    lines = brief_text.split("\n")
    clean_lines = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped == "---":
            clean_lines.append("")
            continue

        # Meta Title
        m = re.match(r'\*\*Meta Title:\*\*\s*(.+)', stripped)
        if m:
            clean_lines.append(f"Meta Title: {m.group(1).strip()}")
            continue

        # Meta Description
        m = re.match(r'\*\*Meta Description:\*\*\s*(.+)', stripped)
        if m:
            clean_lines.append(f"Meta Description: {m.group(1).strip()}")
            continue

        # Word Count Target
        m = re.match(r'\*\*Word Count Target:\*\*\s*(.+)', stripped)
        if m:
            clean_lines.append(f"Word Count Target: {m.group(1).strip()}")
            continue

        # Primary/Secondary Keywords
        m = re.match(r'\*\*(Primary Keyword|Secondary Keywords):\*\*\s*(.+)', stripped)
        if m:
            clean_lines.append(f"{m.group(1)}: {m.group(2).strip()}")
            continue

        # H1: # H1: Title  or  # Title
        m = re.match(r'^#\s+(?:H1:\s*)?(.+)$', stripped)
        if m and not stripped.startswith("##"):
            clean_lines.append("")
            clean_lines.append(f"H1: {m.group(1).strip()}")
            clean_lines.append("")
            continue

        # H2: **H2:** heading
        m = re.match(r'^\*\*H2:\*\*\s*(.+)$', stripped)
        if m:
            clean_lines.append(f"H2: {m.group(1).strip()}")
            continue

        # H3:   - **H3:** heading
        m = re.match(r'^-\s+\*\*H3:\*\*\s*(.+)$', stripped)
        if m:
            clean_lines.append(f"    H3: {m.group(1).strip()}")
            continue

        # H4:     - **H4:** heading
        m = re.match(r'^-\s+\*\*H4:\*\*\s*(.+)$', stripped)
        if m:
            clean_lines.append(f"        H4: {m.group(1).strip()}")
            continue

        # Fallback: strip bold markers and pass through
        fallback = stripped.replace("**", "").replace("*", "")
        if fallback:
            clean_lines.append(fallback)

    # Collapse multiple blank lines into single blank lines
    result = []
    prev_blank = False
    for line in clean_lines:
        if not line.strip():
            if not prev_blank:
                result.append("")
            prev_blank = True
        else:
            result.append(line)
            prev_blank = False

    return "\n".join(result).strip() + "\n"


# ============================================================================
# SAVE
# ============================================================================

def save_brief(topic, brief, suffix=""):
    os.makedirs("outlines", exist_ok=True)
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r'[^a-zA-Z0-9]', '_', topic.lower())[:40]
    base = f"outline_{slug}_{ts}{suffix}"

    # Save raw markdown version
    md_path = os.path.join("outlines", f"{base}.md")
    md_content = (f"# OUTLINE — {topic}\n"
                  f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                  f"Model: {AI_MODEL}\n\n{brief}")
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(md_content)

    # Save clean plain-text version (for Google Docs / Word)
    txt_path = os.path.join("outlines", f"{base}.txt")
    txt_content = (f"OUTLINE — {topic}\n"
                   f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                   f"Model: {AI_MODEL}\n\n{format_for_docs(brief)}")
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(txt_content)

    print(f"   💾 Markdown: {md_path}")
    print(f"   📄 Clean text (for Docs): {txt_path}")
    return md_path


# ============================================================================
# FEEDBACK LOOP
# ============================================================================

def feedback_targets_title(feedback_text):
    """Detect if user feedback is about the meta title or H1."""
    lower = feedback_text.lower()
    title_signals = ["title", "h1", "meta title", "headline", "the title",
                     "symptoms, causes", "doesn't make sense", "wrong title"]
    return any(s in lower for s in title_signals)


def feedback_loop(brief, meta_title, topic, distillation, filepath):
    current_brief = brief
    current_title = meta_title
    current_path  = filepath
    iteration     = 0

    print(f"\n{'='*70}")
    print(f"💬 FEEDBACK MODE")
    print(f"{'='*70}")
    print(f"  [Enter]       → Accept and exit")
    print(f"  r             → Regenerate (keeps Stage 1 distillation)")
    print(f"  t             → Regenerate meta title only")
    print(f"  Type feedback → AI applies it precisely")
    print(f"{'='*70}")

    while True:
        user_input = input("\nYour feedback (or Enter to accept): ").strip()

        if not user_input:
            print(f"\n✅ Accepted.\n   File: {current_path}")
            break

        elif user_input.lower() == "r":
            print("\n🔄 Regenerating outline from approved distillation...")
            new_brief = run_stage2_outline(topic, distillation, current_title)
            if new_brief.startswith("ERROR"):
                print(f"❌ {new_brief}")
                continue

        elif user_input.lower() == "t":
            print("\n🔄 Regenerating meta title...")
            serp_data_stub = {}  # Title regen from distillation only
            new_title = generate_meta_title(topic, serp_data_stub, "", distillation)
            current_title = new_title
            current_brief = inject_meta_title(current_brief, current_title)
            new_brief = current_brief
            print(f"   New title: '{current_title}'")

        else:
            iteration += 1
            title_change = feedback_targets_title(user_input)

            if title_change:
                print(f"\n🔄 Applying feedback (iteration {iteration}) — title change allowed...")
                title_instruction = (
                    f"The user wants to change the meta title/H1. "
                    f"The current title is: \"{current_title}\". "
                    f"Generate a NEW meta title (50-60 chars) that addresses the user's feedback, "
                    f"then update the H1 to match. The new title must still lead with "
                    f"the topic keywords: \"{topic}\"."
                )
            else:
                print(f"\n🔄 Applying feedback (iteration {iteration})...")
                title_instruction = f"Meta title is locked: \"{current_title}\""

            feedback_prompt = f"""You MUST apply the user's feedback to this outline.
The user is UNHAPPY with the current version. You MUST make visible changes.
DO NOT return the same outline unchanged — that is a failure.

USER FEEDBACK: "{user_input}"

{title_instruction}

RULES TO MAINTAIN:
- H1 = Meta Title (Title Case)
- H2-H6: Sentence case
- No forbidden verbs: define, explain, understand, show, list
- No heading over 65 characters
- Max 10 H2s total
- Rule of Two: no H2 with exactly 1 H3, no H3 with exactly 1 H4
- Max 50% of H2s end with "?"
- Use H4s sparingly — only for genuinely distinct multi-paragraph subtopics

CURRENT OUTLINE:
{current_brief}

Apply the user's feedback. Return the COMPLETE UPDATED outline only. No explanation."""

            new_brief = call_ai(STAGE2_SYSTEM, feedback_prompt,
                                temperature=0.3, max_tokens=8192)
            new_brief = strip_code_fences(new_brief)
            if new_brief.startswith("ERROR"):
                print(f"❌ {new_brief}")
                continue

            # If title was changed, extract the new one from the AI response
            if title_change:
                title_match = re.search(r'\*\*Meta Title:\*\*\s*(.+?)(?:\s*\(\d+ chars\))?$',
                                        new_brief, re.MULTILINE)
                if title_match:
                    current_title = title_match.group(1).strip()
                    print(f"   New title: '{current_title}'")

        # Only lock meta title if this wasn't a title change
        if not (isinstance(user_input, str) and feedback_targets_title(user_input)):
            new_brief = run_validation_and_fix(new_brief, current_title, topic, max_fixes=1)
        else:
            new_brief = run_validation_and_fix(new_brief, current_title, topic, max_fixes=1)

        current_brief = new_brief
        current_path  = save_brief(topic, current_brief, f"_v{iteration+1}")

        print(f"\n{'='*70}")
        print(f"📋 UPDATED OUTLINE")
        print(f"{'='*70}\n")
        print(format_for_docs(current_brief))


# ============================================================================
# MAIN
# ============================================================================

def main():
    print("\n" + "="*70)
    print("📋 OUTLINE BUILDER — V6.1 Two-Stage Pipeline")
    print(f"   Model: {AI_MODEL}")
    print("   Stage 1: Distillation + your approval")
    print("   Stage 2: Skyscraper outline from approved data")
    print("="*70)

    missing = []
    if not GEMINI_API_KEY:
        missing.append('GEMINI_API_KEY in .env file')
    if not SERPAPI_KEY:
        missing.append('SERPAPI_KEY in .env file')
    if missing:
        print("\n❌ Missing API keys:")
        for m in missing:
            print(f"   {m}")
        sys.exit(1)

    print("\nEnter the article topic:")
    topic = input("Topic: ").strip()
    if not topic:
        sys.exit(1)

    location = input("\nSearch location (Enter for 'United States'): ").strip()
    if not location:
        location = "United States"

    print(f"\n{'='*70}")
    print(f"🚀 PIPELINE: {topic}")
    print(f"{'='*70}")

    # Data gathering
    serp_data      = fetch_serp(topic, location)
    competitors    = extract_competitors(serp_data)
    if not competitors:
        print("❌ No competitors found.")
        sys.exit(1)
    scraped        = scrape_all_competitors(competitors)
    competitor_log = format_competitor_log(scraped)
    serp_summary   = format_serp_summary(serp_data)

    # STAGE 1 loop
    distillation = None
    while True:
        distillation = run_stage1_distillation(
            topic, serp_data, competitor_log, serp_summary
        )
        if distillation.startswith("ERROR"):
            print(f"❌ Stage 1 failed: {distillation}")
            sys.exit(1)
        approved = display_and_approve_distillation(distillation, topic)
        if approved is not None:
            distillation = approved
            break

    # Meta title (independent call — no copying competitors)
    meta_title = generate_meta_title(
        topic, serp_data, competitor_log, distillation
    )

    # STAGE 2
    brief = run_stage2_outline(topic, distillation, meta_title)
    if brief.startswith("ERROR"):
        print(f"❌ Stage 2 failed: {brief}")
        sys.exit(1)

    print(f"\n✅ Outline received ({len(brief)} chars)")

    # Validate + fix
    brief = run_validation_and_fix(brief, meta_title, topic, max_fixes=2)

    # Save + display
    filepath = save_brief(topic, brief)
    print(f"\n{'='*70}")
    print(f"✅ OUTLINE COMPLETE")
    print(f"{'='*70}")
    print(f"\n{'='*70}")
    print(f"📋 FULL OUTLINE")
    print(f"{'='*70}\n")
    print(format_for_docs(brief))

    # Feedback
    feedback_loop(brief, meta_title, topic, distillation, filepath)


if __name__ == "__main__":
    main()
