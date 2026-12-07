FROM python:3.12-slim

WORKDIR /app

ARG VERSION=0.1.95
RUN echo "$VERSION" > /app/VERSION

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code & migrations
COPY alembic.ini .
COPY ./alembic ./alembic
COPY ./app ./app

# Create data directory for SQLite
RUN mkdir -p /data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
