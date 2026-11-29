FROM python:3.12-slim
WORKDIR /app
COPY server/requirements.txt server/requirements.lock ./server/
RUN pip install --no-cache-dir -r server/requirements.txt langgraph langgraph-checkpoint-sqlite
COPY . .
EXPOSE 8000
CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
