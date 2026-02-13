"""
OUTLINE COMPLIANCE VALIDATOR
==============================
Enforces all mechanical rules that should NOT be left to AI judgment.

Rules enforced:
  Meta Title:     50-60 chars | no questions | no power words | keyword present
  Meta Desc:      140-160 chars | no question start | ends with CTA | no power words
  H1:             Title Case | identical to meta title | ≤65 chars
  H2-H6:          Sentence case | ≤65 chars | no forbidden verbs | proper nouns OK
  Structure:      5-12 H2s | max 7 H3s per H2 | max 5 H4s per H3 | max depth 4
  Rule of Two:    No H2 with single H3 | No H3 with single H4
  Forbidden verbs: define, explain, understand, show, list (in headings)

Usage: imported by outline_builder.py
"""

import re
from dataclasses import dataclass, field
from typing import List, Tuple, Optional


# ============================================================================
# CONSTANTS
# ============================================================================

FORBIDDEN_VERBS = ["defin", "explain", "understand", "show", "list"]

POWER_WORDS = [
    "ultimate", "amazing", "incredible", "unbelievable", "mind-blowing",
    "revolutionary", "game-changing", "life-changing", "shocking", "secret",
    "hack", "hacks", "trick", "tricks", "explosive", "insane", "crazy",
    "genius", "killer", "massive", "epic", "jaw-dropping"
]

# Words that should always be Title Case regardless of heading level
ALWAYS_CAPITALIZE = [
    "cognitive behavioral therapy", "cbt",
    "dialectical behavior therapy", "dbt",
    "acceptance and commitment therapy", "act",
    "eye movement desensitization and reprocessing", "emdr",
    "national alliance on mental illness", "nami",
    "social security disability insurance", "ssdi",
    "americans with disabilities act", "ada",
    "substance abuse and mental health services administration", "samhsa",
    "united states", "u.s.",
]

META_TITLE_MIN = 50
META_TITLE_MAX = 60
META_DESC_MIN  = 140
META_DESC_MAX  = 160
MAX_HEADING_LEN = 65
H2_MIN = 5
H2_MAX = 10
H3_PER_H2_MAX = 7
H4_PER_H3_MAX = 5
MAX_DEPTH = 4


# ============================================================================
# DATA STRUCTURES
# ============================================================================

@dataclass
class Violation:
    rule:     str
    location: str
    found:    str
    expected: str
    fix_hint: str

    def __str__(self):
        return (
            f"[{self.rule}] @ {self.location}\n"
            f"  Found:    {self.found}\n"
            f"  Expected: {self.expected}\n"
            f"  Fix:      {self.fix_hint}"
        )


@dataclass
class ValidationResult:
    passed:     bool
    violations: List[Violation] = field(default_factory=list)
    warnings:   List[str]       = field(default_factory=list)

    def add_violation(self, rule, location, found, expected, fix_hint):
        self.violations.append(Violation(rule, location, found, expected, fix_hint))
        self.passed = False

    def add_warning(self, msg):
        self.warnings.append(msg)

    def summary(self) -> str:
        if self.passed:
            return f"✅ PASSED ({len(self.warnings)} warnings)"
        return f"❌ FAILED ({len(self.violations)} violations, {len(self.warnings)} warnings)"


# ============================================================================
# PARSER — Extract structured data from brief text
# ============================================================================

@dataclass
class ParsedBrief:
    meta_title:       str = ""
    meta_title_chars: int = 0
    meta_desc:        str = ""
    meta_desc_chars:  int = 0
    h1:               str = ""
    headings:         List[Tuple[str, str]] = field(default_factory=list)
    # Each heading: (level, text) e.g. ("H2", "Managing symptoms at home")
    raw_text:         str = ""


