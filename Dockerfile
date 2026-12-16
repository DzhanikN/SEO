FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 INDEX_MODE=server INDEX_DATA=/data INDEX_KEYS=/keys
WORKDIR /srv/index
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && groupadd --gid 10001 indexapp && useradd --uid 10001 --gid 10001 -M indexapp \
    && install -d -m 700 -o indexapp -g indexapp /data /keys
COPY app.py api.py audit.py storage.py monitor.py integrations.py index.html ui.js ui.css guide.css example.json ./
COPY assistant_api.py assistant_engine.py assistant_prompt.py verification.py workspace_store.py ./
COPY assistant.js assistant.css html_editor.js ./
COPY docs/YANDEX.md docs/SEO.html docs/ASSISTANT.md docs/VERIFICATION.md ./docs/
COPY llm/__init__.py llm/ROLE.md llm/EVIDENCE.md llm/STRATEGY.md llm/OUTPUT.md llm/BRIEF.md llm/ASSISTANT.md ./llm/
USER 10001:10001
CMD ["python","app.py","--no-browser"]
