# Лабораторна 2 — керування секретами та автентифікація

Стенд: Docker 29.8 (Docker Desktop, Windows 11), Compose v2, Python 3.14 у контейнерах.
Усі виводи нижче — реальні (26.11.2026). Автоматизований прогін: `bash scripts/acceptance.sh`.

## 1. Що зроблено

| Вимога | Реалізація |
|---|---|
| R1.1–R1.4 | `secrets/db_password` (24 байти base64), `secrets/jwt_secret_key` (48 байт); top-level `secrets:` у `docker-compose.yaml`; `db_password` → postgres, orders-api; `jwt_secret_key` → orders-api |
| R1.2 | `secrets/*` у `.gitignore`, у git лише `*.example` та `secrets/README.md` (інструкція) ; `secrets/` також у `.dockerignore` |
| R1.5 | `POSTGRES_PASSWORD_FILE=/run/secrets/db_password`; `POSTGRES_PASSWORD` прибрано з compose і `.env` |
| R1.6 | `app/config.py::read_secret()` читає `/run/secrets/<name>` і робить `.strip()`; DSN будується через `sqlalchemy.URL.create` (`app/database.py`) |
| R1.7 | `.env`/`.env.example` містять тільки несекретну конфігурацію |
| R1.10–R1.12 | у `forecast-api` немає `ports`, `FORECAST_PORT` прибрано; доступ лише через `http://forecast-api:8001` у мережі Compose |
| R2.1 | таблиця `users` (`models.User`): id, username (VARCHAR 64, unique, index), hashed_password, is_active (default true), created_at (timestamptz, now()) |
| R2.2 | `UserCreate` (вхід, `extra="forbid"`), `UserOut` (вихід, без `hashed_password`), `Token` |
| R2.3 | Argon2id через `pwdlib`; пароль 8–72 байти (валідатор рахує байти UTF-8) |
| R2.4 | `POST /auth/register` (201/409/422), `POST /auth/login` (form, 200/401/422), `GET /auth/me` |
| R2.5 | JWT HS256, claims `sub`, `iat`, `exp = iat + ACCESS_TOKEN_EXPIRE_MINUTES`; `jwt.decode(..., algorithms=["HS256"], options={"require": [...]})` |
| R2.6–R2.7 | залежність `get_current_user` на всіх `/orders*`; помилка → 401 + `WWW-Authenticate: Bearer`; `/health` публічний |
| R2.8 | `OAuth2PasswordBearer(tokenUrl="/auth/login")` — кнопка **Authorize** у `/docs` працює |
| R3.1 | ключ підпису читається тільки з `/run/secrets/jwt_secret_key`, без дефолтів; немає файлу → `RuntimeError` під час старту |

## 2. Результати тестів T1–T12

| ID | Дія | Результат | Статус |
|---|---|---|---|
| T1 | `docker compose config` | у секції `secrets` лише шляхи до файлів; значення пароля в виводі — 0 входжень; `forecast-api.ports = None` | ✅ |
| T2 | `docker compose exec orders-api env` | лише `POSTGRES_USER/DB/HOST`, `FORECAST_*`, `ACCESS_TOKEN_EXPIRE_MINUTES`; збігів зі значеннями секретів — 0; файли в `/run/secrets/` | ✅ |
| T3 | видалити `secrets/db_password`, `docker compose up` | orders-api не стартує: `RuntimeError: Secret 'db_password' is not mounted ... refusing to start` (деталі — експеримент 2) | ✅ (див. примітку) |
| T4 | `curl localhost:8001/health` з хоста | `exit=7` (connection refused) | ✅ |
| T5 | `POST /auth/register` | 201 `{"id":1,"username":"user27430","is_active":true,...}`; повтор → 409; короткий пароль → 422; поле `is_active` → 422 | ✅ |
| T6 | `POST /auth/login` | валідні → 200 + токен; невірний пароль → 401 і невідомий користувач → 401 з **однаковим** `{"detail":"Incorrect username or password"}` | ✅ |
| T7 | `GET /orders` без токена | `401 Unauthorized`, `www-authenticate: Bearer` | ✅ |
| T8 | `POST /orders` з токеном | 201, `predicted_price: 226443.25` | ✅ |
| T9 | `PATCH /orders/1` `{"gr_liv_area":2500,"overall_qual":9}` | 200, `predicted_price: 304895.89` (прогноз перераховано) | ✅ |
| T10 | `DELETE /orders/1` | 204, наступний `GET` → 404 | ✅ |
| T11 | ротація `jwt_secret_key` + restart | старий токен → 401, новий токен → 200 | ✅ |
| T12 | `stop forecast-api`, `POST /orders` | 201, `predicted_price: null` (12.99 s — 3 спроби tenacity) | ✅ |