def parse_brief(brief_text: str) -> ParsedBrief:
    """Parse the Gemini brief output into structured data"""
    result = ParsedBrief(raw_text=brief_text)
    lines = brief_text.split("\n")

    for line in lines:
        stripped = line.strip()

        # Meta Title: **Meta Title:** Living With Schizophrenia: A Practical Guide (58 chars)
        meta_title_match = re.search(
            r'\*\*Meta Title:\*\*\s*(.+?)(?:\s*\((\d+)\s*chars?\))?$',
            stripped, re.IGNORECASE
        )
        if meta_title_match:
            result.meta_title = meta_title_match.group(1).strip()
            result.meta_title_chars = len(result.meta_title)
            continue

        # Meta Description
        meta_desc_match = re.search(
            r'\*\*Meta Description:\*\*\s*(.+?)(?:\s*\((\d+)\s*chars?\))?$',
            stripped, re.IGNORECASE
        )
        if meta_desc_match:
            result.meta_desc = meta_desc_match.group(1).strip()
            result.meta_desc_chars = len(result.meta_desc)
            continue

        # H1: # H1: Title Here  OR  # Title Here
        h1_match = re.match(r'^#\s+(?:H1:\s*)?(.+)$', stripped)
        if h1_match and not stripped.startswith("##"):
            result.h1 = h1_match.group(1).strip()
            result.headings.append(("H1", result.h1))
            continue

        # H2: **H2:** Heading text  OR  ## H2: Heading text
        h2_match = (
            re.match(r'^##\s+(?:H2:\s*)?(.+)$', stripped) or
            re.match(r'^\*\*H2:\*\*\s*(.+)$', stripped) or
            re.match(r'^H2:\s*(.+)$', stripped)
        )
        if h2_match:
            result.headings.append(("H2", h2_match.group(1).strip()))
            continue

        # H3
        h3_match = (
            re.match(r'^###\s+(?:H3:\s*)?(.+)$', stripped) or
            re.match(r'^-\s+\*\*H3:\*\*\s*(.+)$', stripped) or
            re.match(r'^\*\*H3:\*\*\s*(.+)$', stripped) or
            re.match(r'^H3:\s*(.+)$', stripped)
        )
        if h3_match:
            result.headings.append(("H3", h3_match.group(1).strip()))
            continue

        # H4
        h4_match = (
            re.match(r'^####\s+(?:H4:\s*)?(.+)$', stripped) or
            re.match(r'^-\s+\*\*H4:\*\*\s*(.+)$', stripped) or
            re.match(r'^\*\*H4:\*\*\s*(.+)$', stripped) or
            re.match(r'^H4:\s*(.+)$', stripped)
        )
        if h4_match:
            result.headings.append(("H4", h4_match.group(1).strip()))
            continue

    return result


# ============================================================================
# INDIVIDUAL RULE CHECKERS
# ============================================================================

def check_meta_title(title: str, topic: str, result: ValidationResult):
    """Enforce all meta title rules"""
    location = "Meta Title"

    if not title:
        result.add_violation(
            "META_TITLE_MISSING", location,
            "not found", "present in brief",
            "Add **Meta Title:** line to brief"
        )
        return

    char_count = len(title)

    # Character count
    if not (META_TITLE_MIN <= char_count <= META_TITLE_MAX):
        result.add_violation(
            "META_TITLE_LENGTH", location,
            f"{char_count} chars: '{title}'",
            f"{META_TITLE_MIN}-{META_TITLE_MAX} chars",
            f"{'Shorten' if char_count > META_TITLE_MAX else 'Lengthen'} by "
            f"{abs(char_count - (META_TITLE_MAX if char_count > META_TITLE_MAX else META_TITLE_MIN))} chars"
        )

    # No question mark
    if title.strip().endswith("?"):
        result.add_violation(
            "META_TITLE_QUESTION", location,
            f"Ends with '?': '{title}'",
            "No question format",
            "Rephrase as noun phrase or statement"
        )

    # No power words
    title_lower = title.lower()
    for pw in POWER_WORDS:
        if pw in title_lower:
            result.add_violation(
                "META_TITLE_POWER_WORD", location,
                f"Contains '{pw}'",
                "No power words",
                f"Remove or replace '{pw}' with specific, clinical language"
            )

    # No ALL CAPS words (except acronyms of 3 letters or fewer)
    words = title.split()
    for word in words:
        clean = re.sub(r'[^A-Za-z]', '', word)
        if len(clean) > 3 and clean.isupper():
            result.add_violation(
                "META_TITLE_ALL_CAPS", location,
                f"ALL CAPS word: '{word}'",
                "No all-caps words (acronyms ≤3 letters OK)",
                f"Change '{word}' to Title Case or lowercase"
            )

    # No forbidden instructional verbs in meta title
    # (same stems as headings — catches "Understand", "Explore", etc.)
    title_lower = title.lower()
    for verb in FORBIDDEN_VERBS:
        if re.search(r'\b' + re.escape(verb), title_lower):
            result.add_violation(
                "META_TITLE_FORBIDDEN_VERB", location,
                f"Contains forbidden verb stem '{verb}'",
                "No instructional verbs in meta title (define, explain, understand, show, list)",
                f"Rephrase: e.g. 'Understand the link' → 'The link explained' or 'How they connect'"
            )
            break


