FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml requirements.lock ./
RUN pip install -r requirements.lock
COPY cvtool ./cvtool
RUN pip install --no-deps .

RUN useradd --system --uid 10001 --no-create-home app
USER app

EXPOSE 8080
CMD ["uvicorn", "cvtool.score.app:app", "--host", "0.0.0.0", "--port", "8080", "--timeout-keep-alive", "75"]