Додатково: змінений підпис токена → 401; токен з `{"alg":"none"}` → 401; `GET /health` анонімно → 200.

Payload виданого токена (декодований Base64URL):
```json
{"sub":"user27430","iat":1795702661,"exp":1795704461}
```
`exp - iat = 1800 s = 30 хв` (ACCESS_TOKEN_EXPIRE_MINUTES).

## 3. Експерименти

### Експеримент 1 (R3.2): ротація ключа підпису
```text
$ TOKEN=$(curl -s -X POST localhost:8000/auth/login -d "username=user27430&password=S3cret-pass" | jq -r .access_token)
$ curl -s -o /dev/null -w '%{http_code}' localhost:8000/auth/me -H "Authorization: Bearer $TOKEN"
200
$ openssl rand -base64 48 | tr -d '\r\n' > secrets/jwt_secret_key     # запис "на місці", той самий inode
$ docker compose restart orders-api
$ curl ... /auth/me -H "Authorization: Bearer $TOKEN"                 # старий токен
401
$ # новий логін -> новий токен
$ curl ... /auth/me -H "Authorization: Bearer $NEW"
200
```
**Висновок:** після заміни ключа всі раніше видані токени стають недійсними — підпис HMAC-SHA256
більше не збігається. Файл переписується через `>` (той самий inode); якби редактор замінив файл
атомарно (новий inode), bind-mount у контейнері продовжував би показувати старий вміст до
`docker compose up -d --force-recreate`.

### Експеримент 2 (R3.3): відсутній секрет
```text
$ mv secrets/db_password ../dbp.bak
$ docker compose up -d
 Container lab2-postgres-1 Healthy
 Container lab2-orders-api-1 Started
$ ls -la secrets | grep db_password
drwxr-xr-x ... db_password            <- Docker Desktop створив ПОРОЖНІЙ КАТАЛОГ
$ docker compose ps -a
orders-api Up Less than a second       <- цикл перезапусків (restart: unless-stopped)
$ docker compose logs orders-api
RuntimeError: Secret 'db_password' is not mounted at /run/secrets/db_password - refusing to start.
```
Окремий запуск без `jwt_secret_key` дає аналогічне `RuntimeError: Secret 'jwt_secret_key' ...`.

**Примітка (важливе спостереження).** На Docker Desktop for Windows Compose не зупинився сам, а
як і для звичайного bind-mount, створив на місці відсутнього файла порожній каталог. Тому
fail-fast забезпечує сам застосунок: `read_secret()` не може прочитати файл → `RuntimeError`
під час імпорту → процес завершується, сервіс ніколи не обслуговує запити. PostgreSQL при цьому
стартував, бо том уже ініціалізовано і пароль із файлу не читається (див. експеримент 3); на
свіжому томі entrypoint postgres також упав би на читанні каталогу. Після експерименту каталог
треба видалити: `rmdir secrets/db_password`.

**Порівняння з `.env`.** Якби пароль передавався як `POSTGRES_PASSWORD=${POSTGRES_PASSWORD}`, а
змінна була відсутня, Compose лише вивів би попередження `variable is not set. Defaulting to a
blank string` і підставив **порожній рядок**: застосунок стартував би й падав лише при першому
підключенні до БД (або, гірше, postgres на свіжому томі відмовився б ініціалізуватися з
неочевидною помилкою). Тобто з `.env` помилка проявляється пізно і неявно, а з файлом-секретом
і перевіркою на старті — одразу і з явним повідомленням.

