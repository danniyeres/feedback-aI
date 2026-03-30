FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /workspace

COPY requirements.txt /workspace/requirements.txt
RUN pip install --no-cache-dir -r /workspace/requirements.txt

COPY app /workspace/app
COPY runs /workspace/runs

EXPOSE 8000

CMD ["uvicorn", "main:app", "--app-dir", "/workspace/app", "--host", "0.0.0.0", "--port", "8000"]
