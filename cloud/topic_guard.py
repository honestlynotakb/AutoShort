#!/usr/bin/env python3
"""Semantic & Concept-Level Topic Guard (Gate 1 Deduplication Engine).

Enforces strict concept-level uniqueness before script generation:
1. 90-day concept blacklist enforcement (phrase, token, concept_key, bigram & title similarity).
2. Canonical concept_key (2-3 root keywords) and core_phenomenon validation.
3. Full-history checking across topic_registry, publication_history, video_history, and _published.md.
4. Stem-normalized bigram Jaccard similarity (rejected if > 0.35).
5. Normalized title/topic token Jaccard similarity (rejected if > 0.35).
6. Exact normalized string & SequenceMatcher syntactic fallback checks.
"""
from __future__ import annotations

import functools
import json
import re
import difflib
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, Any
from cloud.state_manager import StateManager, get_state_manager

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SLOTS_FILE = ROOT / "config" / "slots.json"

# Common english and prompt stop words that dilute semantic comparison
STOP_WORDS: Set[str] = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can", "can't", "cannot", "could",
    "couldn't", "did", "didn't", "do", "does", "doesn't", "doing", "don't", "down",
    "during", "each", "few", "for", "from", "further", "had", "hadn't", "has",
    "hasn't", "have", "haven't", "having", "he", "her", "here", "hers", "herself",
    "him", "himself", "his", "how", "i", "if", "in", "into", "is", "isn't", "it",
    "it's", "its", "itself", "let's", "me", "more", "most", "mustn't", "my",
    "myself", "no", "nor", "not", "of", "off", "on", "once", "only", "or", "other",
    "ought", "our", "ours", "ourselves", "out", "over", "own", "same", "shan't",
    "she", "should", "shouldn't", "so", "some", "such", "than", "that", "the",
    "their", "theirs", "them", "themselves", "then", "there", "there's", "these",
    "they", "this", "those", "through", "to", "too", "under", "until", "up",
    "very", "was", "wasn't", "we", "were", "weren't", "what", "what's", "when",
    "where", "which", "while", "who", "whom", "why", "with", "won't", "would",
    "wouldn't", "you", "your", "yours", "yourself", "yourselves",
    # YouTube and formatting stop words
    "shorts", "short", "video", "actually", "really", "happens", "happen", "happened",
    "would", "could", "inside", "truth", "behind", "know", "never", "ever"
}


@functools.lru_cache(maxsize=4096)
def normalize_text(text: str) -> str:
    """Removes punctuation, quotes, #shorts, and collapses whitespace."""
    if not text:
        return ""
    clean = str(text).lower()
    clean = re.sub(r'#shorts', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'[^\w\s]', ' ', clean)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean


@functools.lru_cache(maxsize=4096)
def stem_word(word: str) -> str:
    """Lightweight deterministic English stemmer for plural/verb normalization."""
    w = word.lower().strip()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ing") and len(w) > 5:
        return w[:-3]
    if w.endswith("ied") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("ed") and len(w) > 4:
        return w[:-2]
    if w.endswith("es") and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and len(w) > 3 and not w.endswith("ss"):
        return w[:-1]
    return w


@functools.lru_cache(maxsize=4096)
def _cached_stemmed_tokens(text: str, filter_stop_words: bool = True) -> Tuple[str, ...]:
    norm = normalize_text(text)
    tokens: List[str] = []
    for w in norm.split():
        if len(w) < 3:
            continue
        if filter_stop_words and w in STOP_WORDS:
            continue
        tokens.append(stem_word(w))
    return tuple(tokens)


def extract_stemmed_tokens(text: str, filter_stop_words: bool = True) -> List[str]:
    """Extracts ordered stemmed tokens from text."""
    return list(_cached_stemmed_tokens(str(text or ""), filter_stop_words))


def extract_content_tokens(text: str) -> Set[str]:
    """Extracts informative content word stems, filtering out common stop words."""
    return set(_cached_stemmed_tokens(str(text or ""), True))


def extract_stem_bigrams(tokens: List[str]) -> Set[Tuple[str, str]]:
    """Builds adjacent stem-normalized word bigrams from an ordered token list."""
    if len(tokens) < 2:
        return set()
    return {(tokens[i], tokens[i + 1]) for i in range(len(tokens) - 1)}