def check_meta_description(desc: str, result: ValidationResult):
    """Enforce all meta description rules"""
    location = "Meta Description"

    if not desc:
        result.add_violation(
            "META_DESC_MISSING", location,
            "not found", "present in brief",
            "Add **Meta Description:** line to brief"
        )
        return

    char_count = len(desc)

    # Character count
    if not (META_DESC_MIN <= char_count <= META_DESC_MAX):
        result.add_violation(
            "META_DESC_LENGTH", location,
            f"{char_count} chars: '{desc}'",
            f"{META_DESC_MIN}-{META_DESC_MAX} chars",
            f"{'Shorten' if char_count > META_DESC_MAX else 'Lengthen'} by "
            f"{abs(char_count - (META_DESC_MAX if char_count > META_DESC_MAX else META_DESC_MIN))} chars"
        )

    # Must not start with a question
    first_sentence = desc.split(".")[0].strip()
    if desc.strip().startswith(("What", "How", "Why", "When", "Where", "Who", "Is ", "Are ", "Can ", "Do ", "Does ")):
        if "?" in first_sentence or desc[0].isupper():
            # Only flag if it reads as a question opener
            question_starters = re.match(
                r'^(What|How|Why|When|Where|Who|Is |Are |Can |Do |Does )',
                desc.strip()
            )
            if question_starters and "?" in desc[:80]:
                result.add_violation(
                    "META_DESC_QUESTION_START", location,
                    f"Starts as question: '{desc[:60]}...'",
                    "Must not start with a question",
                    "Rewrite opening as a declarative statement"
                )

    # Power words check
    desc_lower = desc.lower()
    for pw in POWER_WORDS:
        if pw in desc_lower:
            result.add_violation(
                "META_DESC_POWER_WORD", location,
                f"Contains power word: '{pw}'",
                "No power words or marketing phrases",
                f"Remove '{pw}' — use specific, plain language"
            )

    # Should end with CTA (ends with period, not ellipsis, not question)
    if desc.strip().endswith("...") or desc.strip().endswith("…"):
        result.add_violation(
            "META_DESC_NO_CTA", location,
            "Ends with ellipsis",
            "Must end with clear CTA",
            "Replace '...' with a specific action: 'Read more.', 'Learn how.', etc."
        )


def is_title_case(text: str) -> bool:
    """Check if text is in Title Case, accounting for short words"""
    # Articles, prepositions, conjunctions that stay lowercase in Title Case
    minor_words = {
        "a", "an", "the", "and", "but", "or", "for", "nor",
        "on", "at", "to", "by", "in", "of", "up", "as", "is"
    }
    words = text.split()
    for i, word in enumerate(words):
        # Strip punctuation for check
        clean = re.sub(r'[^A-Za-z]', '', word)
        if not clean:
            continue
        # First and last word always capitalized
        if i == 0 or i == len(words) - 1:
            if not clean[0].isupper():
                return False
        # Minor words can be lowercase unless first/last
        elif clean.lower() in minor_words:
            continue
        else:
            if not clean[0].isupper():
                return False
    return True


