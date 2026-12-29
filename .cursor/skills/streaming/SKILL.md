---
name: streaming
description: >-
  ULTRA-документация Платформа эфиров MainStream (streaming.mainstreamfs.ru). Путь: /opt/streaming.
  reference.md содержит ПОЛНЫЙ исходный код всех файлов, API, модели, схемы БД.
  При ЛЮБОЙ задаче — читать reference.md ПЕРВЫМ. Не сканировать проект. Сервер: ffkm-server.
---

# Платформа эфиров MainStream — Ultra Skill

## ОБЯЗАТЕЛЬНО ПЕРВЫМ ДЕЛОМ

1. **[reference.md](reference.md)** — исчерпывающая документация (до 3.5MB):
   - Часть I: Executive Summary
   - Часть IV: Все API маршруты
   - Часть V: Все классы и модели
   - Часть VII: Схема БД
   - Часть XII: Пофайловый анализ (каждый файл)
   - **Часть XIII: ПОЛНЫЙ исходный код всех файлов**
2. **[README.md](../../README.md)** — обзор для человека
3. Сервер: `/root/.cursor/skills/ffkm-server/SKILL.md`

## Карточка

| | |
|--|--|
| Путь | `/opt/streaming` |
| URL | https://streaming.mainstreamfs.ru |
| Инструкция | Шапка «Как работать» (`/help`), текст по роли в `frontend/src/content/onboardingRoleGuides.tsx` |
| Порт | 8010 (Uvicorn) |
| БД | PostgreSQL: streaming |
| Systemd | `streaming-backend` |
| Учётки | Вход по логину или почте. Суперадмин вводит ФИО, email и роль. Письмо содержит роль и ссылку `/accept-invite`. Человек дважды задаёт пароль, сессия открывается сразу. Нужны `APP_PUBLIC_BASE_URL` и SMTP |
| Слияние со старой базой | Когда Beget отдаст дамп: восстановить его в отдельную database `streaming_legacy`, затем `python -m scripts.merge_legacy_streaming --legacy-url ...` (сначала без `--apply`). Текущие пароли и заполненные ключи эфиров сохраняются. Люди совпадают по email, турниры — по номеру Департамента, а если номера ещё нет — по названию и дате старта. Токены старой базы не переносятся |

Для токенов входа используется PyJWT. При обновлении установите зависимости backend перед перезапуском.

## Команды

```bash
systemctl restart streaming-backend
journalctl -u streaming-backend -f
```

## Навигация по reference.md

| Часть | Содержание |
|-------|------------|
| I | Резюме, статистика, архитектура |
| II | Зависимости Python/JS |
| III | Каталог всех файлов |
| IV | API маршруты (полный реестр) |
| V | Классы и модели |
| VI | Переменные окружения |
| VII | Схема БД |
| VIII–IX | Systemd, Nginx |
| X | Git |
| XI | Операции, деплой |
| XII | Пофайловый анализ |
| **XIII** | **Полный исходный код** |
| XIV | README, ТЗ, приложения |

GET /health/ready returns 503 when the database is unavailable or its Alembic revisions differ from the installed heads.

При коррекции времени клиент передаёт `broadcast_session_id`. Повтор одной отметки
использует тот же `Idempotency-Key` (UUID). Подробности в части IV reference.md.
При PATCH карточки передать `edit_version` исходного GET в поле `expected_version`.
