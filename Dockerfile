# 衡策智能助理 — 生产容器
FROM python:3.12-slim

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY insurance_assistant/ ./insurance_assistant/
COPY data/ ./data/
COPY eval/ ./eval/

# Render/HF/Railway 都注入 PORT；默认 8000
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn insurance_assistant.web:app --host 0.0.0.0 --port ${PORT}"]
