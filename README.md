# Smart Campus

Smart Campus бірінші курс студенттеріне кампус қызметін, жауапты кеңсені және байланыс деректерін бір жерден табуға көмектеседі. 13-зертхана MVP мен жоба паспортын уақытша HTTPS сілтемесі арқылы көрсетеді. 14-зертхана Nginx жауап тақырыптарын және сұраныс шектеулерін тексереді.

## Windows жүйесінде іске қосу

Docker Desktop іске қосылғанда PowerShell терезесінде орындаңыз.

```powershell
Set-Location C:\project
powershell -ExecutionPolicy Bypass -File .\scripts\initialize-labs.ps1
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps --all
docker compose exec nginx nginx -t
```

Браузерде [жергілікті HTTPS сайтын](https://localhost/) ашыңыз. Nginx жергілікті сертификатына браузер ескерту көрсетуі мүмкін. Compose хосттың `127.0.0.1` мекенжайында тек `80` және `443` порттарын ашады. `8080` туннельдің Docker желісінде қолданылады. PostgreSQL пен Flask порттарына хосттан тікелей қосылу қарастырылмаған. [Docker Compose іске қосу құжаттамасы](https://docs.docker.com/reference/cli/docker/compose/up/)

Әкімші аккаунты `admin@campus.kz`. Құпиясөзді жергілікті `.env` ішіндегі `ADMIN_PASSWORD` мәнінен алыңыз. `.env`, жеке TLS кілттері мен дерекқор көшірмелерін скриншоттан және GitHub коммитінен тыс ұстаңыз. `docker compose config --quiet` конфигурацияны құпия мәндерді экранға шығармай тексереді.

Бұрыннан PostgreSQL томы бар басқа көшірмеде `.env` алғаш жасалса, `POSTGRES_PASSWORD` мәні сол база құрылғанда қолданылған құпиясөзбен сәйкес болуы керек. Инициализация скриптіне оны `-ExistingDatabasePassword (Read-Host -AsSecureString)` параметрімен беруге болады.

Жергілікті жауап пен тақырыптарды тексеру үшін сұраныстарды бір-бірден жіберіңіз. `-k` тек жергілікті сертификатпен тексеруге арналған.

```powershell
curl.exe -sSI http://localhost/
curl.exe -ksSI https://localhost/
curl.exe -ksS https://localhost/health
curl.exe -ksSI https://localhost/static/style.css
```

Күтілетін нәтижелер — HTTP беті HTTPS-ке `301` береді, HTTPS басты беті мен CSS `200` береді, `/health` күйі `ok` және `primary_recovery: false`, `standby_recovery: true` мәндерін қайтарады.

## 13-зертхана және Cloudflare Quick Tunnel

Жергілікті `/health` сәтті өткеннен кейін уақытша туннельді іске қосыңыз.

```powershell
docker compose --profile public up -d cloudflared
docker compose --profile public ps
docker compose --profile public logs --tail=60 cloudflared

$publicUrl = (Read-Host 'cloudflared журналындағы HTTPS мекенжайы').TrimEnd('/')
curl.exe -sSI "$publicUrl/"
curl.exe -sS "$publicUrl/health"
```

Сол URL-ді телефонның мобильді интернетімен ашып, басты бет пен `/health` жауабын тексеріңіз. Quick Tunnel қайта іске қосылғанда URL өзгеруі мүмкін және `cloudflared` тоқтағанда қолжетімділік аяқталады. Cloudflare арқылы тұрақты жариялау үшін тіркелген доменді, үнемі жұмыс істейтін хостты және басқарылатын туннельді пайдаланыңыз. [Cloudflare Quick Tunnel құжаттамасы](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

### Бір web контейнері тоқтағандағы тексеріс

`web_replica` күйі дұрыс екенін алдын ала растаңыз. `web` контейнерін уақытша тоқтатып, ашық URL-ге бір сұраныс жасаңыз. Реплика қызмет еткенін `200` жауабы мен Nginx журналындағы `upstream` мәнінен тексеріңіз. Сынақ аяқталған соң бірінші контейнер қайта қосылады.

```powershell
docker compose stop web
try {
    docker compose ps --all
    curl.exe -sSI "$publicUrl/"
    docker compose logs --tail=20 nginx
} finally {
    docker compose start --wait web
}
```

Демонстрация мен 14-зертхананың сыртқы сканы біткен соң уақытша сілтемені жабыңыз.

```powershell
docker compose --profile public stop cloudflared
```

### Жоба паспорты және нарық деректері

`/admin/project` бетін әкімшімен ашып, барлық бөлімін тексеріңіз. Сақтау кезінде дерек `primary` базасына жазылады. Өзгерісті сақтап, бетті қайта ашу арқылы сақталғанын тексеріңіз. Бөлек тест аккаунтымен `/admin/project` ашып, `403` немесе кіру бетіне бағыттау нәтижесін тіркеңіз.

Кемінде бес шынайы бірінші курс студентімен сұхбат немесе сауалнама өткізіңіз. Әр қатысушыдан соңғы рет қандай кампус қызметін іздегенін, оны қайдан іздегенін және қанша уақыт кеткенін сұраңыз. Сол қызмет пен кеңсені Smart Campus арқылы табуын сұрап, екі тәсілдің уақыты мен тапсырманың орындалуын тіркеңіз. Есепте аттың орнына қатысушы кодын пайдаланыңыз. Бастапқы нәтижелер жиналған соң паспорттағы сұраныс пен пилот метрикасы бөлімдеріне нақты қорытынды енгізіңіз.

Паспорттағы TAM — 678 114, SAM — шамамен 208 900 адам. SOM — пилотқа шақырылатын 200 студенттің 60%-ы тіркеліп, тіркелгендердің 70%-ы негізгі әрекетті орындайды деген болжам бойынша 84 белсенді студент. Бәсекелестердің функциялары, бағасы және қолжетімділігі жоба паспортында көрсетілген. [Ұлттық статистика бюросы](https://stat.gov.kz/news/aza-stan-respublikasynda-y-zho-ary-zh-ne-zho-ary-o-u-ornynan-keyingi-bilim-/), [Platonus](https://platonus.kz/), [Moodle](https://support.moodle.com/support/solutions/articles/80000825155-moodlecloud-and-moodle-hosting-options), [Google for Education](https://edu.google.com/intl/ALL_us/workspace-for-education/editions/overview/)

| Бағалау тармағы | Балл | Есепке тіркелетін дәлел |
| --- | ---: | --- |
| Әкімші және дерекқор | 25 | Паспорттың скриншоты, сақталған өзгеріс және қарапайым пайдаланушыға берілген жауап |
| Нарықты талдау | 15 | Кемінде 5 нақты сұхбат, 3 бәсекелес, TAM/SAM/SOM есебі және MVP шешімі |
| MVP көрінісі | 25 | Басты бет, жоба туралы, каталог, сауалнама және байланыс бөлімдерінің мобильді және десктоп көрінісі |
| GitHub | 10 | Репозиторий URL-і, логикалық коммиттер мен README, құпия файлдарды тексеру |
| Тегін жариялау | 25 | Уақытша URL, контейнерлер күйі, туннель журналы, `/health` және failover дәлелі |

Тіркелетін нақты мәндер — уақытша URL `________`, сыртқы `/health` `________`, қарапайым пайдаланушының жауабы `________`, failover HTTP коды `________`, GitHub репозиторийі `________`.

## 14-зертхана және Nginx қорғанысы

Бастапқы SecurityHeaders бағасын *14-зертхана өзгерістеріне дейінгі* Nginx конфигурациясы жұмыс істеген кезде жазыңыз. Сол нұсқа сақталған болса, бастапқы скриншотты бөлек демонстрацияда түсіріңіз. Қазіргі конфигурациямен жаңа скан жасаған кезде `Final Grade`, `Raw Headers` және `Missing Headers` бөлімдерін сақтаңыз. Екі скан үшін нақты ашық Quick Tunnel URL-ін қолданыңыз. `lab.local` мен `localhost` тек жергілікті тексеріске арналған. A немесе A+ — мақсатты баға. [SecurityHeaders](https://securityheaders.com/)

`docker compose exec nginx nginx -t` нәтижесін есепке қосыңыз. Жергілікті және ашық HTTPS жауабындағы жеті тақырыпты салыстырыңыз. Олар `Strict-Transport-Security`, `Content-Security-Policy`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` және `Cross-Origin-Opener-Policy`. Браузерден басты бетті, каталог суреттерін, картаны, тіркелуді және әкімші панелін қарап шығыңыз. [Nginx жауап тақырыптары](https://nginx.org/en/docs/http/ngx_http_headers_module.html)

`429` дәлелі зертхананың рұқсат етілген жергілікті сынағынан жиналады. Nginx журналынан бұрын тіркелген `429` жолдарын оқыңыз да, кейін бір қалыпты жергілікті сұраныстың `200` жауабын жазыңыз. Журналда `429` болмаған жағдайда кестедегі тармақ күтілуде қалады.

```powershell
docker compose logs --since=2m nginx | Select-String 'status=429'
curl.exe -ksSI https://localhost/
```

| Бағалау тармағы | Балл | Есепке тіркелетін дәлел |
| --- | ---: | --- |
| Бастапқы аудит пен дәлел | 15 | Бастапқы HTTP коды `________`, баға `________`, жетіспеген тақырыптар `________`, скриншот |
| Қауіпсіздік тақырыптары | 30 | `nginx -t` нәтижесі `________`, жергілікті және ашық жауаптағы тақырыптар `________` |
| Сұраныс пен қосылым лимиті | 25 | Қалыпты HTTP коды `________`, 429 журналы `________` |
| SecurityHeaders қайта тексерісі | 15 | Соңғы баға `________`, Raw Headers және Missing Headers скриншоты |
| GitHub коммиті және қорытынды | 15 | Коммиттің сілтемесі `________` және төмендегі қорытынды |

### 14-зертхананың қорытындысы

Қауіпсіздік тақырыптары браузерге қай ресурстарды жүктеуге және бетпен қалай жұмыс істеуге болатынын көрсетеді. CSP сыртқы скрипттерді шектеп, каталогтағы HTTPS суреттері мен OpenStreetMap картасына рұқсат береді. Nginx бір IP-ге секундына 10 сұраныс пен 20 қатар қосылым шегін қолданады, ал шектен асқан сұранысқа `429` қайтарады. Quick Tunnel артында Nginx бірнеше келушіні cloudflared контейнерінің бір IP мекенжайы арқылы көруі мүмкін. Көлемді желілік DDoS трафигін сыртқы қорғау қабаты сүзеді, ал Nginx лимиттері қолданбаға түсетін сұраныстарды реттейді. [Nginx сұраныс шектеуі](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html), [Nginx қосылым шектеуі](https://nginx.org/en/docs/http/ngx_http_limit_conn_module.html)

## GitHub дәлелі

Жобаның `origin` мекенжайын және ағымдағы тармақты тексеріңіз. `git log --oneline` нәтижесі мен GitHub-тағы тармақ сілтемесін есепке қосыңыз. [Smart Campus репозиторийі](https://github.com/n246449-glitch/smart-campus-portal)

```powershell
git remote -v
git status --short
git check-ignore .env certs/lab.local.key
git log --oneline -n 8
```
