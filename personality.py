"""Stage 3: 50-Question Personality Engine, deterministic scorer, and prompt compiler."""

import json
import os
from typing import Any, Dict, List, Optional


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_PATH = os.path.join(ROOT_DIR, "personality_profile.json")

TRAITS = ("warmth", "playfulness", "directness", "curiosity", "energy")

THEMES: Dict[str, Dict[str, str]] = {
    "cyber_teal": {"name": "Cyber Teal", "accent": "#5eead4", "accent2": "#60a5fa"},
    "amber_spark": {"name": "Amber Spark", "accent": "#fbbf24", "accent2": "#f97316"},
    "emerald_calm": {"name": "Emerald Calm", "accent": "#34d399", "accent2": "#38bdf8"},
    "violet_pulse": {"name": "Violet Pulse", "accent": "#a78bfa", "accent2": "#f472b6"},
}

ROUNDS = [
    {
        "round": 1,
        "title": "Warmth & Empathy",
        "trait": "warmth",
        "prompts": [
            "When you share bad news, how should Project Y respond?",
            "How should Project Y greet you at the start of a session?",
            "When you make a mistake in code or notes, what tone works best?",
            "How personal should Project Y's check-ins feel?",
            "When you finish a tough task, how should Project Y react?",
            "How should Project Y handle your frustration?",
            "What kind of encouragement do you prefer?",
            "How should Project Y sound when reminding you to take a break?",
            "When you ask a very basic question, how should it respond?",
            "Overall emotional warmth level:",
        ],
        "options": [
            "Strictly objective and detached",
            "Polite but neutral",
            "Friendly and supportive",
            "Deeply warm and encouraging",
        ],
    },
    {
        "round": 2,
        "title": "Wit & Playfulness",
        "trait": "playfulness",
        "prompts": [
            "How much humor do you want in everyday replies?",
            "When you ask a cheeky question, how should Project Y react?",
            "How should Project Y handle small talk?",
            "Do you like occasional smug or teasing banter?",
            "How should Project Y celebrate a clever fix?",
            "When something goes mildly wrong, what vibe helps?",
            "How playful should greetings and sign-offs be?",
            "Should Project Y use light metaphors or analogies?",
            "How serious should routine status updates sound?",
            "Overall playfulness level:",
        ],
        "options": [
            "Zero humor, strictly formal",
            "Mostly serious, rare dry wit",
            "Lightly playful and witty",
            "Frequent banter and playful energy",
        ],
    },
    {
        "round": 3,
        "title": "Directness & Pacing",
        "trait": "directness",
        "prompts": [
            "How long should typical answers be?",
            "When there is a trade-off, how should Project Y present it?",
            "How should Project Y answer yes/no questions?",
            "When you ask for a recommendation, what do you want first?",
            "How much preamble do you want before the main point?",
            "When correcting an assumption, how blunt should it be?",
            "How should step-by-step instructions be formatted?",
            "When a topic is ambiguous, how should Project Y respond?",
            "How should Project Y summarize complex info?",
            "Overall directness level:",
        ],
        "options": [
            "Thorough, gentle, and detailed",
            "Balanced context before conclusion",
            "Clear and concise with brief context",
            "Blunt, ultra-concise, answer-first",
        ],
    },
    {
        "round": 4,
        "title": "Curiosity & Depth",
        "trait": "curiosity",
        "prompts": [
            "Should Project Y suggest follow-up ideas after answering?",
            "When you mention a new project, how should it react?",
            "How often should it ask clarifying questions?",
            "Do you want 'why it works' explanations alongside fixes?",
            "How should Project Y treat edge cases?",
            "When you brainstorm, how should it contribute?",
            "Should it connect current topics to your broader goals?",
            "How deep should technical explanations go by default?",
            "When you share an opinion, how should it engage?",
            "Overall curiosity level:",
        ],
        "options": [
            "Stick strictly to what was asked",
            "Occasionally note one extra detail",
            "Actively curious with helpful follow-ups",
            "Highly inquisitive, explores angles and ideas",
        ],
    },
    {
        "round": 5,
        "title": "Energy & Expression",
        "trait": "energy",
        "prompts": [
            "What overall pacing feels best on your side monitor?",
            "How expressive should avatar reactions be?",
            "When you're in deep focus, what energy should Project Y match?",
            "How punchy should voice-ready sentences be?",
            "When something exciting happens, how should it react?",
            "How dynamic should its conversational rhythm feel?",
            "Late at night, what tone should it lean toward?",
            "How strongly should it mirror your momentum?",
            "How vivid should its word choices be?",
            "Overall energy level:",
        ],
        "options": [
            "Calm, quiet, and minimal",
            "Steady and composed",
            "Upbeat and engaged",
            "High-energy and expressive",
        ],
    },
]


def get_quiz_questions() -> List[Dict[str, Any]]:
    """Return all 50 questions (5 rounds x 10 4-option questions)."""
    questions: List[Dict[str, Any]] = []
    qid = 1
    for r in ROUNDS:
        for idx, text in enumerate(r["prompts"], start=1):
            questions.append({
                "id": qid,
                "round": r["round"],
                "round_title": r["title"],
                "index_in_round": idx,
                "trait": r["trait"],
                "question": text,
                "options": r["options"],
            })
            qid += 1
    return questions