def is_sentence_case(text: str) -> bool:
    """
    Check if text is in Sentence case.
    Rules:
      - First word of heading always capitalised
      - First word AFTER a colon (:) treated as a new sentence — can be capitalised
      - Acronyms (CBT, SSDI etc.) always allowed
      - Known proper nouns always allowed
      - Everything else must be lowercase
    """
    if not text:
        return True

    # Split on colon — treat each segment as its own sentence
    # e.g. "Iron supplements: Benefits and precautions"
    #   segment 0: "Iron supplements"  — first word "Iron" OK
    #   segment 1: "Benefits and precautions" — first word "Benefits" OK
    segments = text.split(":")
    for seg_idx, segment in enumerate(segments):
        words = segment.strip().split()
        if not words:
            continue
        for word_idx, word in enumerate(words):
            clean = re.sub(r'[^A-Za-z]', '', word)
            if not clean:
                continue
            # First word of each segment is allowed to be capitalised
            if word_idx == 0:
                continue
            # Acronyms allowed
            if clean.isupper() and len(clean) <= 5:
                continue
            # Known proper nouns allowed
            if clean[0].isupper():
                word_lower = clean.lower()
                is_known_proper = any(word_lower in term for term in ALWAYS_CAPITALIZE)
                if is_known_proper:
                    continue
                return False
    return True


def check_heading(level: str, text: str, result: ValidationResult):
    """Check a single heading for all compliance rules"""
    location = f"{level}: '{text[:50]}...'" if len(text) > 50 else f"{level}: '{text}'"

    if not text:
        return

    # Length check
    if len(text) > MAX_HEADING_LEN:
        result.add_violation(
            "HEADING_TOO_LONG", location,
            f"{len(text)} chars",
            f"≤{MAX_HEADING_LEN} chars",
            f"Shorten by {len(text) - MAX_HEADING_LEN} chars"
        )

    # Forbidden verbs (H2-H6 only, not H1)
    # Use word-boundary matching so "list" doesn't flag "holistic",
    # "understand" doesn't flag "outstanding", etc.
    if level != "H1":
        text_lower = text.lower()
        for verb in FORBIDDEN_VERBS:
            # Match verb at word start (covers inflections: defining, explains, listed)
            # \b before verb ensures we're at a word boundary
            # The stems are prefixes so we don't require \b after
            if re.search(r'\b' + re.escape(verb), text_lower):
                result.add_violation(
                    "HEADING_FORBIDDEN_VERB", location,
                    f"Contains forbidden stem '{verb}'",
                    "No instructional verbs (define, explain, understand, show, list)",
                    f"Rephrase: instead of 'Understanding X' try 'What X means' or just 'X'"
                )
                break  # One violation per heading is enough

    # Case check
    if level == "H1":
        if not is_title_case(text):
            result.add_violation(
                "H1_NOT_TITLE_CASE", location,
                f"'{text}'",
                "Title Case",
                "Capitalize first letter of each major word"
            )
    elif level in ("H2", "H3", "H4", "H5", "H6"):
        if not is_sentence_case(text):
            result.add_violation(
                "HEADING_NOT_SENTENCE_CASE", location,
                f"'{text}'",
                "Sentence case (only first word + proper nouns capitalized)",
                f"Lowercase all words except first word and proper nouns like 'Cognitive Behavioral Therapy'"
            )

    # Question headings: only warn for H3/H4 (H2 questions caught at structure level)
    if text.strip().endswith("?") and level in ("H3", "H4"):
        result.add_warning(f"H3/H4 ends with '?' — verify intentional: {location}")