@functools.lru_cache(maxsize=4096)
def normalize_concept_key(concept_key: str) -> str:
    """Normalizes a canonical concept_key into lowercase underscore-joined root tokens."""
    if not concept_key:
        return ""
    raw_parts = re.split(r'[^a-zA-Z0-9]+', str(concept_key).lower().strip())
    roots: List[str] = []
    for part in raw_parts:
        if not part or part in STOP_WORDS:
            continue
        stemmed = stem_word(part)
        if stemmed and stemmed not in roots:
            roots.append(stemmed)
    return "_".join(roots)


def extract_concept_key_tokens(concept_key: str) -> Set[str]:
    """Extracts stemmed root tokens from a concept_key."""
    norm_ck = normalize_concept_key(str(concept_key or ""))
    if not norm_ck:
        return set()
    return {p for p in norm_ck.split("_") if p}


def validate_concept_metadata(concept_key: str, core_phenomenon: str) -> Tuple[bool, str, str]:
    """Validates canonical concept_key (2-3 root keywords) and non-empty core_phenomenon."""
    raw_parts = [p for p in re.split(r'[^a-zA-Z0-9]+', str(concept_key or "").lower().strip()) if p]
    norm_ck = normalize_concept_key(concept_key)
    roots = [r for r in norm_ck.split("_") if r]
    if len(raw_parts) < 2 or len(raw_parts) > 3 or len(roots) < 2 or len(roots) > 3:
        return (
            False,
            f"Invalid concept_key '{concept_key}': must contain 2-3 normalized root keywords.",
            norm_ck,
        )
    phenom = str(core_phenomenon or "").strip()
    if len(phenom) < 5:
        return (
            False,
            "Missing or too-short core_phenomenon declaration.",
            norm_ck,
        )
    return True, "Valid concept metadata.", norm_ck


def compute_jaccard_similarity(tokens_a: Set[Any], tokens_b: Set[Any]) -> float:
    """Computes Jaccard index between two sets."""
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a.intersection(tokens_b)
    union = tokens_a.union(tokens_b)
    return len(intersection) / len(union)


def compute_sequence_similarity(text_a: str, text_b: str) -> float:
    """Computes character sequence similarity ratio via SequenceMatcher."""
    norm_a = normalize_text(text_a)
    norm_b = normalize_text(text_b)
    if not norm_a or not norm_b:
        return 0.0
    return difflib.SequenceMatcher(None, norm_a, norm_b).ratio()


_BLACKLIST_CACHE: Dict[str, Tuple[int, List[str]]] = {}


def load_concept_blacklist(slots_file: Optional[Path] = None) -> List[str]:
    """Loads 90_day_concept_blacklist from config/slots.json safely."""
    target = Path(slots_file) if slots_file else DEFAULT_SLOTS_FILE
    if not target.exists():
        return []
    try:
        key = str(target.resolve())
        mtime = target.stat().st_mtime_ns
        cached = _BLACKLIST_CACHE.get(key)
        if cached and cached[0] == mtime:
            return list(cached[1])
        data = json.loads(target.read_text(encoding="utf-8"))
        bl = data.get("90_day_concept_blacklist", [])
        if isinstance(bl, list):
            parsed = [str(x).strip() for x in bl if str(x).strip()]
            _BLACKLIST_CACHE[key] = (mtime, parsed)
            return list(parsed)
    except Exception:
        pass
    return []


