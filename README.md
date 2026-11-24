# Ravshan Link v2 — развёртывание MVP

Сервис коротких ссылок на `https://go.ravshan.tv`. Один администратор, публичные переходы, счётчики GET-запросов, редактирование и отключение ссылок. В панели есть дата создания и кнопка копирования короткого адреса. Целевой VPS: 1 vCPU, 2 ГБ ОЗУ. Python 3.10+. Адреса в SQLite шифруются AES-256-GCM, случайные ID содержат 12 hex-символов. Не заменяет существующий сайт.

## Локальный запуск

Не используй production-секреты для локальной проверки. В каталоге проекта создай окружение и установи зависимости:

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt httpx
python setup_env.py
```

В созданном `.env` временно замени `PUBLIC_ORIGIN` на `http://127.0.0.1:8765`, `LINK_DB` на `data/links.sqlite3` и `COOKIE_SECURE` на `0`. Затем загрузи переменные удобным для своей ОС способом и запусти один worker:

```bash
uvicorn app:app --host 127.0.0.1 --port 8765 --workers 1
```

Открой `http://127.0.0.1:8765/login`. Перед production-развёртыванием верни HTTPS origin, абсолютный путь БД и `COOKIE_SECURE=1`; локальный `.env` не копируй на сервер как есть.

## 1. Предварительные проверки

- Сделай резервную копию конфигурации текущего веб-сервера. Проверь `sudo ss -lntp`, `sudo nginx -T` (если Nginx есть), `free -h`, `df -h`. Убедись, что порт 8765 свободен, а 80/443 обслуживает именно тот reverse proxy, который ты собираешься настраивать.
- Создай DNS-запись A: `go` → публичный IPv4 VPS. AAAA добавляй только при рабочем IPv6. Не меняй записи корневого домена. Дождись корректного разрешения имени.
- Ниже предполагается Debian/Ubuntu с Nginx. Если основной сайт использует Caddy, Apache, Docker или иной reverse proxy, добавь отдельный виртуальный хост в существующий прокси вместо установки второго прокси на те же порты. При наличии VPN / Xray на 443 сначала проверь схему маршрутизации TLS. Не останавливай существующие службы.
- Не используй публичную форму входа до настройки HTTPS. Если Cloudflare уже используется, проверь режим TLS и реальный IP для rate limit; DNS-only проще для первоначальной настройки. Не подключай Cloudflare как обязательное условие.

## 2. Развёртывание

Скопируй распакованную папку `ravshan-link` на сервер, например в домашнюю директорию через SCP. Выполни из этой директории (предполагается чистая установка, `/opt/ravshan-link` ещё не существует; если установлен v1, остановись и спланируй отдельную миграцию):

```bash
sudo apt update
sudo apt install python3-venv certbot python3-certbot-nginx sqlite3
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin ravshanlink
sudo mkdir -p /opt/ravshan-link
sudo cp -r app.py setup_env.py requirements.txt rotate_password.py deploy /opt/ravshan-link/
cd /opt/ravshan-link
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo install -d -o ravshanlink -g ravshanlink -m 0700 data
sudo python3 setup_env.py
sudo install -m 0644 deploy/ravshan-link.service /etc/systemd/system/ravshan-link.service
sudo systemctl daemon-reload
sudo systemctl enable --now ravshan-link
curl -fsS http://127.0.0.1:8765/healthz
```

При создании `.env` введи собственные логин и длинный уникальный пароль. Пароль не хранится в открытом виде. `.env` принадлежит root и доступен systemd; не отправляй его в Git. При повторной установке не перезаписывай данные и существующий `.env`.

Если Nginx уже установлен и управляется стандартными `sites-available/sites-enabled`, добавь отдельный хост (не изменяй default или основной сайт):

```bash
sudo install -d -m 0755 /var/www/ravshan-link-acme
sudo install -m 0644 deploy/ravshan-link-bootstrap.nginx /etc/nginx/sites-available/ravshan-link
sudo ln -s /etc/nginx/sites-available/ravshan-link /etc/nginx/sites-enabled/ravshan-link
sudo nginx -t && sudo systemctl reload nginx
sudo certbot certonly --webroot -w /var/www/ravshan-link-acme -d go.ravshan.tv
# Продолжать только после успешной выдачи сертификата.
sudo install -m 0644 deploy/ravshan-link.nginx /etc/nginx/sites-available/ravshan-link
sudo nginx -t && sudo systemctl reload nginx
curl -I https://go.ravshan.tv/healthz
sudo certbot renew --dry-run
# Настрой deploy-hook для reload nginx после продления сертификата.
```

