FROM python:3.12-slim

# git: checkout of question-factory. nodejs: brief.js runs question-factory's own prompt code.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# strip CR in case the file was checked out on Windows
RUN sed 's/\r$//' entrypoint.sh > /entrypoint.sh && chmod +x /entrypoint.sh

ENV MCP_HOST=0.0.0.0 \
    MCP_PORT=8420

EXPOSE 8420

ENTRYPOINT ["/entrypoint.sh"]