### Експеримент 3 (R3.4): ротація пароля БД
```text
health before: {"status":"ok"}
$ openssl rand -base64 24 | tr -d "\r\n" > secrets/db_password ; docker compose restart postgres orders-api
health after: [000]
orders-api | psycopg.OperationalError: ... FATAL:  password authentication failed for user "orders"
$ psql -h postgres -U orders  (з НОВИМ паролем із файлу)
psql: error: ... FATAL:  password authentication failed for user "orders"
--- (b) безпечна ротація без втрати даних: спочатку ALTER ROLE, потім файл
$ docker compose exec postgres psql -U orders -d orders -c "ALTER ROLE orders WITH PASSWORD '<new>';"
ALTER ROLE
$ printf '%s' "<new>" > secrets/db_password ; docker compose restart orders-api
health after ALTER ROLE + new file: {"status":"ok"}[200]
users preserved: 1
--- (a) dev: docker compose down -v && docker compose up -d
health after down -v/up: {"status":"ok"}[200]
users after re-init: 0                 <- дані втрачено
```
**Висновок:** `POSTGRES_PASSWORD_FILE` читається entrypoint-скриптом лише при **першій
ініціалізації** тому `pgdata` (коли каталог даних порожній і виконується `initdb`). Далі пароль
зберігається всередині БД (`pg_authid`), і зміна файла його не змінює — сервер просто відхиляє
новий пароль.

Безпечна процедура:
- **(a) dev-середовище** (дані не цінні): змінити файл → `docker compose down -v` → `docker compose up -d`.
  Том створюється заново з новим паролем; усі дані втрачаються.
- **(b) production без втрати даних:** 1) згенерувати новий пароль; 2) застосувати його в БД:
  `ALTER ROLE orders WITH PASSWORD '...'` (через локальний сокет, де діє `trust`, або старим паролем);
  3) записати новий пароль у файл секрету (на місці); 4) перезапустити клієнтів (`orders-api`);
  5) перевірити `/health` і запити. Для нульового простою використовують двох користувачів БД
  (blue/green-облікові записи) або vault із динамічними обліковими даними.

Додаткове спостереження: `openssl` у Git Bash на Windows завершує вивід `\r\n`. Якщо прибрати лише
`\n`, у файлі лишається `\r`: entrypoint postgres записує його в пароль, а застосунок робить
`.strip()` → паролі не збігаються. Тому в інструкції використано `tr -d '\r\n'`.

### Експеримент 4 (R3.5): функціональна регресія
```text
$ docker compose stop forecast-api
$ curl -X POST localhost:8000/orders -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{...}'
{"id":2,...,"predicted_price":null,...} [201 12.994167s]
```
Graceful degradation з лаби 1 збережено: замовлення створюється, ціна `null`.

## 4. Відповіді на контрольні запитання

**1. Канали розкриття секрету зі змінної оточення.** `docker inspect <container>` (`.Config.Env`);
`docker compose config` (підставлені значення); `/proc/<pid>/environ` і `ps e` всередині контейнера
та на хості; історія shell (`-e PASSWORD=...`); логи CI/CD; шари образу (`ENV`/`ARG` у Dockerfile,
`docker history`); дампи помилок/трейсбеки фреймворків, що логують оточення; успадкування всіма
дочірніми процесами.

**2. Класифікація.**
| Значення | Тип | Чому |
|---|---|---|
| `MODEL_VERSION` | конфігурація | публічна метаінформація, повертається навіть у `/health` |
| `FORECAST_TIMEOUT` | конфігурація | параметр поведінки, розкриття нічого не дає атакувальнику |
| `POSTGRES_USER` | конфігурація | ідентифікатор, а не автентифікатор; без пароля марний (хоча його краще не афішувати) |
| `db_password` | **секрет** | дає доступ до всіх даних БД |
| `jwt_secret_key` | **секрет** | дозволяє підробити токен будь-якого користувача |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | конфігурація | політика безпеки, але не таємниця |

**3. Compose secrets vs Docker secrets у Swarm.** Compose (без Swarm): секрет — звичайний файл
хоста, змонтований bind-mount'ом у `/run/secrets/<name>` (read-only); не шифрується, не
розподіляється між вузлами, ротація — переписати файл і перезапустити/перестворити контейнер.
Swarm: секрет зберігається зашифрованим у Raft-лозі менеджерів, передається лише на ті вузли, де
працюють сервіси з доступом, по mTLS, монтується в tmpfs (не на диск), має версії і ротацію через
`docker service update --secret-rm/--secret-add`. Compose secrets — гігієна конфігурації, а не сховище секретів.

**4. Чому зміна `db_password` не змінює пароль PostgreSQL.** Див. експеримент 3: entrypoint читає
`POSTGRES_PASSWORD_FILE` лише при `initdb` на порожньому томі; потім пароль живе в каталозі
`pg_authid` всередині тому. Процедури (a) dev: `down -v` + `up`; (b) prod: `ALTER ROLE` → оновити
файл → перезапустити клієнтів (або два облікові записи для нульового простою).