Проверь HTTP → HTTPS, отсутствие конфликтов виртуальных хостов и доступность основного сайта. Сертификат должен соответствовать поддомену. Если certbot не смог настроить HTTPS, не вводи пароль через HTTP. Backend слушает только loopback; порт 8765 не открывай в firewall.

Открой `https://go.ravshan.tv/login`, войди, создай `test` с целью `https://example.org/`, проверь `curl -i https://go.ravshan.tv/test`. Ожидается 302 и заголовок Location. В панели появится счётчик.

## 3. Проверка нагрузки

На отдельном компьютере с установленным k6 (не на самом VPS) запусти только против своего поддомена и тестовой ссылки:

```bash
k6 run -e TEST_URL=https://go.ravshan.tv/test deploy/load.js
```

Сценарий отправляет по одному запросу от 1000 виртуальных пользователей без следования редиректу. Это стартовый burst, не гарантия ровно 1000 TCP-соединений в одну микросекунду. Протестируй сначала малое число VU, затем 100/500/1000, повтори холодные TLS-соединения и длительный поток. Не нагружай сторонний сайт назначения. Параллельно наблюдай `top`, `free -h`, `sudo journalctl -u ravshan-link -f`, метрики Nginx. Сравни доступность основного сайта до/во время/после теста. Цель p95 < 500 мс, >99% успешных 302 и отсутствие OOM/перезапусков; реальный результат зависит от VPS, TLS, сети, нагрузки соседних служб. Сверь счётчик с числом фактических GET.

## 4. Обслуживание

- `sudo systemctl status ravshan-link` и `sudo journalctl -u ravshan-link -n 100` — диагностика.
- SQLite backup: `sudo sqlite3 /opt/ravshan-link/data/links.sqlite3 ".backup /root/ravshan-links-backup.sqlite3"`. Не копируй только основной файл БД во время работы в режиме WAL. Сохрани отдельно `.env` в защищённом месте, особенно LINK_ENCRYPTION_KEY: без него восстановление URL невозможно. Проверяй восстановление. При резервировании счётчиков учитывай буфер 5 секунд.
- Для смены пароля используй `sudo python3 rotate_password.py` из `/opt/ravshan-link` и затем `sudo systemctl restart ravshan-link`. Скрипт меняет хеш и секрет сессии, но сохраняет ключ шифрования. Сделай защищённую резервную копию `.env` перед сменой. Не запускай setup_env повторно с новым ключом на существующей базе.
- Для обновления кода останови сервис или используй короткое окно обслуживания, сохрани БД и `.env`, проверь новый код и запусти снова. Не запускай больше одного worker без пересмотра кеша и счётчиков.

## 5. Ограничения MVP

Нет уникальных посетителей, географии, разбивки по дням, QR или удаления ссылок; отключение сохраняет имя и историю. GET-счётчик включает ботов, превью, повторные переходы. HEAD не считается. При аварийном завершении возможна потеря статистики из RAM (обычно последние 5 секунд, при сбоях БД дольше); сами сохранённые ссылки остаются в SQLite. Сессия подписана, не зашифрована, срок cookie 12 часов; выход очищает браузерную cookie, украденная копия может оставаться действительной до истечения срока, а смена секрета отзывает все сессии. Защита входа на Nginx ограничивает запросы с IP; это не полноценная защита от распределённых атак. Локальный тест не подтверждает скорость на реальном VPS. Для строгого учёта и гарантированной доставки событий потребуется другая схема. Не публикуй непроверенные ссылки; ограничение создания администратором снижает риск злоупотреблений.

## 6. Локальные тесты

В чистой виртуальной среде: `pip install -r requirements.txt httpx`, затем `python -m unittest -v test_app`. Тест использует временную БД и отдельный тестовый пароль; проверяет авторизацию, CSRF, отклонение javascript URL, 1000 GET с 16 потоками, случайный идентификатор, зашифрованную запись, HEAD, смену цели, отключение и сохранение счётчиков после перезапуска. Не запускай тест в процессе production-сервиса.

## 7. Как создать ссылку

Открой `/admin`, вставь разрешённый для распространения URL, оставь имя пустым для генерации случайного ID, нажми «Создать». Например, для `https://live.vkvideo.ru/ravshanfc` результат может выглядеть как `https://go.ravshan.tv/7c21e8b4a9d0` (пример, не работающий адрес). Любой посетитель увидит конечный URL в Location; шифрование базы не препятствует жалобам и не скрывает назначение.