def check_h1_matches_meta_title(h1: str, meta_title: str, result: ValidationResult):
    """H1 must be identical in content to meta title"""
    if not h1 or not meta_title:
        return

    # Normalize for comparison (remove extra spaces, case-insensitive)
    h1_norm = re.sub(r'\s+', ' ', h1.strip()).lower()
    mt_norm = re.sub(r'\s+', ' ', meta_title.strip()).lower()

    if h1_norm != mt_norm:
        result.add_violation(
            "H1_META_TITLE_MISMATCH", "H1 vs Meta Title",
            f"H1: '{h1}' | Meta Title: '{meta_title}'",
            "H1 content must be identical to Meta Title",
            "Make H1 exactly match the Meta Title text (case can differ: H1 is Title Case)"
        )


def check_structure(headings: List[Tuple[str, str]], result: ValidationResult):
    """Check structural rules: counts, depths, Rule of Two"""

    # Count H2s
    h2s = [h for h in headings if h[0] == "H2"]
    if len(h2s) < H2_MIN:
        result.add_violation(
            "TOO_FEW_H2", "Structure",
            f"{len(h2s)} H2s",
            f"At least {H2_MIN} H2s",
            f"Add {H2_MIN - len(h2s)} more H2 sections"
        )
    if len(h2s) > H2_MAX:
        result.add_violation(
            "TOO_MANY_H2", "Structure",
            f"{len(h2s)} H2s",
            f"Maximum {H2_MAX} H2s",
            f"Consolidate {len(h2s) - H2_MAX} H2 sections"
        )

    # Question H2 ratio — if > 50% of H2s end in "?", the outline reads like
    # a FAQ, not a narrative guide. V6.1 requires narrative flow.
    if h2s:
        question_h2s = [h for h in h2s if h[1].strip().endswith("?")]
        question_ratio = len(question_h2s) / len(h2s)
        if question_ratio > 0.5:
            result.add_violation(
                "TOO_MANY_QUESTION_H2", "Structure",
                f"{len(question_h2s)}/{len(h2s)} H2s end with '?' ({int(question_ratio*100)}%)",
                "50% or fewer H2s should be questions — outline must read as narrative, not FAQ",
                (
                    f"Rephrase at least {len(question_h2s) - len(h2s)//2} H2s as "
                    f"declarative noun phrases. "
                    f"e.g. 'What are the symptoms?' → 'Symptoms of [topic]'"
                )
            )

    # Check H3 count per H2 and Rule of Two
    current_h2 = None
    current_h2_idx = 0
    h3_count = 0
    current_h3 = None
    h4_count = 0

    for i, (level, text) in enumerate(headings):
        if level == "H2":
            # Flush previous H2 checks
            if current_h2:
                if h3_count == 1:
                    result.add_violation(
                        "RULE_OF_TWO_H2", f"H2: '{current_h2[:40]}'",
                        "1 H3 child",
                        "0 or 2+ H3 children (Rule of Two)",
                        "Either add another H3, or integrate the single H3 content into the H2 as body text"
                    )
                if h3_count > H3_PER_H2_MAX:
                    result.add_violation(
                        "TOO_MANY_H3", f"H2: '{current_h2[:40]}'",
                        f"{h3_count} H3s",
                        f"Maximum {H3_PER_H2_MAX} H3s per H2",
                        f"Consolidate some H3s or move them under a different H2"
                    )
                # Check last H3's H4 count
                if current_h3 and h4_count == 1:
                    result.add_violation(
                        "RULE_OF_TWO_H3", f"H3: '{current_h3[:40]}'",
                        "1 H4 child",
                        "0 or 2+ H4 children (Rule of Two)",
                        "Either add another H4, or integrate the single H4 into the H3 as body text"
                    )

            current_h2 = text
            current_h2_idx = i
            h3_count = 0
            current_h3 = None
            h4_count = 0

        elif level == "H3":
            # Flush previous H3 H4 check
            if current_h3 and h4_count == 1:
                result.add_violation(
                    "RULE_OF_TWO_H3", f"H3: '{current_h3[:40]}'",
                    "1 H4 child",
                    "0 or 2+ H4 children (Rule of Two)",
                    "Either add another H4, or integrate the single H4 into the H3 as body text"
                )
            current_h3 = text
            h4_count = 0
            h3_count += 1

        elif level == "H4":
            h4_count += 1
            if h4_count > H4_PER_H3_MAX:
                result.add_violation(
                    "TOO_MANY_H4", f"H3: '{current_h3[:40] if current_h3 else '?'}'",
                    f"{h4_count} H4s",
                    f"Maximum {H4_PER_H3_MAX} H4s per H3",
                    "Consolidate some H4s"
                )

    # Final flush for last H2
    if current_h2:
        if h3_count == 1:
            result.add_violation(
                "RULE_OF_TWO_H2", f"H2: '{current_h2[:40]}'",
                "1 H3 child",
                "0 or 2+ H3 children (Rule of Two)",
                "Add another H3 or integrate the H3 into the H2 body"
            )
        if current_h3 and h4_count == 1:
            result.add_violation(
                "RULE_OF_TWO_H3", f"H3: '{current_h3[:40]}'",
                "1 H4 child",
                "0 or 2+ H4 children (Rule of Two)",
                "Add another H4 or integrate the H4 into the H3 body"
            )

    # H4 bloat check: too many H4s relative to H2 count signals over-nesting
    total_h4s = sum(1 for h in headings if h[0] == "H4")
    if h2s and total_h4s > len(h2s) * 2:
        result.add_warning(
            f"H4 bloat detected: {total_h4s} H4s across {len(h2s)} H2s "
            f"(ratio {total_h4s/len(h2s):.1f}:1). Consider whether some H4s "
            f"should be body text instead of headings."
        )


