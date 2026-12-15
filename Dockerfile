# RecallCraft live server (used for hosting, e.g. Render). Secrets come from the host's
# environment variables, never from this image: .env is excluded by .dockerignore.
FROM python:3.12-slim

# Font with Arabic and Latin glyphs for the PDF case report (case_export.find_arabic_font)
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.api.live_app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