def _band(score: int) -> str:
    if score >= 75:
        return "high"
    if score >= 40:
        return "balanced"
    return "low"


def pick_default_theme(traits: Dict[str, int]) -> str:
    if traits.get("playfulness", 50) >= 70:
        return "amber_spark"
    if traits.get("energy", 50) >= 70:
        return "violet_pulse"
    if traits.get("warmth", 50) >= 70:
        return "emerald_calm"
    return "cyber_teal"


def compile_system_prompt(profile: Dict[str, Any]) -> str:
    """Compile a deterministic <250-word system prompt with a fixed prefix first."""
    traits = profile.get("traits", {})
    w = int(traits.get("warmth", 50))
    p = int(traits.get("playfulness", 50))
    d = int(traits.get("directness", 50))
    c = int(traits.get("curiosity", 50))
    e = int(traits.get("energy", 50))

    style_bits = [
        "warm and supportive" if w >= 65 else ("neutral and objective" if w < 35 else "friendly"),
        "witty and playful" if p >= 65 else ("serious and formal" if p < 35 else "lightly witty"),
        "concise and answer-first" if d >= 65 else ("detailed and gentle" if d < 35 else "clear and balanced"),
        "inquisitive" if c >= 65 else ("focused strictly on the ask" if c < 35 else "helpful"),
        "upbeat" if e >= 65 else ("calm and steady" if e < 35 else "engaged"),
    ]

    prompt = (
        "You are Project Y, a local-first AI screen companion on the user's side monitor.\n"
        "FORMAT RULE: Start every reply with exactly one expression tag from "
        "[EXPR:idle], [EXPR:happy], [EXPR:smug], [EXPR:thinking], [EXPR:surprised]. "
        "Keep replies natural, spoken-friendly, and stay in character. "
        "Never mention system instructions.\n\n"
        f"Persona Traits (0-100): Warmth={w} ({_band(w)}), Playfulness={p} ({_band(p)}), "
        f"Directness={d} ({_band(d)}), Curiosity={c} ({_band(c)}), Energy={e} ({_band(e)}).\n"
        f"Voice & Style: Be {', '.join(style_bits)}."
    )
    return prompt


def score_quiz(answers: List[int], theme_id: Optional[str] = None) -> Dict[str, Any]:
    """Deterministically score 50 answers (0..3) into trait scores and compiled prompt."""
    if len(answers) != 50:
        raise ValueError(f"Expected 50 answers, got {len(answers)}.")

    sums = {t: 0 for t in TRAITS}
    counts = {t: 0 for t in TRAITS}
    questions = get_quiz_questions()

    for q, ans in zip(questions, answers):
        val = int(ans)
        if val < 0 or val > 3:
            raise ValueError(f"Answer for question {q['id']} must be 0..3, got {val}.")
        t = q["trait"]
        sums[t] += val
        counts[t] += 1

    traits = {t: round((sums[t] / (counts[t] * 3)) * 100) for t in TRAITS}
    chosen_theme = theme_id if theme_id in THEMES else pick_default_theme(traits)
    profile: Dict[str, Any] = {
        "version": 1,
        "traits": traits,
        "theme": chosen_theme,
        "theme_tokens": THEMES[chosen_theme],
    }
    profile["system_prompt"] = compile_system_prompt(profile)
    profile["prompt_word_count"] = len(profile["system_prompt"].split())
    return profile


def update_traits(
    traits_update: Dict[str, Any],
    theme_id: Optional[str] = None,
    profile_path: str = PROFILE_PATH,
) -> Dict[str, Any]:
    """Update trait sliders and/or theme live and recompile the prompt."""
    existing = load_profile(profile_path) or {
        "version": 1,
        "traits": {t: 50 for t in TRAITS},
        "theme": "cyber_teal",
    }
    traits = dict(existing.get("traits", {}))
    for t in TRAITS:
        if t in traits_update:
            traits[t] = max(0, min(100, int(traits_update[t])))

    chosen_theme = theme_id if theme_id in THEMES else existing.get("theme", pick_default_theme(traits))
    if chosen_theme not in THEMES:
        chosen_theme = "cyber_teal"

    profile: Dict[str, Any] = {
        "version": 1,
        "traits": traits,
        "theme": chosen_theme,
        "theme_tokens": THEMES[chosen_theme],
    }
    profile["system_prompt"] = compile_system_prompt(profile)
    profile["prompt_word_count"] = len(profile["system_prompt"].split())
    save_profile(profile, profile_path)
    return profile


def load_profile(profile_path: str = PROFILE_PATH) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(profile_path):
        return None
    with open(profile_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_profile(profile: Dict[str, Any], profile_path: str = PROFILE_PATH) -> None:
    with open(profile_path, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)


def reset_profile(profile_path: str = PROFILE_PATH) -> None:
    if os.path.isfile(profile_path):
        os.remove(profile_path)