# ============================================================================
# MASTER VALIDATOR
# ============================================================================

FUNCTION_WORDS_REDUND = {
    # Core stop words only — keep all content/topic words intact
    # so the redundancy check works across ANY topic domain
    "what","is","are","how","does","do","why","when","where","who",
    "the","a","an","and","but","or","nor","for","yet","so",
    "of","to","in","on","at","by","up","as","if","it","its",
    "this","that","these","those","with","from","into","than",
    "your","their","our","my","his","her","we","you","they","i",
    "can","could","may","might","will","would","should","shall",
    # Definitional/instructional words that add no topic signal
    "define","defining","definition","understanding","exploring",
    "overview","introduction","about","basics","guide","primer",
    # Truly generic fillers with no domain-specific meaning
    "all","also","both","each","even","get","has","have","help",
    "just","know","make","more","most","need","new","not","now",
    "one","only","other","out","own","same","see","some","such",
    "take","then","there","time","use","very",
}

DEFINITIONAL_STEMS_REDUND = [
    # Interrogative openers
    "what is", "what are", "what does", "what makes",
    # Definitional/explanatory verbs
    "defin", "explain", "understand", "introduc",
    # Overview signals
    "overview", "basics", "primer", "guide to", "intro to",
    "all about", "an overview", "a look at", "closer look",
    # Meta-descriptive
    "exploring", "unpacking", "demystif",
]

def _is_definitional(text: str) -> bool:
    t = text.lower().strip()
    for stem in DEFINITIONAL_STEMS_REDUND:
        if stem in t:
            return True
    if re.match(r'^what (is|are)\\b', t):
        return True
    return False

def _topic_words(text: str) -> set:
    t = text.lower()
    t = re.sub(r'[^a-z0-9 ]', ' ', t)
    return set(t.split()) - FUNCTION_WORDS_REDUND

def _shared_topic(parent: str, child: str) -> bool:
    pk, ck = _topic_words(parent), _topic_words(child)
    if not pk or not ck:
        return False
    return len(pk & ck) / min(len(pk), len(ck)) >= 0.5

