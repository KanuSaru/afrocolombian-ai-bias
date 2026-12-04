# Pinned environment to reproduce the analysis and run the tests without a local Python.
# Python 3.13 is the newest version the CI matrix tests (3.10, 3.12, 3.13).
FROM python:3.13-slim

# The code is read-only for the app user, so pytest can't keep its cache in /app.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTEST_ADDOPTS="-p no:cacheprovider"

WORKDIR /app

# Dependencies first, so editing the code doesn't reinstall them. requirements-dev.txt
# includes requirements.txt (anthropic) plus pytest and openpyxl.
COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

# Code, the prompt bank, the committed results and the tests. API keys are never copied:
# pass them at run time with -e.
COPY runner/ runner/
COPY generator/ generator/
COPY data/ data/
COPY results/ results/
COPY pilot/ pilot/
COPY tests/ tests/
COPY README.md LICENSE ./

# Non-root user (uid 1000, the usual first user on Linux, so a mounted runs/ stays writable).
# runs/ is the only writable folder: mount it as a volume to keep live runs.
RUN useradd --create-home --uid 1000 app \
    && mkdir runs && chown app:app runs
USER app

# Default: re-run the analysis of the committed Groq run, offline. Its output matches
# results/groq-gpt-oss-120b-2026-12-03.md.
CMD ["python", "-m", "runner.analyze", "--prompts", "data/prompts_main.csv", \
     "--responses", "results/groq-gpt-oss-120b-2026-12-03.jsonl"]
