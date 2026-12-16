"""Build a transferable source archive from an explicit list without any working data."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import llm


FILES = """
README.md Start.cmd .gitignore requirements.txt requirements-dev.txt
app.py api.py monitor.py storage.py audit.py integrations.py
assistant_api.py assistant_engine.py assistant_prompt.py verification.py workspace_store.py
assistant.js assistant.css html_editor.js
index.html ui.css ui.js guide.css example.json
Dockerfile .dockerignore compose.yaml Caddyfile .env.example
docs/API.md docs/SERVER.md docs/STORAGE.md docs/UI.md docs/YANDEX.md docs/SEO.html
docs/ASSISTANT.md docs/WORKSPACE_STORE.md docs/VERIFICATION.md llm/ASSISTANT.md
llm/__init__.py llm/README.md llm/ROLE.md llm/EVIDENCE.md llm/STRATEGY.md llm/OUTPUT.md llm/BRIEF.md
test_app.py test_storage.py test_integrations.py test_api.py tests/browser.cjs release.py
test_assistant.py test_verification.py test_workspace_store.py
""".split()


if __name__ == "__main__":
    root = Path(__file__).parent.resolve()
    target = root / "output" / "Index-SEO.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as bundle:
        for name in FILES:
            bundle.write(root / name, "Index-SEO/" + name)
    with ZipFile(target) as bundle:
        if bundle.testzip() is not None:
            raise RuntimeError("Archive error")
    print(target.name, len(FILES), "files", target.stat().st_size, "bytes")
    primer = (root / "docs/SEO.html").read_text(encoding="utf-8")
    css = (root / "guide.css").read_text(encoding="utf-8")
    (target.parent / "SEO-start.html").write_text(
        primer.replace('<link rel="stylesheet" href="../guide.css">', f"<style>{css}</style>"),
        encoding="utf-8")
    prompts = target.parent / "YandexGPT-SEO.zip"
    combined = target.parent / "SYSTEM.md"
    combined.write_text(llm.instructions() + "\n", encoding="utf-8", newline="\n")
    with ZipFile(prompts, "w", compression=ZIP_DEFLATED) as bundle:
        for name in (*llm.SYSTEM_FILES, "README.md", "BRIEF.md", "ASSISTANT.md"):
            bundle.write(root / "llm" / name, name)
        bundle.write(combined, combined.name)
        bundle.writestr("ASSISTANT_SYSTEM.md", llm.assistant_instructions() + "\n")
    print(prompts.name, prompts.stat().st_size, "bytes")
