FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    TZ=America/New_York \
    TRADING_MODE=paper

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY config ./config

RUN useradd --create-home agent && mkdir -p /app/data && chown agent /app/data
USER agent

CMD ["python", "-m", "signal_agent", "run"]
