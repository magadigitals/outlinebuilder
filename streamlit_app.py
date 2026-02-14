import io
import os
import re
import contextlib
from datetime import datetime
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from docx import Document

import outline_builder as ob

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)
load_dotenv(BASE_DIR / ".env")

st.set_page_config(
    page_title="Outline Builder Studio",
    page_icon="🧱",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
<style>
:root {
  --bg: #f6f5f2;
  --paper: #ffffff;
  --ink: #18222f;
  --muted: #5a6a7a;
  --accent: #0f766e;
  --accent-2: #1d4ed8;
  --line: #d9e1e8;
}
.stApp { background: radial-gradient(1200px 600px at 10% -10%, #d6efe9 0%, var(--bg) 55%); }
.block-container { padding-top: 1.2rem; }
.hero {
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 1rem 1.2rem;
  background: linear-gradient(110deg, #ffffff 0%, #edf6f5 100%);
}
.card {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: .8rem .9rem;
  background: var(--paper);
}
.card-status {
  display: flex;
  flex-direction: column;
  gap: .25rem;
}
.kicker { font-size: .76rem; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.metric { font-size: 1.15rem; font-weight: 650; color: var(--ink); }
.small { color: var(--muted); font-size: .88rem; }
.badge {
  display: inline-block;
  padding: .12rem .48rem;
  border-radius: 999px;
  font-size: .74rem;
  border: 1px solid #c7d7d3;
  background: #e8f6f3;
  color: #0f766e;
}
.badge-wait {
  display: inline-block;
  padding: .12rem .48rem;
  border-radius: 999px;
  font-size: .74rem;
  border: 1px solid #d7dce2;
  background: #f4f6f8;
  color: #536273;
}
.badge-progress {
  display: inline-block;
  padding: .12rem .48rem;
  border-radius: 999px;
  font-size: .74rem;
  border: 1px solid #b8c4ff;
  background: #ecf0ff;
  color: #1d4ed8;
}
.badge-error {
  display: inline-block;
  padding: .12rem .48rem;
  border-radius: 999px;
  font-size: .74rem;
  border: 1px solid #fbbf24;
  background: #fff7d4;
  color: #b45309;
}
.distillation-panel {
  border-radius: 12px;
  padding: 1rem;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-family: "Inter", "Segoe UI", sans-serif;
  line-height: 1.5;
  white-space: pre-line;
}
.stSubheader, .stCaption, .stMarkDown h1, .stMarkDown h2 {
  color: #0f172a !important;
}
.block-container h1, .block-container h2, .block-container h3 {
  color: #0f172a !important;
}
.stApp header[data-testid="stHeader"],
.stApp header[data-testid="stToolbar"],
.stApp header > div[data-testid="stToolbar"] {
  background: transparent;
  box-shadow: none;
  height: auto;
  display: block;
}
#MainMenu {
  display: none;
}
.css-k1vhr4, .css-1siy2j2, .css-h5rgaw {
  padding: 0;
}
.stSidebar [data-testid="stSidebarToggle"] button {
  border-radius: 999px;
  border: 1px solid rgba(15, 23, 42, 0.4);
  transition: color .2s ease, background .2s ease;
}
.stSidebar [data-testid="stSidebarToggle"][aria-pressed="true"] button {
  background: #0f172a;
  color: #fff;
}
.stSidebar [data-testid="stSidebarToggle"][aria-pressed="false"] button {
  background: #fff;
  color: #0f172a;
}
.css-1vq4p4v {background: #fff;}
</style>
""",
    unsafe_allow_html=True,
)


def sync_runtime_keys():
    try:
        gemini = st.secrets.get("GEMINI_API_KEY", "")
        serp = st.secrets.get("SERPAPI_KEY", "")
        model = st.secrets.get("GEMINI_MODEL", "")
    except Exception:
        gemini, serp, model = "", "", ""

    if gemini:
        os.environ["GEMINI_API_KEY"] = gemini
        ob.GEMINI_API_KEY = gemini
    if serp:
        os.environ["SERPAPI_KEY"] = serp
        ob.SERPAPI_KEY = serp
    if model:
        os.environ["GEMINI_MODEL"] = model
        ob.AI_MODEL = model


sync_runtime_keys()


def _init_state():
    defaults = {
        "topic": "",
        "location": "United States",
        "serp_data": None,
        "competitors": None,
        "scraped": None,
        "competitor_log": "",
        "serp_summary": "",
        "distillation": "",
        "approved_distillation": "",
        "meta_title": "",
        "brief": "",
        "saved_path": "",
        "last_error": "",
        "log_text": "",
        "pipeline_progress": 0,
        "version": 1,
        "history": [],
        "stage_status": {
            "research": "waiting",
            "distillation": "waiting",
            "approved": "waiting",
            "final": "waiting",
        },
        "raw_distillation": "",
        "override_gemini_key": "",
        "override_serpapi_key": "",
        "override_model": "",
        "base_gemini_key": ob.GEMINI_API_KEY or "",
        "base_serpapi_key": ob.SERPAPI_KEY or "",
        "base_model": ob.AI_MODEL or "",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


_init_state()


def run_with_logs(fn, *args, **kwargs):
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            result = fn(*args, **kwargs)
    except SystemExit as e:
        result = f"ERROR: Exited early ({e})"
    except Exception as e:
        result = f"ERROR: {type(e).__name__}: {e}"
    logs = buffer.getvalue().strip()
    if logs:
        st.session_state.log_text = logs
    return result


def validate_keys():
    missing = []
    if not ob.GEMINI_API_KEY:
        missing.append("`GEMINI_API_KEY` (in `.env` or Streamlit secrets)")
    if not ob.SERPAPI_KEY:
        missing.append("`SERPAPI_KEY` (in `.env` or Streamlit secrets)")
    return missing


def apply_override_keys():
    gemini = st.session_state.override_gemini_key.strip()
    serp = st.session_state.override_serpapi_key.strip()
    model = st.session_state.override_model.strip()

    gemini_key = gemini or st.session_state.base_gemini_key
    serp_key = serp or st.session_state.base_serpapi_key
    model_name = model or st.session_state.base_model

    if gemini_key:
        os.environ["GEMINI_API_KEY"] = gemini_key
        ob.GEMINI_API_KEY = gemini_key
    if serp_key:
        os.environ["SERPAPI_KEY"] = serp_key
        ob.SERPAPI_KEY = serp_key
    if model_name:
        os.environ["GEMINI_MODEL"] = model_name
        ob.AI_MODEL = model_name


def sanitize_distillation_text(text):
    if not text:
        return ""
    sanitized = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            sanitized.append("")
            continue
        if re.fullmatch(r"[━─\-\=]{3,}", stripped):
            continue
        if stripped.startswith("#"):
            stripped = stripped.lstrip("# ").strip()
        cleaned = re.sub(r"\*+", "", stripped)
        cleaned = cleaned.replace("•", "-")
        cleaned = re.sub(r"^\s*-\s*", "- ", cleaned)
        sanitized.append(cleaned)
    return "\n".join(line for line in sanitized if line is not None and line.strip()).strip()


def set_stage_status(stage, status):
    st.session_state.stage_status[stage] = status


def badge_class_for_status(status):
    if status == "done":
        return "badge"
    if status == "in progress":
        return "badge-progress"
    if status == "error":
        return "badge-error"
    return "badge-wait"


def render_stage_card(title, stage_key):
    status = st.session_state.stage_status.get(stage_key, "waiting")
    label = status.title()
    badge = badge_class_for_status(status)
    return (
        f"<div class='card'>"
        f"  <div class='kicker'>{title}</div>"
        f"  <div class='card-status'><span class='{badge}'>{label}</span></div>"
        f"</div>"
    )


def _slugify_topic(topic):
    return re.sub(r"[^a-zA-Z0-9]", "_", topic.lower()).strip("_") or "outline"


def build_md_blob(topic, brief):
    return (
        f"# OUTLINE — {topic}\n"
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"Model: {ob.AI_MODEL}\n\n{brief}"
    )


def build_txt_blob(topic, brief):
    docs_text = ob.format_for_docs(brief)
    return (
        f"OUTLINE — {topic}\n"
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"Model: {ob.AI_MODEL}\n\n{docs_text}"
    )


def build_docx_blob(topic, brief):
    doc = Document()
    doc.add_heading(f"OUTLINE — {topic}", level=1)
    doc.add_paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    doc.add_paragraph(f"Model: {ob.AI_MODEL}")
    doc.add_paragraph("")

    for line in ob.format_for_docs(brief).splitlines():
        stripped = line.rstrip()
        if not stripped:
            doc.add_paragraph("")
            continue
        if stripped.startswith("H1: "):
            doc.add_heading(stripped.replace("H1: ", "", 1), level=1)
        elif stripped.startswith("H2: "):
            doc.add_heading(stripped.replace("H2: ", "", 1), level=2)
        elif stripped.startswith("    H3: "):
            doc.add_heading(stripped.replace("    H3: ", "", 1), level=3)
        elif stripped.startswith("        H4: "):
            doc.add_heading(stripped.replace("        H4: ", "", 1), level=4)
        else:
            doc.add_paragraph(stripped)

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


def add_history_entry(action, topic, brief, meta_title, path):
    docs_text = ob.format_for_docs(brief)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "id": f"h{int(datetime.now().timestamp() * 1000)}_{len(st.session_state.history)}",
        "timestamp": timestamp,
        "action": action,
        "topic": topic,
        "meta_title": meta_title,
        "brief": brief,
        "docs_text": docs_text,
        "path": path,
    }
    st.session_state.history.insert(0, entry)
    st.session_state.history = st.session_state.history[:20]


def run_stage1_pipeline(topic, location):
    apply_override_keys()
    set_stage_status("research", "in progress")
    set_stage_status("distillation", "waiting")
    set_stage_status("approved", "waiting")
    set_stage_status("final", "waiting")
    progress = st.progress(0, text="Starting research pipeline...")

    progress.progress(8, text="Fetching SERP data")
    serp_data = run_with_logs(ob.fetch_serp, topic, location)
    if isinstance(serp_data, str) and serp_data.startswith("ERROR"):
        return serp_data

    progress.progress(20, text="Extracting competitors")
    competitors = run_with_logs(ob.extract_competitors, serp_data)
    if not competitors:
        return "ERROR: No competitors found in SERP results."

    progress.progress(40, text="Scraping competitor structures")
    scraped = run_with_logs(ob.scrape_all_competitors, competitors)

    progress.progress(60, text="Compiling analysis input")
    competitor_log = ob.format_competitor_log(scraped)
    serp_summary = ob.format_serp_summary(serp_data)

    set_stage_status("distillation", "in progress")
    progress.progress(75, text="Running Stage 1 distillation")
    distillation = run_with_logs(
        ob.run_stage1_distillation,
        topic,
        serp_data,
        competitor_log,
        serp_summary,
    )
    if isinstance(distillation, str) and distillation.startswith("ERROR"):
        return distillation

    progress.progress(100, text="Stage 1 complete")

    st.session_state.serp_data = serp_data
    st.session_state.competitors = competitors
    st.session_state.scraped = scraped
    st.session_state.competitor_log = competitor_log
    st.session_state.serp_summary = serp_summary
    st.session_state.raw_distillation = distillation
    st.session_state.distillation = sanitize_distillation_text(distillation)
    st.session_state.approved_distillation = ""
    st.session_state.meta_title = ""
    st.session_state.brief = ""
    st.session_state.saved_path = ""
    st.session_state.version = 1
    st.session_state.history = []
    set_stage_status("research", "done")
    set_stage_status("distillation", "done")
    return None


def generate_outline_from_approved(topic, approved_distillation):
    apply_override_keys()
    set_stage_status("approved", "in progress")
    set_stage_status("final", "in progress")
    progress = st.progress(0, text="Generating meta title")

    progress.progress(20, text="Creating meta title")
    meta_title = run_with_logs(
        ob.generate_meta_title,
        topic,
        st.session_state.serp_data or {},
        st.session_state.competitor_log,
        approved_distillation,
    )
    if isinstance(meta_title, str) and meta_title.startswith("ERROR"):
        return meta_title

    progress.progress(50, text="Building Stage 2 outline")
    brief = run_with_logs(ob.run_stage2_outline, topic, approved_distillation, meta_title)
    if isinstance(brief, str) and brief.startswith("ERROR"):
        return brief

    progress.progress(75, text="Running compliance validation")
    brief = run_with_logs(ob.run_validation_and_fix, brief, meta_title, topic, 2)
    if isinstance(brief, str) and brief.startswith("ERROR"):
        return brief

    progress.progress(92, text="Saving files")
    path = run_with_logs(ob.save_brief, topic, brief)

    progress.progress(100, text="Outline ready")

    st.session_state.meta_title = meta_title
    st.session_state.brief = brief
    st.session_state.saved_path = path
    add_history_entry("Initial generation", topic, brief, meta_title, path)
    set_stage_status("approved", "done")
    set_stage_status("final", "done")
    return None


def apply_feedback_update(user_feedback):
    apply_override_keys()
    topic = st.session_state.topic
    current_brief = st.session_state.brief
    current_title = st.session_state.meta_title

    title_change = ob.feedback_targets_title(user_feedback)
    if title_change:
        title_instruction = (
            f"The user wants to change the meta title/H1. "
            f"The current title is: \"{current_title}\". "
            f"Generate a NEW meta title (50-60 chars) that addresses the user's feedback, "
            f"then update the H1 to match. The new title must still lead with the topic keywords: \"{topic}\"."
        )
    else:
        title_instruction = f"Meta title is locked: \"{current_title}\""

    feedback_prompt = f"""You MUST apply the user's feedback to this outline.
The user is UNHAPPY with the current version. You MUST make visible changes.
DO NOT return the same outline unchanged — that is a failure.

USER FEEDBACK: "{user_feedback}"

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

    updated = run_with_logs(
        ob.call_ai,
        ob.STAGE2_SYSTEM,
        feedback_prompt,
        0.3,
        8192,
    )
    if isinstance(updated, str) and updated.startswith("ERROR"):
        return updated

    updated = ob.strip_code_fences(updated)

    if title_change:
        match = re.search(
            r"\*\*Meta Title:\*\*\s*(.+?)(?:\s*\(\d+ chars\))?$",
            updated,
            re.MULTILINE,
        )
        if match:
            current_title = match.group(1).strip()

    updated = run_with_logs(ob.run_validation_and_fix, updated, current_title, topic, 1)
    if isinstance(updated, str) and updated.startswith("ERROR"):
        return updated

    suffix = f"_v{st.session_state.version + 1}"
    path = run_with_logs(ob.save_brief, topic, updated, suffix)

    st.session_state.brief = updated
    st.session_state.meta_title = current_title
    st.session_state.saved_path = path
    st.session_state.version += 1
    add_history_entry("Feedback applied", topic, updated, current_title, path)
    return None


def reset_all():
    st.session_state.serp_data = None
    st.session_state.competitors = None
    st.session_state.scraped = None
    st.session_state.competitor_log = ""
    st.session_state.serp_summary = ""
    st.session_state.distillation = ""
    st.session_state.approved_distillation = ""
    st.session_state.meta_title = ""
    st.session_state.brief = ""
    st.session_state.saved_path = ""
    st.session_state.last_error = ""
    st.session_state.log_text = ""
    st.session_state.history = []
    st.session_state.override_gemini_key = ""
    st.session_state.override_serpapi_key = ""
    st.session_state.override_model = ""
    st.session_state.location = "United States"
    st.session_state.version = 1
    st.session_state.raw_distillation = ""
    for key in st.session_state.stage_status:
        st.session_state.stage_status[key] = "waiting"


# Header
st.markdown(
    """
<div class="hero">
  <div class="kicker">Outline Builder V6.1</div>
  <div class="metric">Interactive Pipeline Studio</div>
  <div class="small">Research, approve, generate, validate, and refine outlines in one shareable interface.</div>
</div>
""",
    unsafe_allow_html=True,
)

missing_keys = validate_keys()
if missing_keys:
    st.error("Missing configuration:")
    for item in missing_keys:
        st.write(f"- {item}")
    st.stop()

with st.sidebar:
    st.subheader("Project Setup")
    st.session_state.topic = st.text_input("Article topic", value=st.session_state.topic, placeholder="e.g., social anxiety vs autism")
    st.session_state.location = st.text_input("Search location", value=st.session_state.location)

    col_a, col_b = st.columns(2)
    run_stage1_clicked = col_a.button("Run Stage 1", use_container_width=True, type="primary")
    reset_clicked = col_b.button("Reset", use_container_width=True)

    if reset_clicked:
        reset_all()
        st.rerun()

    st.caption("Use Run Stage 1 first. Stage 2 unlocks after approval.")

    with st.expander("Use your own API keys", expanded=False):
        st.caption("These overrides apply only to your session and are not saved.")
        st.text_input("Gemini API key", key="override_gemini_key", type="password", help="Optional; leave blank to use the app secrets.")
        st.text_input("SerpAPI key", key="override_serpapi_key", type="password")
        st.text_input("Gemini model (optional)", key="override_model", placeholder="gemini-2.5-flash")

    apply_override_keys()

# Status timeline
c1, c2, c3, c4 = st.columns(4)
c1.markdown(render_stage_card("1. Research", "research"), unsafe_allow_html=True)
c2.markdown(render_stage_card("2. Distillation", "distillation"), unsafe_allow_html=True)
c3.markdown(render_stage_card("3. Approved", "approved"), unsafe_allow_html=True)
c4.markdown(render_stage_card("4. Final Outline", "final"), unsafe_allow_html=True)

if st.session_state.distillation or st.session_state.raw_distillation:
    summary_text = (
        st.session_state.distillation
        or st.session_state.raw_distillation
        or "Research summary unavailable."
    )
    st.markdown(
        "<div class='distillation-panel'>"
        "<strong>Research distillation</strong><br>"
        f"{summary_text.replace(chr(10), '<br>')}"
        "</div>",
        unsafe_allow_html=True,
    )

if run_stage1_clicked:
    if not st.session_state.topic.strip():
        st.error("Enter a topic before running Stage 1.")
    else:
        err = run_stage1_pipeline(st.session_state.topic.strip(), st.session_state.location.strip() or "United States")
        if err:
            st.session_state.last_error = err
        else:
            st.session_state.last_error = ""
        st.rerun()

if st.session_state.last_error:
    st.error(st.session_state.last_error)

with st.container():
    c_left, c_right = st.columns([1.1, 0.9])
    with c_left:
        st.subheader("Stage 1: Distillation at a glance")
        sanitized = ""
        if st.session_state.distillation:
            sanitized = st.session_state.approved_distillation or st.session_state.distillation
            preview = sanitized.replace("\n", "<br>") if sanitized else "No distillation yet."
            st.markdown(f"<div class='distillation-panel'>{preview}</div>", unsafe_allow_html=True)
        else:
            st.info("Run Stage 1 to surface the research summary here.")
        edited = st.text_area(
            "Approved distillation",
            value=sanitized,
            height=260,
            key="distill_editor",
        )

        btn_row = st.columns(3)
        approve_clicked = btn_row[0].button("Approve + Build Outline", type="primary", use_container_width=True)
        regen_stage1_clicked = btn_row[1].button("Regenerate Stage 1", use_container_width=True)
        rebuild_research_clicked = btn_row[2].button("Re-run Research", use_container_width=True)

        if approve_clicked:
            st.session_state.approved_distillation = edited.strip() or st.session_state.distillation
            err = generate_outline_from_approved(st.session_state.topic.strip(), st.session_state.approved_distillation)
            st.session_state.last_error = err or ""
            st.rerun()

        if regen_stage1_clicked:
            dist = run_with_logs(
                ob.run_stage1_distillation,
                st.session_state.topic.strip(),
                st.session_state.serp_data,
                st.session_state.competitor_log,
                st.session_state.serp_summary,
            )
            if isinstance(dist, str) and dist.startswith("ERROR"):
                st.session_state.last_error = dist
            else:
                st.session_state.distillation = dist
                st.session_state.approved_distillation = ""
                st.session_state.last_error = ""
            st.rerun()

        if rebuild_research_clicked:
            err = run_stage1_pipeline(st.session_state.topic.strip(), st.session_state.location.strip() or "United States")
            st.session_state.last_error = err or ""
            st.rerun()

    with c_right:
        st.subheader("Pipeline telemetry")
        st.markdown(f"<div class='small'>Model: <code>{ob.AI_MODEL}</code></div>", unsafe_allow_html=True)
        st.markdown(f"<div class='small'>Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>", unsafe_allow_html=True)

        competitors = st.session_state.competitors or []
        scraped = st.session_state.scraped or []
        success_scrapes = sum(1 for x in scraped if x.get("headings")) if scraped else 0

        st.markdown(
            f"""
<div class="card">
  <div class="kicker">SERP Competitors</div>
  <div class="metric">{len(competitors)}</div>
  <div class="small">{success_scrapes} successfully scraped</div>
</div>
""",
            unsafe_allow_html=True,
        )

        if competitors:
            with st.expander("Top competitor domains", expanded=False):
                for c in competitors:
                    st.write(f"- {c['domain']}")

        with st.expander("Execution logs", expanded=False):
            st.code(st.session_state.log_text or "No logs yet.", language="text")

st.divider()

if not st.session_state.distillation:
    st.caption("Run Stage 1 to reveal the distillation report and unlock Stage 2.")
else:
    st.subheader("Stage 2: Outline + Feedback")
    st.success("Outline generated and validated.")

    d1, d2, d3 = st.columns(3)
    regen_outline_clicked = d1.button("Regenerate Outline", use_container_width=True)
    regen_title_clicked = d2.button("Regenerate Meta Title", use_container_width=True)
    save_again_clicked = d3.button("Save New Copy", use_container_width=True)

    if regen_outline_clicked:
        err = generate_outline_from_approved(
            st.session_state.topic.strip(),
            st.session_state.approved_distillation or st.session_state.distillation,
        )
        st.session_state.last_error = err or ""
        st.rerun()

    if regen_title_clicked:
        new_title = run_with_logs(
            ob.generate_meta_title,
            st.session_state.topic.strip(),
            st.session_state.serp_data or {},
            st.session_state.competitor_log,
            st.session_state.approved_distillation or st.session_state.distillation,
        )
        if isinstance(new_title, str) and new_title.startswith("ERROR"):
            st.session_state.last_error = new_title
        else:
            st.session_state.meta_title = new_title
            updated = ob.inject_meta_title(st.session_state.brief, new_title)
            updated = run_with_logs(ob.run_validation_and_fix, updated, new_title, st.session_state.topic.strip(), 1)
            path = run_with_logs(ob.save_brief, st.session_state.topic.strip(), updated, f"_v{st.session_state.version + 1}")
            st.session_state.version += 1
            st.session_state.brief = updated
            st.session_state.saved_path = path
            add_history_entry("Meta title regenerated", st.session_state.topic.strip(), updated, new_title, path)
            st.session_state.last_error = ""
        st.rerun()

    if save_again_clicked:
        path = run_with_logs(ob.save_brief, st.session_state.topic.strip(), st.session_state.brief, f"_v{st.session_state.version + 1}")
        st.session_state.version += 1
        st.session_state.saved_path = path
        add_history_entry(
            "Saved copy",
            st.session_state.topic.strip(),
            st.session_state.brief,
            st.session_state.meta_title,
            path,
        )

    feedback = st.text_area("Feedback to apply", placeholder="e.g., tighten H2 flow, add section on differential diagnosis, simplify title", height=110)
    if st.button("Apply Feedback", type="primary"):
        if not feedback.strip():
            st.warning("Write feedback first.")
        else:
            with st.spinner("Applying feedback and re-validating..."):
                err = apply_feedback_update(feedback.strip())
            st.session_state.last_error = err or ""
            st.rerun()

    st.caption(f"Saved path: `{st.session_state.saved_path}`")

    tab1, tab2 = st.tabs(["Formatted Outline", "Raw Markdown"])
    with tab1:
        st.text_area("Outline (Docs format)", value=ob.format_for_docs(st.session_state.brief), height=420)
    with tab2:
        st.text_area("Raw", value=st.session_state.brief, height=420)

    md_blob = build_md_blob(st.session_state.topic, st.session_state.brief)
    txt_blob = build_txt_blob(st.session_state.topic, st.session_state.brief)

    x1, x2, x3 = st.columns(3)
    x1.download_button(
        "Download Markdown",
        data=md_blob,
        file_name=f"outline_{_slugify_topic(st.session_state.topic)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
        mime="text/markdown",
        use_container_width=True,
    )
    x2.download_button(
        "Download Clean Text",
        data=txt_blob,
        file_name=f"outline_{_slugify_topic(st.session_state.topic)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
        mime="text/plain",
        use_container_width=True,
    )
    x3.download_button(
        "Download DOCX",
        data=build_docx_blob(st.session_state.topic, st.session_state.brief),
        file_name=f"outline_{_slugify_topic(st.session_state.topic)}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        use_container_width=True,
    )

    st.markdown("### Run History")
    st.caption("Recent versions in this session (latest first).")
    if not st.session_state.history:
        st.info("No saved versions yet.")
    else:
        for item in st.session_state.history:
            with st.expander(f"{item['action']} • {item['timestamp']}", expanded=False):
                st.markdown(f"{item['meta_title'][:120]}")
                st.caption(f"Path: `{item['path']}`")

                h1, h2, h3, h4 = st.columns(4)
                if h1.button("Restore", key=f"restore_{item['id']}", use_container_width=True):
                    st.session_state.brief = item["brief"]
                    st.session_state.meta_title = item["meta_title"]
                    st.session_state.saved_path = item["path"]
                    st.rerun()
                h2.download_button(
                    "MD",
                    data=build_md_blob(item["topic"], item["brief"]),
                    file_name=f"outline_{_slugify_topic(item['topic'])}_{item['timestamp'].replace(':', '').replace(' ', '_')}.md",
                    mime="text/markdown",
                    key=f"md_{item['id']}",
                    use_container_width=True,
                )
                h3.download_button(
                    "TXT",
                    data=build_txt_blob(item["topic"], item["brief"]),
                    file_name=f"outline_{_slugify_topic(item['topic'])}_{item['timestamp'].replace(':', '').replace(' ', '_')}.txt",
                    mime="text/plain",
                    key=f"txt_{item['id']}",
                    use_container_width=True,
                )
                h4.download_button(
                    "DOCX",
                    data=build_docx_blob(item["topic"], item["brief"]),
                    file_name=f"outline_{_slugify_topic(item['topic'])}_{item['timestamp'].replace(':', '').replace(' ', '_')}.docx",
                    mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    key=f"docx_{item['id']}",
                    use_container_width=True,
                )
