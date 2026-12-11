# PostgreSQL с модулем логического декодирования wal2json (пакет из репозитория PGDG, уже подключённого в образе)
FROM postgres:17
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-17-wal2json && rm -rf /var/lib/apt/lists/*