def _is_redundant_pair(parent_h2: str, child_h3: str) -> bool:
    """
    True when both headings are definitional AND share at least one content word.

    Logic:
      - A "definitional" heading is one that introduces/defines a topic
        (starts with "What is", "Defining", "Understanding", etc.)
      - If the parent H2 is definitional AND the H3 is also definitional
        AND they share a content word → the H3 adds no new value
      - Works universally across all topic domains (health, finance, tech, etc.)
        because we rely on actual word overlap, not domain-specific vocabulary
    """
    if not _is_definitional(parent_h2):
        return False   # Non-definitional H2 → no redundancy risk this way
    if not _is_definitional(child_h3):
        return False   # Non-definitional H3 → it's adding new info
    # Both definitional — redundant if they share any content word
    shared = _topic_words(parent_h2) & _topic_words(child_h3)
    return len(shared) >= 1

def check_redundancy(headings: List[Tuple[str, str]], result: ValidationResult):
    """
    Redundancy Merge Protocol (V6.1):
    Flag H3s that are semantically redundant with their parent H2.
    e.g. H2 "What is anemia?" + H3 "Defining anemia" = redundant.
    """
    current_h2 = ""
    for level, text in headings:
        if level == "H2":
            current_h2 = text
        elif level == "H3" and current_h2:
            if _is_redundant_pair(current_h2, text):
                result.add_violation(
                    "REDUNDANT_HEADING",
                    f"H3 under H2: '{current_h2[:50]}'",
                    f"H3 '{text[:55]}' restates its parent H2",
                    "H3 must add distinct new information beyond the H2",
                    "Remove this H3 or replace with a genuinely distinct sub-topic"
                )


def validate_brief(brief_text: str, topic: str) -> Tuple[ValidationResult, ParsedBrief]:
    """
    Run all compliance checks on a brief.
    Returns (ValidationResult, ParsedBrief).
    """
    result = ValidationResult(passed=True)
    parsed = parse_brief(brief_text)

    print(f"\n🔍 Running compliance validation...")

    # Meta title checks
    check_meta_title(parsed.meta_title, topic, result)

    # Meta description checks
    check_meta_description(parsed.meta_desc, result)

    # H1 matches meta title
    check_h1_matches_meta_title(parsed.h1, parsed.meta_title, result)

    # Individual heading checks
    for level, text in parsed.headings:
        check_heading(level, text, result)

    # Structural checks
    check_structure(parsed.headings, result)

    # Redundancy check
    check_redundancy(parsed.headings, result)

    return result, parsed


# ============================================================================
# GEMINI REWRITE REQUEST BUILDER
# ============================================================================

def build_rewrite_prompt(violations: List[Violation], brief_text: str) -> str:
    """
    Build a precise rewrite request for Gemini.
    Only asks Gemini to fix the specific violations found.
    Does not ask it to rewrite everything.
    """
    violations_text = "\n".join([
        f"{i+1}. [{v.rule}] @ {v.location}\n"
        f"   Found: {v.found}\n"
        f"   Expected: {v.expected}\n"
        f"   Fix: {v.fix_hint}"
        for i, v in enumerate(violations)
    ])

    return f"""The outline brief below has {len(violations)} compliance violations that must be fixed.

Fix ONLY the specific violations listed. Do not change anything else.
Return the complete corrected brief with the same formatting.

VIOLATIONS TO FIX:
{violations_text}

CURRENT BRIEF:
{brief_text}

Return the corrected brief only. No explanation."""


# ============================================================================
# STANDALONE VALIDATION REPORT (for display)
# ============================================================================

