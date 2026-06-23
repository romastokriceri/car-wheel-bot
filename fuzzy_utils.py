"""
fuzzy_utils.py
──────────────
Спільні хелпери для нечіткого пошуку (fuzzy search), щоб пошук по шинах,
дискам та авто працював навіть якщо запит введено не 1-в-1 (одруки,
інший порядок слів, "205 55 16" замість "205/55 R16" тощо).

Використовує rapidfuzz (швидка C++ реалізація Левенштейна / token-based
скорів). Додай в requirements.txt: rapidfuzz>=3.0
"""
from __future__ import annotations
import re

from rapidfuzz import fuzz, process

# Скільки % схожості вважати "достатньо схоже, щоб показати користувачу".
# Підібрано емпірично: нижче — забагато сміття у видачі, вище — пропускає
# реальні одруки (одна переставлена/пропущена літера).
DEFAULT_SCORE_CUTOFF = 60.0


def normalize(text: str) -> str:
    """
    Зводить рядок до "канонічного" вигляду для порівняння:
      - нижній регістр
      - прибирає пробіли, слеші, тире, крапки
    Завдяки цьому "205/55 R16", "205 55 16", "205-55-r16" стають
    практично однаковими рядками для порівняння.
    """
    text = (text or "").lower().strip()
    text = re.sub(r"[\s/\\\-\.]+", "", text)
    return text


def best_matches(
    query: str,
    candidates: list[tuple[str, object]],
    limit: int = 15,
    score_cutoff: float = DEFAULT_SCORE_CUTOFF,
) -> list[tuple[object, float]]:
    """
    Нечітко шукає query серед candidates.

    candidates: список (searchable_text, payload) — payload може бути
                будь-чим (dict рядка з таблиці, WheelSpec, тощо).

    Повертає [(payload, score), ...] відсортовані за спаданням score
    (0–100), відфільтровані по score_cutoff.
    """
    q = normalize(query)
    if not q or not candidates:
        return []

    choices = {i: normalize(text) for i, (text, _payload) in enumerate(candidates)}
    raw_matches = process.extract(
        q,
        choices,
        scorer=fuzz.WRatio,
        limit=limit,
        score_cutoff=score_cutoff,
    )
    return [(candidates[key][1], score) for _matched, score, key in raw_matches]
