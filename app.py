import asyncio
import base64
import hashlib
import hmac
import html
import os
import re
import secrets
import sqlite3
from collections import Counter
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse
from starlette.middleware.sessions import SessionMiddleware

DB = Path(os.environ.get('LINK_DB', 'data/links.sqlite3'))
ORIGIN = os.environ.get('PUBLIC_ORIGIN', 'https://go.ravshan.tv').rstrip('/')
USER = os.environ['ADMIN_USER']
PASSWORD_HASH = os.environ['ADMIN_PASSWORD_HASH']
SECRET = os.environ['SESSION_SECRET']
KEY = bytes.fromhex(os.environ['LINK_ENCRYPTION_KEY'])
if len(KEY) != 32:
    raise RuntimeError('LINK_ENCRYPTION_KEY must be 32 bytes in hex')
CIPHER = AESGCM(KEY)
if len(SECRET) < 32:
    raise RuntimeError('SESSION_SECRET must contain at least 32 characters')
COOKIE_SECURE = os.environ.get('COOKIE_SECURE', '1') == '1'
RESERVED = {'admin', 'login', 'logout', 'healthz', 'favicon.ico', 'robots.txt', 'docs', 'redoc', 'openapi.json'}
SLUG = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}\Z')
links = {}
pending = Counter()
lock = asyncio.Lock()


@contextmanager
def connection():
    con = sqlite3.connect(DB, timeout=3)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def encrypt_target(slug, target):
    nonce = secrets.token_bytes(12)
    data = CIPHER.encrypt(nonce, target.encode('utf-8'), slug.encode('ascii'))
    return 'v1:' + base64.urlsafe_b64encode(nonce + data).decode('ascii')


def decrypt_target(slug, encrypted):
    if not encrypted.startswith('v1:'):
        raise RuntimeError('Unsupported or plaintext database; use a fresh database or migrate offline')
    blob = base64.urlsafe_b64decode(encrypted[3:])
    return CIPHER.decrypt(blob[:12], blob[12:], slug.encode('ascii')).decode('utf-8')


def init_db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with connection() as con:
        con.execute('PRAGMA journal_mode=WAL')
        con.execute('''CREATE TABLE IF NOT EXISTS links (
            slug TEXT PRIMARY KEY, target TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
            clicks INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)''')
        return {r['slug']: (decrypt_target(r['slug'], r['target']), bool(r['active'])) for r in con.execute('SELECT * FROM links')}


def save_counts(batch):
    with connection() as con:
        con.executemany('UPDATE links SET clicks=clicks+? WHERE slug=?', [(n,s) for s,n in batch.items()])


async def flush():
    async with lock:
        if not pending:
            return
        batch = pending.copy()
        pending.clear()
        try:
            await asyncio.to_thread(save_counts, batch)
        except Exception:
            pending.update(batch)
            raise


async def flush_loop(stop):
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except asyncio.TimeoutError:
            pass
        try:
            await flush()
        except Exception:
            import logging
            logging.exception('Could not persist click counters; will retry')


@asynccontextmanager
async def lifespan(app):
    links.clear()
    pending.clear()
    links.update(await asyncio.to_thread(init_db))
    stop = asyncio.Event()
    task = asyncio.create_task(flush_loop(stop))
    yield
    stop.set()
    await task
    await flush()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET, session_cookie='ravshan_admin', max_age=43200, same_site='strict', https_only=COOKIE_SECURE)


def esc(s):
    return html.escape(str(s), quote=True)


def csrf(request):
    if 'csrf' not in request.session:
        request.session['csrf'] = secrets.token_urlsafe(32)
    return request.session['csrf']


def csrf_ok(request, token):
    saved = request.session.get('csrf', '')
    return bool(saved and token and hmac.compare_digest(saved.encode(), token.encode()))


def logged_in(request):
    return request.session.get('user') == USER


def verify_password(password):
    try:
        salt, digest = PASSWORD_HASH.split('$', 1)
        actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600_000)
        return hmac.compare_digest(actual, bytes.fromhex(digest))
    except (ValueError, TypeError):
        return False


def valid_target(value):
    if not value or len(value) > 4096 or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or '\\' in value:
        return False
    try:
        p = urlsplit(value)
        return p.scheme in ('http','https') and bool(p.hostname) and not p.username and not p.password and p.hostname.lower().rstrip('.') != urlsplit(ORIGIN).hostname.lower().rstrip('.') and (p.port is None or 1 <= p.port <= 65535)
    except ValueError:
        return False


