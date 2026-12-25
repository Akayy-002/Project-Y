"""Stage 5: Active Memory ('Studies You') with transparent Markdown storage and live indexing."""

import datetime
import os
import re
from typing import Any, Dict, List, Optional, Tuple


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
MEMORY_DIR = os.path.join(ROOT_DIR, "memory")
CAPTURES_DIR = os.path.join(MEMORY_DIR, "captures")
USER_PROFILE_PATH = os.path.join(MEMORY_DIR, "user_profile.md")

CAPTURE_TRIGGER_RE = re.compile(
    r"^\s*(?:please\s+)?(?:remember\s+that|note\s+to\s+self|log\s+this)\s*[:,-]?\s*(.+)$",
    re.IGNORECASE,
)

PREFERENCE_RE = re.compile(
    r"\b(?:i\s+(?:prefer|like|love|hate|dislike|always\s+use|usually\s+use)|my\s+favorite\s+\w+\s+is)\s+([^.!?\n]+)",
    re.IGNORECASE,
)
HABIT_RE = re.compile(
    r"\b(?:i\s+(?:usually|always|often|every\s+day|every\s+morning|every\s+night)\s+[^.!?\n]+)",
    re.IGNORECASE,
)
CORRECTION_RE = re.compile(
    r"\b(?:actually,?\s+|correction:\s*|don't\s+call\s+me\s+|my\s+name\s+is\s+|i\s+switched\s+to\s+)([^.!?\n]+)",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _tokenize(text: str) -> set:
    return {w for w in _normalize(text).split() if len(w) > 2}


class MemoryEngine:
    """Markdown-backed memory with live in-memory index and session reflection."""

    def __init__(
        self,
        captures_dir: str = CAPTURES_DIR,
        profile_path: str = USER_PROFILE_PATH,
    ) -> None:
        self.captures_dir = captures_dir
        self.profile_path = profile_path
        os.makedirs(self.captures_dir, exist_ok=True)
        os.makedirs(os.path.dirname(self.profile_path), exist_ok=True)
        self._ensure_profile_file()
        self._index: List[Dict[str, Any]] = []
        self.refresh_index()

    def _ensure_profile_file(self) -> None:
        if not os.path.isfile(self.profile_path):
            with open(self.profile_path, "w", encoding="utf-8") as f:
                f.write(
                    "# User Profile\n\n"
                    "## Habits\n\n"
                    "## Preferences\n\n"
                    "## Corrections\n"
                )

    def refresh_index(self) -> None:
        """Load captures/*.md and user_profile.md into the live in-memory index."""
        entries: List[Dict[str, Any]] = []

        if os.path.isdir(self.captures_dir):
            for fname in sorted(os.listdir(self.captures_dir)):
                if not fname.endswith(".md"):
                    continue
                fpath = os.path.join(self.captures_dir, fname)
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                    for line in content.splitlines():
                        clean = line.lstrip("-* ").strip()
                        if clean and not clean.startswith("#"):
                            entries.append({
                                "source": f"captures/{fname}",
                                "text": clean,
                                "tokens": _tokenize(clean),
                                "mtime": os.path.getmtime(fpath),
                            })
                except OSError:
                    continue

        if os.path.isfile(self.profile_path):
            try:
                with open(self.profile_path, "r", encoding="utf-8") as f:
                    for line in f:
                        clean = line.lstrip("-* ").strip()
                        if clean and not clean.startswith("#"):
                            entries.append({
                                "source": "user_profile.md",
                                "text": clean,
                                "tokens": _tokenize(clean),
                                "mtime": os.path.getmtime(self.profile_path),
                            })
            except OSError:
                pass

        self._index = entries

    def try_capture(self, message: str) -> Optional[Dict[str, Any]]:
        """Detect instant capture triggers and write a dated Markdown note."""
        m = CAPTURE_TRIGGER_RE.match(message or "")
        if not m:
            return None

        note_text = m.group(1).strip()
        if not note_text:
            return None

        now = datetime.datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M:%S")
        fname = f"{date_str}.md"
        fpath = os.path.join(self.captures_dir, fname)

        is_new = not os.path.isfile(fpath)
        with open(fpath, "a", encoding="utf-8") as f:
            if is_new:
                f.write(f"# Captures — {date_str}\n\n")
            f.write(f"- [{time_str}] {note_text}\n")

        # Update live in-memory index immediately without restart
        self._index.append({
            "source": f"captures/{fname}",
            "text": f"[{time_str}] {note_text}",
            "tokens": _tokenize(note_text),
            "mtime": now.timestamp(),
        })

        return {
            "captured": True,
            "file": f"captures/{fname}",
            "note": note_text,
            "timestamp": f"{date_str} {time_str}",
        }

    def retrieve_context(self, query: str, max_chars: int = 550) -> str:
        """Retrieve relevant memory snippets without bloating prompt length."""
        q_tokens = _tokenize(query)
        scored: List[Tuple[float, str]] = []

        for item in self._index:
            overlap = len(q_tokens & item["tokens"]) if q_tokens else 0
            is_profile = 0.5 if item["source"] == "user_profile.md" else 0.0
            score = overlap * 2.0 + is_profile
            if overlap > 0 or item["source"] == "user_profile.md":
                scored.append((score, item["text"]))

        if not scored:
            return ""

        scored.sort(key=lambda x: x[0], reverse=True)
        lines: List[str] = []
        seen = set()
        total = 0
        for _score, text in scored:
            norm = _normalize(text)
            if norm in seen:
                continue
            seen.add(norm)
            bullet = f"- {text}"
            if total + len(bullet) + 1 > max_chars:
                break
            lines.append(bullet)
            total += len(bullet) + 1

        return "\n".join(lines)

    def _parse_profile_sections(self) -> Dict[str, List[str]]:
        sections: Dict[str, List[str]] = {"Habits": [], "Preferences": [], "Corrections": []}
        current = None
        if not os.path.isfile(self.profile_path):
            return sections
        with open(self.profile_path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if line.startswith("## "):
                    sec = line[3:].strip()
                    if sec in sections:
                        current = sec
                    else:
                        current = None
                elif line.startswith("- ") and current:
                    sections[current].append(line[2:].strip())
        return sections

    @staticmethod
    def _strip_timestamp(item: str) -> str:
        return re.sub(r"^\[\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\]\s*", "", item).strip()

    @staticmethod
    def _extract_subject_key(fact: str) -> str:
        norm = _normalize(fact)
        # Group contradictions like "prefer X" / "switched to X" / "my name is X"
        for prefix in ("i prefer ", "i like ", "i love ", "i hate ", "i dislike ", "my favorite ", "my name is ", "i switched to "):
            if norm.startswith(prefix):
                return prefix.strip()
        words = norm.split()
        return " ".join(words[:3]) if words else norm

    def reflect_session(self, messages: List[Dict[str, str]]) -> Dict[str, Any]:
        """Extract habits, preferences, and corrections with timestamps and deduplicate."""
        sections = self._parse_profile_sections()
        now_stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        added = 0
        updated = 0

        user_texts = [m.get("content", "") for m in messages if m.get("role") == "user"]
        candidates: List[Tuple[str, str]] = []

        for text in user_texts:
            for m in CORRECTION_RE.finditer(text):
                candidates.append(("Corrections", m.group(0).strip()))
            for m in PREFERENCE_RE.finditer(text):
                candidates.append(("Preferences", m.group(0).strip()))
            for m in HABIT_RE.finditer(text):
                candidates.append(("Habits", m.group(0).strip()))

        for sec, fact in candidates:
            clean_fact = fact.rstrip(".!?,; ").strip()
            if not clean_fact:
                continue
            norm_new = _normalize(clean_fact)
            key_new = self._extract_subject_key(clean_fact)

            existing = sections[sec]
            exact_dup = any(_normalize(self._strip_timestamp(e)) == norm_new for e in existing)
            if exact_dup:
                continue

            # Replace earlier contradictory entry sharing the same subject key (for Corrections/Preferences)
            replaced = False
            if sec in ("Corrections", "Preferences") and key_new:
                new_list = []
                for e in existing:
                    if self._extract_subject_key(self._strip_timestamp(e)) == key_new:
                        replaced = True
                    else:
                        new_list.append(e)
                existing = new_list

            existing.append(f"[{now_stamp}] {clean_fact}")
            # Cap per-section items so profile never bloats
            sections[sec] = existing[-12:]
            if replaced:
                updated += 1
            else:
                added += 1

        with open(self.profile_path, "w", encoding="utf-8") as f:
            f.write("# User Profile\n\n")
            for sec in ("Habits", "Preferences", "Corrections"):
                f.write(f"## {sec}\n")
                for item in sections[sec]:
                    f.write(f"- {item}\n")
                f.write("\n")

        self.refresh_index()
        return {"added": added, "updated": updated, "sections": {k: len(v) for k, v in sections.items()}}
