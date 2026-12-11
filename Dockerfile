FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot ./bot

# Render injects PORT. When it is set, `python -m bot` binds 0.0.0.0:$PORT
# for GET/HEAD / and /health before Telegram polling starts.
CMD ["python", "-u", "-m", "bot"]
