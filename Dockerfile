FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends nodejs tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY dashboard.py planning.py notion_local.py book_highlights.py intelligence.py host.py index.html select-five.js recommendations.py research_agent.py calibration.json ./
ENV PYTHONUNBUFFERED=1 CURIOSITY_DATA=/var/data/curiosity PORT=10000
EXPOSE 10000
CMD ["python", "host.py"]