CSS = '''*{box-sizing:border-box}body{margin:0;background:#0b0d12;color:#f5f7fb;font:15px/1.5 system-ui,sans-serif}body:before{content:"";position:fixed;inset:0;z-index:-1;background:radial-gradient(circle at 15% 0,#29331d 0,transparent 34%),radial-gradient(circle at 100% 10%,#17233c 0,transparent 30%)}main{max-width:1040px;margin:38px auto;padding:20px}h1{font-size:clamp(26px,5vw,38px);letter-spacing:-.04em;margin:0}h2{font-size:20px;margin:0 0 16px}.brand{display:flex;align-items:center;gap:12px}.mark{display:grid;place-items:center;width:40px;height:40px;border-radius:12px;background:#d4fc63;color:#10140a;font-weight:900}.muted{color:#9ca3b3}.eyebrow{color:#d4fc63;font-size:12px;font-weight:800;letter-spacing:.14em;text-transform:uppercase}.panel{background:rgba(24,27,36,.88);border:1px solid #303441;border-radius:18px;padding:22px;margin:18px 0;box-shadow:0 18px 50px #0004}input,button{font:inherit;border-radius:10px;padding:11px 13px;border:1px solid #44495a}input{background:#0f1219;color:#fff;min-width:0;width:100%}input:focus{outline:2px solid #d4fc63;outline-offset:1px}button{background:#d4fc63;color:#171b0c;font-weight:750;cursor:pointer}button:hover{filter:brightness(1.06)}button.secondary{background:#292d39;color:white}.top{display:flex;justify-content:space-between;align-items:center;gap:18px}.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.row input{flex:1;min-width:210px}.error{color:#ffabab}.stat{font-size:36px;font-weight:800;letter-spacing:-.04em}.link{color:#d4fc63;overflow-wrap:anywhere;font-weight:700}.login{max-width:430px;margin-top:12vh}.item{border-top:1px solid #353947;padding:18px 0}.item:first-of-type{border-top:0;padding-top:0}.item:last-child{padding-bottom:0}.item-head{justify-content:space-between;margin-bottom:9px}.meta{font-size:13px}.copy-note{min-width:76px}@media(max-width:620px){main{margin:18px auto;padding:14px}.panel{padding:17px}.top{align-items:flex-start}.item-head{align-items:flex-start}.item-head .secondary{width:100%}.row input,.row button{width:100%}}'''

SCRIPT = '''document.addEventListener('click',async e=>{const b=e.target.closest('[data-copy]');if(!b)return;const old=b.textContent;try{await navigator.clipboard.writeText(b.dataset.copy);b.textContent='Скопировано'}catch(_){b.textContent='Не удалось'}setTimeout(()=>b.textContent=old,1600)})'''


