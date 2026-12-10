"""Прозвища преподавателей: извлечение из LLM-ответа, нормализация, профиль."""
from scraper.ai.profiler import build_profile
from scraper.ai.prompts import STUB_PROFILE
from scraper.ai.schemas import TeacherProfileLLM, normalize_nicknames


class _FakeAI:
    """Заглушка LLM: отдаёт заранее заданный JSON, без сети."""

    available = False

    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def complete_json(self, system: str, user: str, stub: dict | None = None) -> dict:
        return dict(self.payload)


def test_nicknames_are_normalized_and_filtered():
    raw = ["Чеча", " ЧЕЧА ", "препод", "а", "я" * 31, "12", "Чечик!"]
    assert normalize_nicknames(raw) == ["чеча", "чечик"]


def test_nicknames_accept_string_and_cap_at_five():
    assert normalize_nicknames("чеча, Чечик; Миша") == ["чеча", "чечик", "миша"]
    many = ["первый", "второй", "третий", "четвертый", "пятый", "шестой", "седьмой"]
    assert len(normalize_nicknames(many)) == 5


def test_nicknames_yo_is_normalized():
    assert normalize_nicknames(["Алёша"]) == ["алеша"]


def test_teacher_profile_parses_nicknames():
    profile = TeacherProfileLLM.model_validate(
        {
            "teaching_style": "практик",
            "strictness_score": 3,
            "requirements_summary": "Требует знания SQL",
            "exam_tips": "Готовиться по конспекту",
            "ai_assistant_instructions": ["Пиши шаги решения."],
            "nicknames": ["Чеча", "дед"],
            "confidence": 0.6,
        }
    )
    assert profile.nicknames == ["чеча"]


def test_stub_profile_does_not_invent_nicknames():
    """Stub обязан быть пустым: прозвища берутся только из реальных отзывов."""
    assert TeacherProfileLLM.model_validate(STUB_PROFILE).nicknames == []


def test_build_profile_returns_nicknames():
    payload = {
        "teaching_style": "практик",
        "strictness_score": 3,
        "requirements_summary": "Требует знания SQL и нормальных форм.",
        "exam_tips": "Повторить JOIN и индексы.",
        "ai_assistant_instructions": ["Пиши шаги решения.", "Указывай индексы."],
        "nicknames": ["Чеча"],
        "confidence": 0.7,
    }
    profile = build_profile(
        _FakeAI(payload),
        full_name="Чечиков А.Б.",
        department_code="304",
        academic_degree=None,
        bio=None,
        reviews=[{"raw_text": "Чеча строгий, но объясняет понятно", "rating": 4}],
    )
    assert profile is not None
    assert profile["nicknames"] == ["чеча"]