class TopicGuard:
    """Gate 1 Concept & Semantic Topic Uniqueness Auditor."""

    def __init__(
        self,
        state_mgr: Optional[StateManager] = None,
        max_jaccard_threshold: float = 0.35,
        max_bigram_threshold: float = 0.35,
        max_sequence_threshold: float = 0.70,
        blacklist: Optional[List[str]] = None,
        slots_file: Optional[Path] = None,
    ):
        self.state_mgr = state_mgr or get_state_manager()
        self.max_jaccard = max_jaccard_threshold
        self.max_bigram = max_bigram_threshold
        self.max_sequence = max_sequence_threshold
        self.blacklist: List[str] = (
            [str(x).strip() for x in blacklist if str(x).strip()]
            if blacklist is not None
            else load_concept_blacklist(slots_file=slots_file)
        )
        self._compiled_blacklist = []
        for item in self.blacklist:
            bl_norm = normalize_text(item)
            if not bl_norm:
                continue
            bl_ordered = extract_stemmed_tokens(item, filter_stop_words=True)
            self._compiled_blacklist.append((
                item,
                bl_norm,
                re.compile(r'\b' + re.escape(bl_norm) + r'\b'),
                normalize_concept_key(item),
                extract_concept_key_tokens(item),
                set(bl_ordered) or set(bl_norm.split()),
                extract_stem_bigrams(bl_ordered),
            ))

    def _check_blacklist(
        self,
        candidate_norm: str,
        candidate_title_norm: str,
        candidate_ck_norm: str,
        candidate_ck_tokens: Set[str],
        candidate_title_tokens: Set[str],
        candidate_all_tokens: Set[str],
        candidate_bigrams: Set[Tuple[str, str]],
        candidate_combined_text: str,
    ) -> Optional[str]:
        """Checks candidate against 90_day_concept_blacklist."""
        for (item, bl_norm, bl_re, bl_ck_norm, bl_ck_tokens, bl_tokens, bl_bigrams) in self._compiled_blacklist:

            # 1. Exact concept_key or phrase containment
            if candidate_ck_norm and bl_ck_norm and candidate_ck_norm == bl_ck_norm:
                return f"Blacklisted concept_key match ('{item}') — concept similarity/overlap blocked."

            if bl_re.search(candidate_combined_text):
                return f"Blacklisted concept phrase '{item}' detected — concept overlap blocked."

            # 2. All stemmed tokens of blacklist entry present in candidate
            if bl_tokens and bl_tokens.issubset(candidate_all_tokens):
                return f"Blacklisted concept tokens {sorted(bl_tokens)} match '{item}' — overlap blocked."

            # 3. concept_key token Jaccard > threshold
            if candidate_ck_tokens and bl_ck_tokens:
                ck_j = compute_jaccard_similarity(candidate_ck_tokens, bl_ck_tokens)
                if ck_j > self.max_jaccard:
                    return f"Blacklisted concept_key similarity {ck_j:.2f} > {self.max_jaccard:.2f} with '{item}'."

            # 4. Stem-normalized bigram Jaccard > threshold
            if candidate_bigrams and bl_bigrams:
                bg_j = compute_jaccard_similarity(candidate_bigrams, bl_bigrams)
                if bg_j > self.max_bigram:
                    return f"Blacklisted bigram similarity {bg_j:.2f} > {self.max_bigram:.2f} with '{item}'."

            # 5. Title token Jaccard > threshold
            title_j = compute_jaccard_similarity(candidate_title_tokens, bl_tokens)
            if title_j > self.max_jaccard:
                return f"Blacklisted title token similarity {title_j:.2f} > {self.max_jaccard:.2f} with '{item}'."

        return None

    def evaluate_topic_uniqueness(
        self,
        candidate_topic: str,
        candidate_title: str = "",
        concept_key: str = "",
        core_phenomenon: str = "",
        require_concept_metadata: bool = False,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """Audits candidate topic against the 90-day blacklist and entire historical registry.

        Returns:
            (is_unique, reason, matching_record)
        """
        candidate_norm = normalize_text(candidate_topic)
        candidate_title_norm = normalize_text(candidate_title)
        if not candidate_norm:
            return False, "Candidate topic is empty or invalid.", None

        if require_concept_metadata:
            valid_meta, meta_reason, norm_ck = validate_concept_metadata(concept_key, core_phenomenon)
            if not valid_meta:
                return False, meta_reason, None
        else:
            norm_ck = normalize_concept_key(concept_key)

        candidate_ck_tokens = extract_concept_key_tokens(norm_ck)
        candidate_title_tokens = extract_content_tokens(candidate_title) if candidate_title else extract_content_tokens(candidate_topic)
        candidate_topic_title_tokens = extract_content_tokens(candidate_topic) | candidate_title_tokens
        candidate_all_tokens = set(candidate_topic_title_tokens) | candidate_ck_tokens | extract_content_tokens(core_phenomenon)

        candidate_ordered_stems = extract_stemmed_tokens(
            f"{candidate_topic} {candidate_title} {core_phenomenon}",
            filter_stop_words=True,
        )
        candidate_bigrams = extract_stem_bigrams(candidate_ordered_stems)
        candidate_combined_text = normalize_text(
            f"{candidate_topic} {candidate_title} {concept_key.replace('_', ' ')} {core_phenomenon}"
        )

        # Retrieve ENTIRE active & historical records across all state registries
        records = self.state_mgr.get_all_historical_concept_records()

        # Pass 1: Exact normalized topic, title, and concept_key matching
        for rec in records:
            prev_topic = rec.get("topic", "")
            prev_title = rec.get("title", "")
            prev_ck = rec.get("concept_key", "")
            prev_norm = normalize_text(prev_topic)
            prev_title_norm = normalize_text(prev_title)
            prev_ck_norm = normalize_concept_key(prev_ck)

            if candidate_norm == prev_norm:
                return False, f"Exact topic match with previously registered: '{prev_topic}'", rec
            if candidate_title_norm and prev_title_norm and candidate_title_norm == prev_title_norm:
                return False, f"Exact title match with previously registered: '{prev_title}'", rec
            if norm_ck and prev_ck_norm and norm_ck == prev_ck_norm:
                return False, f"Exact concept_key match '{norm_ck}' with '{prev_topic}'", rec

        # Pass 2: 90-day concept blacklist enforcement
        bl_reason = self._check_blacklist(
            candidate_norm=candidate_norm,
            candidate_title_norm=candidate_title_norm,
            candidate_ck_norm=norm_ck,
            candidate_ck_tokens=candidate_ck_tokens,
            candidate_title_tokens=candidate_title_tokens,
            candidate_all_tokens=candidate_all_tokens,
            candidate_bigrams=candidate_bigrams,
            candidate_combined_text=candidate_combined_text,
        )
        if bl_reason:
            return False, bl_reason, {"blacklisted": True, "reason": bl_reason}

        # Pass 2: Concept-key, stem-normalized bigrams, title token Jaccard (> 0.35), & syntactic checks
        for rec in records:
            prev_topic = rec.get("topic", "")
            prev_title = rec.get("title", "")
            prev_ck = rec.get("concept_key", "")
            prev_cp = rec.get("core_phenomenon", "")

            prev_ck_tokens = extract_concept_key_tokens(prev_ck)
            prev_title_tokens = extract_content_tokens(prev_title) if prev_title else extract_content_tokens(prev_topic)
            prev_topic_title_tokens = extract_content_tokens(prev_topic) | prev_title_tokens
            prev_ordered_stems = extract_stemmed_tokens(
                f"{prev_topic} {prev_title} {prev_cp}",
                filter_stop_words=True,
            )
            prev_bigrams = extract_stem_bigrams(prev_ordered_stems)

            # 2a. Concept key overlap (> 0.35)
            if candidate_ck_tokens and prev_ck_tokens:
                ck_jaccard = compute_jaccard_similarity(candidate_ck_tokens, prev_ck_tokens)
                if ck_jaccard > self.max_jaccard:
                    return (
                        False,
                        f"Concept-key similarity {ck_jaccard:.2f} > {self.max_jaccard:.2f} with '{prev_topic}'",
                        rec,
                    )

            # 2b. Stem-normalized bigram Jaccard (> 0.35)
            if candidate_bigrams and prev_bigrams:
                bigram_jaccard = compute_jaccard_similarity(candidate_bigrams, prev_bigrams)
                if bigram_jaccard > self.max_bigram:
                    return (
                        False,
                        f"Stem bigram similarity {bigram_jaccard:.2f} > {self.max_bigram:.2f} with '{prev_topic}'",
                        rec,
                    )

            # 2c. Normalized title token Jaccard (> 0.35)
            title_jaccard = compute_jaccard_similarity(candidate_title_tokens, prev_title_tokens)
            if title_jaccard > self.max_jaccard:
                overlap = sorted(candidate_title_tokens.intersection(prev_title_tokens))
                return (
                    False,
                    f"Title token overlap: Jaccard similarity {title_jaccard:.2f} > {self.max_jaccard:.2f} "
                    f"(shared keywords: {overlap}) with '{prev_topic}'",
                    rec,
                )

            # 2d. Topic + title token Jaccard (> 0.35)
            topic_jaccard = compute_jaccard_similarity(candidate_topic_title_tokens, prev_topic_title_tokens)
            if topic_jaccard > self.max_jaccard:
                overlap = sorted(candidate_topic_title_tokens.intersection(prev_topic_title_tokens))
                return (
                    False,
                    f"Semantic overlap: Jaccard similarity {topic_jaccard:.2f} > {self.max_jaccard:.2f} "
                    f"(shared keywords: {overlap}) with '{prev_topic}'",
                    rec,
                )

            # 2e. Character sequence similarity fallback
            has_shared_token = bool(candidate_topic_title_tokens.intersection(prev_topic_title_tokens))
            norm_b = normalize_text(prev_topic)
            if has_shared_token or (
                candidate_norm and norm_b and
                (2.0 * min(len(candidate_norm), len(norm_b)) / (len(candidate_norm) + len(norm_b))) >= 0.85
            ):
                seq_sim = compute_sequence_similarity(candidate_topic, prev_topic)
                if (seq_sim >= 0.85) or (seq_sim >= self.max_sequence and has_shared_token):
                    return (
                        False,
                        f"Syntactic similarity: Sequence ratio {seq_sim:.2f} >= {self.max_sequence:.2f} with '{prev_topic}'",
                        rec,
                    )

        return True, "Topic passed all Gate 1 concept and semantic uniqueness checks.", None

    def reserve_if_unique(
        self,
        candidate_topic: str,
        candidate_title: str,
        slot_id: str,
        run_id: str,
        concept_key: str = "",
        core_phenomenon: str = "",
        require_concept_metadata: bool = False,
    ) -> Tuple[bool, str]:
        """Atomically checks uniqueness and reserves topic for current run."""
        is_unique, reason, _ = self.evaluate_topic_uniqueness(
            candidate_topic=candidate_topic,
            candidate_title=candidate_title,
            concept_key=concept_key,
            core_phenomenon=core_phenomenon,
            require_concept_metadata=require_concept_metadata,
        )
        if not is_unique:
            return False, reason

        reserved = self.state_mgr.reserve_topic(
            topic=candidate_topic,
            title=candidate_title,
            slot_id=str(slot_id),
            run_id=str(run_id),
            concept_key=normalize_concept_key(concept_key) if concept_key else "",
            core_phenomenon=str(core_phenomenon or "").strip(),
        )
        if not reserved:
            return False, "Topic was concurrently reserved by another active run."

        return True, "Topic successfully verified and reserved."

    def build_gemini_rejection_constraint(
        self,
        rejected_topics: List[Tuple[str, str]],
        max_items: int = 12,
    ) -> str:
        """Constructs an explicit, deduplicated negative constraint prompt for Gemini retry attempts."""
        if not rejected_topics:
            return ""

        deduped: List[Tuple[str, str]] = []
        seen_topics: Set[str] = set()
        seen_pairs: Set[Tuple[str, str]] = set()

        for raw_topic, raw_reason in rejected_topics:
            topic = str(raw_topic or "").strip()
            reason = str(raw_reason or "").strip()
            norm_topic = normalize_text(topic)
            norm_reason = reason.lower()
            if norm_topic:
                if norm_topic in seen_topics:
                    continue
                seen_topics.add(norm_topic)
            else:
                pair = ("", norm_reason)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
            deduped.append((topic or "<unnamed>", reason or "Rejected by guard"))

        if not deduped:
            return ""

        # Collect colliding concept_keys and root keywords across all rejected items
        colliding_concepts: List[str] = []
        seen_concepts: Set[str] = set()

        def _add_concept(token: str) -> None:
            clean = str(token or "").strip().strip("'\"`")
            low = clean.lower()
            if clean and len(clean) >= 3 and low not in seen_concepts:
                seen_concepts.add(low)
                colliding_concepts.append(clean)

        for topic, reason in deduped:
            # Extract explicit concept_key or shared keywords from guard rejection reasons
            for m in re.finditer(r"concept_key(?:\s+match)?\s+'([^']+)'", reason, flags=re.IGNORECASE):
                _add_concept(m.group(1))
            for m in re.finditer(r"shared keywords:\s*\[([^\]]+)\]", reason, flags=re.IGNORECASE):
                for kw in m.group(1).split(","):
                    _add_concept(kw)
            for m in re.finditer(r"Blacklisted concept[^']*'([^']+)'", reason, flags=re.IGNORECASE):
                _add_concept(m.group(1))
            # Extract root content tokens from the rejected topic itself
            for tok in sorted(extract_content_tokens(topic)):
                _add_concept(tok)

        total_count = len(deduped)
        capped = deduped[-max_items:] if max_items > 0 and total_count > max_items else deduped

        header = "\nCRITICAL NEGATIVE CONSTRAINTS (DO NOT REPEAT OR APPROXIMATE):"
        if total_count > len(capped):
            header = (
                f"\nCRITICAL NEGATIVE CONSTRAINTS (DO NOT REPEAT OR APPROXIMATE; "
                f"showing latest {len(capped)} of {total_count} rejections):"
            )
        lines = [header]
        if colliding_concepts:
            lines.append(
                " - COLLIDING CONCEPT KEYS / ROOT KEYWORDS TO STEER CLEAR OF: "
                + ", ".join(colliding_concepts[:24])
            )
        for topic, reason in capped:
            lines.append(f" - REJECTED: \"{topic}\" (Reason: {reason})")
        lines.append("You MUST pick a COMPLETELY DISTINCT subject matter, mechanism, and physical reality.")
        return "\n".join(lines)
