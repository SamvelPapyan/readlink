# ReadLink

ReadLink-ը տպագիր գրքերի և PDF-ների տեղային վեբ հավելված է։ Ինտերֆեյսը հիմնված է կից մեծ, միջին և փոքր էկրանների դիզայնների վրա։

## Գործարկում Docker-ով

Windows-ում անհրաժեշտ է աշխատող Docker Desktop՝ Docker Compose-ով։ Բացիր PowerShell-ը նախագծի պանակում և գործարկիր։

```powershell
docker compose up --build -d --wait
```

Բացիր [http://127.0.0.1:8000](http://127.0.0.1:8000) և սեղմիր **Փորձել ցուցադրական տարբերակը**։ Django-ն առաջին մեկնարկի ժամանակ կիրառում է միգրացիաները, երբ PostgreSQL 17-ը պատրաստ է։ Python-ը, PostgreSQL-ը և Tesseract-ը աշխատում են կոնտեյներներում։ Ցուցադրական հաշիվը պարունակում է օրինակ գրքեր և նշումներ։

```powershell
docker compose logs -f app
docker compose exec app python manage.py test
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
docker compose down
```

`docker compose down`-ից հետո հաշիվները, գրառումները և ներբեռնված ֆայլերը մնում են Docker-ի `readlink_db` և `readlink_app` հատորներում։ PostgreSQL-ին նախագծի մյուս կոնտեյները միանում է `db:5432` հասցեով։ Հավելվածի պորտը հասանելի է միայն տեղային համակարգչում։

## Կարգավորումներ

- **Պորտ և PostgreSQL**։ Լռելյայն արժեքները փոխելու համար պատճենիր `.env.example`-ը որպես `.env`։ `READLINK_PORT`-ը փոխում է դիտարկիչի պորտը։ `POSTGRES_DB`, `POSTGRES_USER` և `POSTGRES_PASSWORD` արժեքներն օգտագործվում են բազայի սկզբնական ստեղծման ժամանակ։ Արդեն գոյություն ունեցող բազայի դերը կամ գաղտնաբառը փոխիր հենց PostgreSQL-ում և հետո համաժամացրու `.env`-ը։ Նախկին SQLite ֆայլի տվյալներն այս մեկնարկով ավտոմատ չեն տեղափոխվում։
- **Գործարկում Docker-ից դուրս**։ Տեղադրիր `requirements.txt`-ի կախվածությունները, միացրու PostgreSQL-ը և դիր `DATABASE_URL`՝ օրինակ `postgresql://readlink:password@127.0.0.1:5432/readlink`։ Կարող ես նաև օգտագործել `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`։ Այնուհետև գործարկիր `python manage.py migrate` և `python manage.py runserver --insecure`։
- **Book Memory**։ Նկարը մշակվում է տեղային `pytesseract` փաթեթով և Tesseract շարժիչով։ Docker-ը տեղադրում է հայերենի (`hye`) և անգլերենի (`eng`) մոդելները։ Լռելյայն `OCR_LANGUAGES=hye+eng` է։ Ճանաչված տեքստը կարող ես խմբագրել նախքան պահպանումը։ Docker-ից դուրս տեղադրիր Tesseract-ը և լեզվական մոդելները, անհրաժեշտության դեպքում դիր `TESSERACT_CMD`-ը որպես գործարկվող ֆայլի ուղի։
- **Էլ. նամակ**։ Առանց SMTP կարգավորումների 6-նիշանոց կոդը երևում է `docker compose logs app` հրամանի ելքում։ Իրական ուղարկման համար `.env`-ում դիր `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`։ `SMTP_TLS=1` լռելյայն միացված է։
- **Google մուտք**։ `.env`-ում դիր `GOOGLE_CLIENT_ID` և `GOOGLE_CLIENT_SECRET`։ Google-ում գրանցիր վերադարձի հասցեն՝ `http://127.0.0.1:8000/auth/google/callback/`։ Եթե փոխել ես պորտը, նույնը փոխիր Google-ի կարգավորումներում։

## Կոդի կառուցվածքը

| Ֆայլ կամ պանակ | Նպատակ |
| --- | --- |
| `config/` | Django-ի կարգավորումներ, PostgreSQL և ուղիներ |
| `books/models.py`, `books/migrations/` | Հաշիվների, գրքերի, նշումների և առաջընթացի սխեմա |
| `books/views.py`, `books/auth_views.py` | Վեբ էջեր, անձնական գրադարան և հաշիվ |
| `books/services.py` | PDF մշակում, OCR-ը `pytesseract`-ով և առաջընթացի հաշվարկ |
| `books/templates/`, `books/static/` | Python/Django ձևանմուշներ, հարմարվող CSS ու տեղային JavaScript՝ տեսախցիկի և ընթերցիչի համար |
| `books/api.py` | Տարբերակավորված JSON API-ի մեկնարկային գործառույթներ |

JSON API-ն ներառում է `GET /api/v1/books/`, `GET/PATCH /api/v1/books/<id>/` և `GET /api/v1/notes/`։ Ցանկերի `after` պարամետրը վերցնում է նախորդ պատասխանի `next` արժեքը։ API-ն օգտագործում է Django-ի վեբ սեսիա։ `PATCH`-ի համար անհրաժեշտ է նաև `X-CSRFToken`։ Բջջային հավելվածի համար հետագայում անհրաժեշտ կլինի առանձին նույնականացման հոսք։

Ընթերցիչը տեքստ պարունակող PDF-ի էջերը ցուցադրում է խմբագրվող չափով և տառատեսակով, ինչպես նաև հասանելի է էջի բնօրինակը։ Պատկերային PDF-ում էջը ցուցադրվում է որպես պատկեր։ Book Memory-ի OCR-ը նախատեսված է ընտրված լուսանկարների համար։ Առաջընթացում էջերի թիվը հաշվվում է նոր առավելագույն էջից, իսկ PDF-ի ժամանակը՝ երբ ընթերցիչի ներդիրը տեսանելի է։ «Բացահայտել» բաժինը աշխատում է տեղային հինգ գրքի կատալոգով։

Այս փաթեթը նախատեսված է տեղային օգտագործման համար։
