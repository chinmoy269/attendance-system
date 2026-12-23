FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m attendance
COPY college college
COPY config config
COPY manage.py .
RUN mkdir -p /app/staticfiles /app/backups && chown attendance /app/staticfiles /app/backups
USER attendance
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DJANGO_DEBUG=0
CMD ["waitress-serve","--listen=0.0.0.0:8000","--threads=8","--trusted-proxy=*","--trusted-proxy-headers=x-forwarded-for x-forwarded-proto","config.wsgi:application"]
