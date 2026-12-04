# Central Alerting — единый локальный проект

Версия 1.0.0-lab: интегрированный кандидат для тестов, не сертифицирован для production. Отдельный Mattermost не разворачивается. Перед запуском остановить **только старый central-alerting-starter**, не Mattermost. Использовать тестовый канал. Не копировать рабочие токены в архив или чат.

## MacBook

1. Распаковать архив в отдельную папку рядом со старым проектом.
2. В старой папке `central-alerting-starter`: `docker compose stop`.
3. В новой папке: `cp .env.example .env; chmod 600 .env`.
4. `openssl rand -hex 24` — два разных значения для POSTGRES_PASSWORD и CALLBACK_SECRET. В `.env` также указать новый действительный MM_TOKEN. MM_CHANNEL_ID по умолчанию — прежний лабораторный канал. Если старый токен когда-либо раскрывался, отозвать его.
5. `docker compose up -d --build`.
6. `docker compose ps; curl http://localhost:8000/health`.
7. `docker compose logs -f app`. Отчёт отправляется автоматически; в тестовом режиме каждые 60 секунд, случайные события каждые 15 секунд. Чтобы спокойно проверить кнопки, установить AUTO_REPORT=false и пересоздать app; затем `docker compose exec app python -m app.mattermost`. Не запускать ручную публикацию одновременно с автоматической.
8. Mattermost должен разрешать callback на host.docker.internal (узкое исключение, уже использовалось в лаборатории).

## Проверки

- Severity, First/Previous/Next/Last и 5/10/20 на странице, Sources, Tools, Collapse.
- Mute… у конкретного некритического алерта, выбрать срок и причину из предложенных, Confirm; Tools → Mute rules → Unmute. Правила действуют по source+trigger ID, даже для новых событий. High/Disaster остаются видимыми. Для теста пустой ENGINEER_IDS разрешает мутации участникам канала; для реального режима требуется allowlist. Интерфейс общий для всех участников.
- `docker compose exec app python -m app.simulate high` (также disaster, warning, recovery). Отправка на следующем цикле опроса. Recovery выбирает случайную активную проблему. Базовые проблемы при первом запуске не рассылаются как новые.
- Проверить после `docker compose restart app` сохранение правил и очереди.
- Проверить Top Noise, History и Service Health. Возможный flapping — эвристика, не авто-мут. History/Search ограничены последними 200 строками. Нет передачи смены.
- Slash command опционально: создать `/monitor` в Mattermost Integrations → Slash Commands, POST URL `http://host.docker.internal:8000/command`, токен команды в SLASH_TOKEN, пересоздать app. Команды help, status, sources, muted, noise, history, search HOST, report. Ответы персональные. Без регистрации команда не работает.

## Настоящий Zabbix: только после согласованного пилота

Новая отдельная база для production (не смешивать mock и реальные события). MOCK_MODE=false, POLL_INTERVAL=30, REPORT_INTERVAL=3600; MM_URL, MM_CHANNEL_ID, CALLBACK_PUBLIC_URL — реальные внутренние адреса; CALLBACK_BIND_IP — согласованный адрес интерфейса; ENGINEER_IDS — реальные ID уполномоченных инженеров через запятую. Указать реальный сертификат CA в контейнере при необходимости (TLS не отключать). Пример одной строки в .env:

```
ZABBIX_SOURCES='[{"name":"z01","url":"https://z01.example.local/api_jsonrpc.php","token_env":"Z01_TOKEN","auth_mode":"bearer"}]'
Z01_TOKEN=...
```

Для версий с токеном в JSON-RPC body указать `auth_mode":"body"`. Версии и конкретные методы нужно подтвердить на каждом источнике. Не требуется право записи в Zabbix. Источники опрашиваются последовательно. Нельзя считать отсутствие события восстановлением; если недоступно API, последние данные сохраняются. Пилот: один источник, сравнение с исходным Zabbix, штатные уведомления не отключать; согласовать маршрут для существующего reboot канала (автоматическое исключение ICMP/reboot здесь не реализовано, возможны дубли). Не использовать рабочие данные в mock.

## Offline AMD64 (на Mac с интернетом)

```
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --load -t central-alerting:1.0.0-lab .
docker pull --platform linux/amd64 postgres:14-alpine
mkdir -p offline
docker save -o offline/images.tar central-alerting:1.0.0-lab postgres:14-alpine
shasum -a 256 offline/images.tar > offline/SHA256SUMS
```

Переносить только разрешённым способом, без лабораторного .env. На CentOS 7 проверить `docker info` (Docker Root Dir), `df -h /data`, ядро, SELinux, архитектуру и совместимость образов. Не менять Docker существующих сервисов. Использовать отдельный каталог `/data/central-alerting`, `.env` с production настройками. Для данных PostgreSQL заменить в compose `pgdata:/var/lib/postgresql/data` на `./postgres-data:/var/lib/postgresql/data:Z` после проверки разрешений. Docker-образы всё равно хранятся в Docker Root Dir. 

```
sha256sum -c offline/SHA256SUMS
docker load -i offline/images.tar
docker image inspect central-alerting:1.0.0-lab postgres:14-alpine --format '{{.Architecture}}'
docker-compose up -d --no-build
docker-compose ps
```

Compose 2.4 сохранён для старого V1. Не отключать seccomp или SELinux ради совместимости. Образы не включены в ZIP: их нужно собрать и экспортировать на Mac. Проверить запуск в аналогичной CentOS 7 VM; устаревшие Docker и ОС — риск. Проверить зависимости на уязвимости перед production.

## Хранение и ограничения

История закрытых событий и аудит очищаются после 7 дней, действующие правила и активные проблемы остаются; неотправленные уведомления также сохраняются. Очередь хранит связь с активными событиями. PostgreSQL autovacuum повторно использует место, но файл не обязан уменьшаться. Docker logs ограничены 30 МБ на сервис. Для проверки объёма: `docker compose exec db psql -U alerting -d central_alerting -c "SELECT pg_size_pretty(pg_database_size(current_database()));"`.

Не считать готовым для production без тестов. В частности: подпись контекста и проверка членства не доказывают личность отправителя HTTP-запроса; необходимы доверенный сетевой ingress, TLS и проверка/ограничение источника callback. Предустановленные причины вместо произвольного диалога. Очередь с повтором, но не exactly-once (сбой после POST может дать дубль). При неудачном удалении отчёта может остаться старый пост. Нет автоматического дискового алерта, независимой проверки зависания scheduler, полного аудита истечения правил, сложной корреляции, прямых ссылок на Zabbix, локального acknowledge/assign/comments, смены severity, полноценного восстановления больших пропусков истории, фиксации снимка отчёта или проверки реальных версий Zabbix. История/статистика в отчёте скользящая; все активные алерты остаются доступны. Подтвердить эти особенности на пилоте. Не запускать несколько экземпляров app. Для отката остановить новый проект и запустить старый, не удаляя volumes. Не использовать `down -v` без намерения удалить данные.
