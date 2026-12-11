# Один образ для всех Python-сервисов: загрузчик, ЛР № 1–4, API Gateway (отличаются командой запуска)
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Самоподписанный TLS-сертификат для HTTPS шлюза — выпускается один раз при сборке образа
RUN openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=localhost" -keyout key.pem -out cert.pem
COPY . .
