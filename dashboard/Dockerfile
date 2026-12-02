FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY dashboard/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --uid 10001 --no-create-home dashboard
RUN install -d -o dashboard -g dashboard /var/lib/edge-recorder /var/lib/edge-projects
COPY dashboard ./dashboard
COPY python_app/mqtt_publisher.py ./python_app/mqtt_publisher.py

USER dashboard
CMD ["uvicorn", "dashboard.main:app", "--host", "0.0.0.0", "--port", "8000"]