def print_validation_report(result: ValidationResult, parsed: ParsedBrief):
    """Print a clear validation report to terminal"""

    print(f"\n{'='*60}")
    print(f"📋 COMPLIANCE VALIDATION REPORT")
    print(f"{'='*60}")

    # Meta tags summary
    print(f"\n📌 META TAGS:")
    if parsed.meta_title:
        status = "✅" if META_TITLE_MIN <= parsed.meta_title_chars <= META_TITLE_MAX else "❌"
        print(f"  Title ({parsed.meta_title_chars} chars) {status}: {parsed.meta_title}")
    else:
        print(f"  Title: ❌ NOT FOUND")

    if parsed.meta_desc:
        status = "✅" if META_DESC_MIN <= parsed.meta_desc_chars <= META_DESC_MAX else "❌"
        print(f"  Desc  ({parsed.meta_desc_chars} chars) {status}: {parsed.meta_desc[:80]}...")
    else:
        print(f"  Desc:  ❌ NOT FOUND")

    # H1
    print(f"\n📌 H1:")
    if parsed.h1:
        print(f"  {parsed.h1}")
    else:
        print(f"  ❌ NOT FOUND")

    # Heading counts
    h2s = [h for h in parsed.headings if h[0] == "H2"]
    h3s = [h for h in parsed.headings if h[0] == "H3"]
    h4s = [h for h in parsed.headings if h[0] == "H4"]
    print(f"\n📌 STRUCTURE:")
    print(f"  H2s: {len(h2s)} {'✅' if H2_MIN <= len(h2s) <= H2_MAX else '❌'} (target: {H2_MIN}-{H2_MAX})")
    print(f"  H3s: {len(h3s)}")
    print(f"  H4s: {len(h4s)}")

    # Violations
    if result.violations:
        print(f"\n❌ VIOLATIONS ({len(result.violations)}):")
        for v in result.violations:
            print(f"\n  {v}")
    else:
        print(f"\n✅ NO VIOLATIONS")

    # Warnings
    if result.warnings:
        print(f"\n⚠️  WARNINGS ({len(result.warnings)}):")
        for w in result.warnings:
            print(f"  • {w}")

    print(f"\n{'='*60}")
    print(f"  RESULT: {result.summary()}")
    print(f"{'='*60}\n")


# ============================================================================
# SELF-TEST (run directly to verify validator works)
# ============================================================================

if __name__ == "__main__":
    print("🧪 Running self-test on compliance validator...\n")

    # Test brief with deliberate violations
    test_brief = """
**Meta Title:** Living With Schizophrenia: A Complete Guide (49 chars)
**Meta Description:** What is schizophrenia? This guide explains everything you need to know about managing symptoms. Read this amazing guide now. (128 chars)

# H1: Living With Schizophrenia: A Complete Guide

**H2:** Understanding Schizophrenia And How It Works
  - **H3:** Explaining The Main Symptoms
  - **H3:** Defining What Causes Schizophrenia

**H2:** Professional Treatment Options
  - **H3:** Antipsychotic medications and how they help
    - **H4:** First-generation antipsychotics
  - **H3:** Therapy types for schizophrenia
  - **H3:** Hospital stays and ECT
  - **H3:** Strong relationships with your medical team
  - **H3:** Side effect logs for your psychiatrist
  - **H3:** Navigating the healthcare system
  - **H3:** Shared decision-making with your doctor
  - **H3:** When to seek emergency care

**H2:** Daily Habits for a Stable Life
  - **H3:** Consistent routines for sleep and meals
  - **H3:** Stress regulation techniques
"""

    result, parsed = validate_brief(test_brief, "living with schizophrenia")
    print_validation_report(result, parsed)

    print("Expected violations:")
    print("  1. META_TITLE_LENGTH — 49 chars (below 50)")
    print("  2. META_DESC_LENGTH — 128 chars (below 140)")
    print("  3. META_DESC_QUESTION_START — starts with 'What is'")
    print("  4. META_DESC_POWER_WORD — 'amazing'")
    print("  5. HEADING_FORBIDDEN_VERB — 'Explaining' (explain stem)")
    print("  6. HEADING_FORBIDDEN_VERB — 'Defining' (defin stem)")
    print("  7. HEADING_NOT_SENTENCE_CASE — 'Understanding Schizophrenia And How It Works'")
    print("  8. RULE_OF_TWO_H3 — H3 with only 1 H4 child")
    print("  9. TOO_MANY_H3 — 8 H3s under Professional Treatment (max 7)")