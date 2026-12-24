FROM ghcr.io/astral-sh/uv:0.13.6 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project && useradd -u 10001 -M cms && \
    mkdir -p /run/cms /media && chown cms:cms /run/cms /media
COPY cms cms
COPY migrations migrations
RUN chmod -R a+rX /app/cms /app/migrations
USER 10001:10001
EXPOSE 8000
CMD ["python","-m","uvicorn","cms.main:app","--host","0.0.0.0","--port","8000","--no-proxy-headers"]
