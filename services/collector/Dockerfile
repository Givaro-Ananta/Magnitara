FROM python:3.12-slim

WORKDIR /app
COPY services/collector/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY config /app/config
COPY pipeline/common /app/pipeline/common
COPY services/collector /app/services/collector

ENV PYTHONUNBUFFERED=1
EXPOSE 9101
CMD ["python3", "services/collector/collector.py"]
