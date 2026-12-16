"""Read only the named, application-owned prompts. Project text belongs in user data."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SYSTEM_FILES = ("ROLE.md", "EVIDENCE.md", "STRATEGY.md", "OUTPUT.md")
BRIEF_LIMIT = 3000


def _read(name):
    try:
        text = (ROOT / name).read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        text = ""
    if not text:
        raise ValueError(f"Проверьте файл llm/{name}. Нужен непустой текст в UTF-8.")
    return text


def instructions():
    return "\n\n".join(_read(name) for name in SYSTEM_FILES)


def brief_template():
    return _read("BRIEF.md")


def assistant_instructions():
    return "\n\n".join(_read(name) for name in ("ASSISTANT.md", "EVIDENCE.md", "STRATEGY.md"))