def page(title, body, status=200, login=False):
    nonce = secrets.token_urlsafe(18)
    headers = {'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(), microphone=(), geolocation=()','Content-Security-Policy':f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}
    return HTMLResponse(f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="dark"><title>{esc(title)}</title><style>{CSS}</style></head><body><main class="{"login" if login else ""}">{body}</main><script nonce="{nonce}">{SCRIPT}</script></body></html>', status_code=status, headers=headers)


def hidden(request):
    return f'<input type="hidden" name="token" value="{esc(csrf(request))}">'


def go(path):
    return RedirectResponse(path, status_code=303, headers={'Cache-Control':'no-store'})


@app.get('/')
async def home():
    return go('/admin')


@app.get('/healthz')
async def health():
    return PlainTextResponse('ok', headers={'Cache-Control':'no-store'})


def login_page(request, error=False):
    return page('Ravshan Link — вход', f'<div class="brand"><span class="mark">R</span><div><div class="eyebrow">Private tools</div><h1>Ravshan Link</h1></div></div><div class="panel"><h2>Вход в панель</h2>{"<p class=error>Неверный логин или пароль</p>" if error else ""}<form method="post" action="/login">{hidden(request)}<label>Логин<input name="username" autocomplete="username" required maxlength="128"></label><label>Пароль<input name="password" type="password" autocomplete="current-password" required maxlength="256"></label><button>Войти</button></form></div>', 401 if error else 200, login=True)


@app.get('/login')
async def login_get(request: Request):
    return go('/admin') if logged_in(request) else login_page(request)


@app.post('/login')
async def login_post(request: Request, username: str = Form(...), password: str = Form(...), token: str = Form(...)):
    if not csrf_ok(request, token):
        return PlainTextResponse('Invalid CSRF token', 403)
    if len(username) > 128 or len(password) > 256:
        return login_page(request, True)
    valid = await asyncio.to_thread(verify_password, password)
    if not (hmac.compare_digest(username.encode(), USER.encode()) and valid):
        return login_page(request, True)
    request.session.clear()
    request.session['user'] = USER
    csrf(request)
    return go('/admin')


@app.post('/logout')
async def logout(request: Request, token: str = Form(...)):
    if not csrf_ok(request, token):
        return PlainTextResponse('Invalid CSRF token', 403)
    request.session.clear()
    return go('/login')


def db_rows():
    with connection() as con:
        return list(con.execute('SELECT * FROM links ORDER BY created_at DESC'))


@app.get('/admin')
async def admin(request: Request):
    if not logged_in(request):
        return go('/login')
    async with lock:
        rows = await asyncio.to_thread(db_rows)
        counts = {r['slug']: r['clicks'] + pending.get(r['slug'], 0) for r in rows}
    h = hidden(request)
    items = []
    for r in rows:
        s = esc(r['slug']); target = esc(links[r['slug']][0]); short = esc(f'{ORIGIN}/{r["slug"]}')
        created = esc(r['created_at'][:10])
        items.append(f'<div class="item"><div class="row item-head"><div><a class="link" href="{short}" target="_blank" rel="noopener noreferrer">{short}</a><div class="muted meta">{counts[r["slug"]]} переходов · {"активна" if r["active"] else "выключена"} · создана {created}</div></div><button type="button" class="secondary copy-note" data-copy="{short}">Копировать</button></div><form class="row" method="post" action="/admin/update">{h}<input type="hidden" name="slug" value="{s}"><input name="target" value="{target}" type="url" required maxlength="4096" aria-label="Конечный URL"><button class="secondary" name="action" value="save">Сохранить</button><button class="secondary" name="action" value="toggle">{"Выключить" if r["active"] else "Включить"}</button></form></div>')
    error = request.query_params.get('error','')
    error_html = f'<p class="error">{esc(error[:200])}</p>' if error else ''
    return page('Ravshan Link — управление', f'<div class="top"><div class="brand"><span class="mark">R</span><div><div class="eyebrow">Short links</div><h1>Ravshan Link</h1></div></div><form method="post" action="/logout">{h}<button class="secondary">Выйти</button></form></div><div class="panel"><div class="muted">Всего переходов (GET, включая ботов)</div><div class="stat">{sum(counts.values())}</div><div class="muted">Ссылок: {len(rows)}</div></div><div class="panel"><h2>Создать ссылку</h2>{error_html}<form method="post" action="/admin/create">{h}<label>Конечный URL<input type="url" name="target" placeholder="https://example.com/…" required maxlength="4096"></label><label>Короткое имя (необязательно)<input name="slug" placeholder="Пусто — случайный ID" maxlength="64" pattern="[a-z0-9][a-z0-9_-]*"></label><button>Создать</button></form></div><div class="panel"><h2>Ссылки</h2>{"".join(items) or "<p class=muted>Пока нет ссылок.</p>"}</div>')


def error_go(msg):
    from urllib.parse import urlencode
    return go('/admin?' + urlencode({'error':msg}))


def insert_link(slug, target):
    with connection() as con:
        con.execute('INSERT INTO links(slug,target,created_at) VALUES(?,?,?)', (slug,encrypt_target(slug, target),datetime.now(timezone.utc).isoformat()))


@app.post('/admin/create')
async def create(request: Request, token: str = Form(...), target: str = Form(...), slug: str = Form('')):
    if not logged_in(request):
        return go('/login')
    if not csrf_ok(request, token):
        return PlainTextResponse('Invalid CSRF token', 403)
    target = target.strip(); slug = slug.strip()
    if not valid_target(target):
        return error_go('Некорректный URL. Укажи внешний http:// или https:// адрес.')
    async with lock:
        if not slug:
            slug = secrets.token_hex(6)
            while slug in links:
                slug = secrets.token_hex(6)
        if not SLUG.fullmatch(slug) or slug in RESERVED or slug in links:
            return error_go('Имя занято или недопустимо.')
        await asyncio.to_thread(insert_link, slug, target)
        links[slug] = (target, True)
    return go('/admin')


def update_link(slug, target, active):
    with connection() as con:
        con.execute('UPDATE links SET target=?, active=? WHERE slug=?', (encrypt_target(slug, target),int(active),slug))


@app.post('/admin/update')
async def update(request: Request, token: str = Form(...), slug: str = Form(...), target: str = Form(...), action: str = Form(...)):
    if not logged_in(request):
        return go('/login')
    if not csrf_ok(request, token):
        return PlainTextResponse('Invalid CSRF token', 403)
    async with lock:
        if slug not in links:
            return error_go('Ссылка не найдена.')
        old_target, active = links[slug]
        if action == 'toggle':
            target, active = old_target, not active
        elif action == 'save' and valid_target(target.strip()):
            target = target.strip()
        else:
            return error_go('Некорректное действие или URL.')
        await asyncio.to_thread(update_link, slug, target, active)
        links[slug] = (target, active)
    return go('/admin')


@app.api_route('/{slug}', methods=['GET','HEAD'])
async def redirect(slug: str, request: Request):
    item = links.get(slug)
    if not item or not item[1]:
        return PlainTextResponse('Link not found', 404, headers={'Cache-Control':'no-store'})
    if request.method == 'GET':
        pending[slug] += 1
    return RedirectResponse(item[0], status_code=302, headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