**5. bcrypt/Argon2id замість SHA-256.** SHA-256 спроєктована бути швидкою: GPU перебирає мільярди
хешів за секунду, тож витік таблиці = швидкий брутфорс словником. bcrypt/Argon2id — повільні
KDF. **Сіль** — випадкове унікальне значення для кожного пароля, що зберігається разом з хешем;
робить однакові паролі різними хешами і знецінює rainbow-таблиці. **Робочий фактор** (cost) —
налаштовувана кількість обчислень (у bcrypt 2^cost раундів; в Argon2 — `time_cost`, `memory_cost`,
`parallelism`), яку підвищують із ростом потужності обладнання. Argon2id ще й memory-hard, що
нівелює перевагу GPU/ASIC. У проєкті — Argon2id (`pwdlib`), хеш виду `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>`.

**6. Структура JWT.** `base64url(header).base64url(payload).base64url(signature)`; header —
`{"alg":"HS256","typ":"JWT"}`, payload — claims (`sub`, `iat`, `exp`), signature =
`HMAC-SHA256(key, header + "." + payload)`. Payload лише закодований, не зашифрований — його може
прочитати будь-хто. Будь-яка зміна payload (наприклад `sub`) змінює вхід HMAC, тож старий підпис
не збігається, а новий без ключа обчислити неможливо → 401 (перевірено: змінений токен → 401).

**7. `alg: none` та algorithm confusion.** `alg: none` — атакувальник ставить у заголовок
`"alg":"none"` і прибирає підпис; вразлива бібліотека, що довіряє заголовку, приймає токен без
перевірки. Algorithm confusion — сервер очікує RS256 (публічний ключ для перевірки), а атакувальник
підписує токен HS256, використовуючи **публічний** ключ як HMAC-секрет; якщо бібліотека бере
алгоритм із заголовка, підпис «зійдеться». Захист: `jwt.decode(..., algorithms=["HS256"])` —
явний whitelist, алгоритм з токена ігнорується (перевірено: токен з `alg:none` → 401).

**8. 401 і `WWW-Authenticate`.** 401 Unauthorized означає «запит не автентифіковано: облікові
дані відсутні або недійсні» (на відміну від 403 — «автентифіковано, але заборонено»). Заголовок
`WWW-Authenticate` (RFC 9110) обов'язковий для 401 і повідомляє клієнту схему автентифікації,
яку слід використати. Приклад:
```text
$ curl -i localhost:8000/orders
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Not authenticated"}
```

**9. Ротація `jwt_secret_key`.** Усі раніше видані токени миттєво стають недійсними (401), бо
перевіряються новим ключем; користувачі мають увійти знову (експеримент 1). Для плавної ротації
використовують кілька ключів з ідентифікатором `kid` у заголовку та період перекриття.

**10. Однакове повідомлення при логіні.** Різні повідомлення («користувача не існує» / «невірний
пароль») дозволяють **перелічити користувачів** (username enumeration) і потім цілеспрямовано
підбирати паролі / робити credential stuffing чи фішинг. Тому обидва випадки → 401
`"Incorrect username or password"`; додатково для невідомого користувача все одно виконується
перевірка Argon2 з фіктивним хешем, щоб і час відповіді не видавав різницю (timing attack).

**11. Публічний `/health` і непублікований Forecast API.** `/health` використовують оркестратор,
балансувальник і моніторинг, які не мають токенів; він не повертає даних, тож відкритість
безпечна. Forecast API не публікується, щоб Orders API був **єдиною точкою входу**: уся
автентифікація, валідація, логування й обмеження застосовуються в одному місці; внутрішній сервіс
не можна викликати в обхід контролю доступу; поверхня атаки менша, а внутрішній контракт можна
змінювати без впливу на клієнтів.

**12. Statelessness JWT.** Сервер не зберігає сесій: уся інформація в підписаному токені,
перевірка — лише криптографічна (масштабується горизонтально, без спільного сховища). Наслідок —
токен не можна «відкликати» до `exp`: вихід із системи чи блокування не діють на вже виданий
токен. Пом'якшення: короткий `exp` (30 хв) + refresh-токени, перевірка `is_active` у БД на кожен
запит (реалізовано в `get_current_user`), denylist `jti` у Redis, або ротація ключа (відкликає всі токени).
