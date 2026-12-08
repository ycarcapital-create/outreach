# Ежедневный запуск во вкладке автоматизации

Автоматизация каждый раз получает новую машину. База `data/outreach.db` на ней не сохранится. Снимок `data/state.json` лежит на отдельной ветке `outreach-state`, чтобы отписки и уже отправленные адреса не потерялись.

Ключ модели не нужен. Письмо пишет сам агент этого запуска, без шаблона.

## Секреты среды

В секретах облачной среды репозитория должны быть:

- `SMTP_HOST`
- `SMTP_PORT` (обычно `587`)
- `SMTP_USER`
- `SMTP_PASSWORD`
- `SMTP_FROM` (`info@asimo.by`)
- `SMTP_STARTTLS` (`true`)
- `IMAP_HOST`, `IMAP_PORT`, `IMAP_USER`, `IMAP_PASSWORD` — чтобы видеть ответ «отписка» и bounce

`ASIMO_LLM_API_KEY` не задавайте.

Таблица подтверждения уже создана. Письма туда пишет агент через MCP Google Sheets, отдельный ключ Google не нужен.

https://docs.google.com/spreadsheets/d/11rGAuWSCyrlLsGeeTGZanbZfKWmqt0Qgb6LLskkA728/edit

Колонка `status`: «на подтверждении», «подтверждено», «отклонено», «отправлено». Отправка идёт только после «подтверждено».

В `install` среды: `pip install -e .`

Сеть среды должна пускать сайты компаний, `overpass-api.de`, SMTP-порт и IMAP.

## Расписание

Раз в сутки. Репозиторий `outreach`, ветка с этим кодом. В задание вставьте текст ниже целиком.

Один запуск собирает 30 писем на подтверждение. В запрос карты попадают точки с сайтом или почтой. Адрес берётся из карточки OSM и со страниц сайта: любой опубликованный ящик компании, кроме noreply. Если сайта нет, но почта в открытых данных есть, письмо всё равно пишется. Если после первого окна адресов меньше 30, агент берёт следующие города (`--city-offset 4`, затем `8`) и повторяет сбор, пока не наберёт 30 писем. Отправка за запуск — только уже подтверждённые, не больше 15. Новые 30 ждут отметки в таблице.

## Текст задания

```text
Ты запускаешь ежедневную рассылку ASIMO из этого репозитория. Не вызывай команду analyze. Не сочиняй письмо по заготовленному шаблону из кода: для каждой компании текст должен следовать из её сайта.

Если команды asimo-outreach нет, выполни pip install -e .

В начале, не переключая текущую ветку с кодом, забери прошлый снимок базы:

git fetch origin outreach-state || true
if git cat-file -e origin/outreach-state:data/state.json 2>/dev/null; then
  git show origin/outreach-state:data/state.json > data/state.json
fi
python3 -m asimo_outreach state-import --path data/state.json

Сначала отправь только то, что уже подтверждено в Google Таблице. Таблица: spreadsheetId 11rGAuWSCyrlLsGeeTGZanbZfKWmqt0Qgb6LLskkA728, вкладка «Письма». Прочитай её через Google Sheets read_range. Для строк, где status равен «подтверждено» или «отклонено», собери JSON [{"draft_id": 1, "status": "подтверждено"}] и выполни:

python3 -m asimo_outreach apply-confirmation --json /tmp/confirmation.json
python3 -m asimo_outreach send --limit 15

У отправленных писем в колонке status поставь «отправлено» через write_range, не затирая остальные строки. Номера draft_id команда send печатает строкой «Отправленные draft_id:».

Дальше сбор и поиск ящиков только для сегодняшнего окна городов:

python3 -m asimo_outreach collect --osm --rotate-daily --city-limit 4 --max-per-query 12
python3 -m asimo_outreach find-emails --limit 80
python3 -m asimo_outreach pending --limit 30 > /tmp/pending.json

Если в /tmp/pending.json меньше 30 компаний, повтори сбор для следующих окон и снова обнови список, пока писем не станет 30 или не пройдены три окна:

python3 -m asimo_outreach collect --osm --rotate-daily --city-offset 4 --city-limit 4 --max-per-query 12
python3 -m asimo_outreach find-emails --limit 80
python3 -m asimo_outreach pending --limit 30 > /tmp/pending.json

Третье окно — тот же collect с `--city-offset 8`. Адрес не выдумывай: только почта из OSM или со страницы компании.

Прочитай /tmp/pending.json. Один адрес в этом списке встречается один раз. Для каждой компании напиши отдельное коммерческое предложение на русском по полям site_text, description, name, city и industry_label. Это не общее знакомство. Если site_text пустой, примера сайта нет: предложи сайт или лендинг под заявки именно этой компании в её городе и отрасли.

В каждом письме три части:
1. Конкретный пример для этого бизнеса. Возьми боль ниши, которую видно на сайте или которая типична для industry_label, и покажи один сценарий: как ИИ-агент или другое решение из asimo_offers закрывает именно её. Пиши своими словами, без шаблона «Идея:» и «Кейс:».
2. Оффер: бесплатная консультация по расчёту экономической эффективности именно для этой компании. На ней руководитель или владелец узнает, сколько стоит автоматизация этих процессов и какую прибыль даст внедрение. Суммы, проценты и срок окупаемости в письме не называй.
3. Призыв ответить на письмо или позвонить +375336968993 и согласовать консультацию.

Повторно на тот же адрес не пиши и не вызывай save-letter с --force, если письмо для этого адреса уже есть.

Ограничения письма:
- 90–140 слов вместе с подписью
- тема не длиннее 60 символов и без перевода строки
- не придумывай факты, имена клиентов и цифры, которых нет в данных компании и тексте сайта
- не указывай прайс, скидку, тариф и проценты
- обязательно есть пример решения, бесплатная консультация по экономической эффективности, слова про стоимость и прибыль, телефон +375336968993
- в конце дословно:

С уважением,
Команда ASIMO
https://asimo.by
info@asimo.by
+375336968993

Запиши список в /tmp/letters.json. Каждый элемент: company_id, subject, body.
Затем:

python3 -m asimo_outreach save-letter --json /tmp/letters.json
python3 -m asimo_outreach sheet-rows > /tmp/sheet-rows.json

Прочитай /tmp/sheet-rows.json. Добавь эти строки в таблицу через append_rows на вкладку «Письма», после заголовка. Колонки строго по порядку: draft_id, status, company, email, city, country, industry, subject, body. status уже равен «на подтверждении». Не перезаписывай существующие строки и не меняй status, который поставил человек. Затем пометь выгруженные id:

python3 -m asimo_outreach mark-queued --ids 1,2,3

Новые письма в этом запуске не отправляй. Их сначала подтверждают в таблице.

python3 -m asimo_outreach state-export --path data/state.json

Сохрани data/state.json на ветку outreach-state, не коммить его в текущую ветку кода. Если ветки ещё нет, создай её от текущего коммита во временном worktree:

if git cat-file -e origin/outreach-state 2>/dev/null; then
  git worktree add --detach /tmp/outreach-state origin/outreach-state
else
  git worktree add -b outreach-state /tmp/outreach-state HEAD
fi
mkdir -p /tmp/outreach-state/data
cp data/state.json /tmp/outreach-state/data/state.json
git -C /tmp/outreach-state add -f data/state.json
git -C /tmp/outreach-state commit -m "Update outreach state"
git -C /tmp/outreach-state push -u origin HEAD:outreach-state

Если SMTP не задан, не пытайся отправлять и напиши, каких переменных нет. В ответе укажи, сколько компаний собрано, сколько писем принято и сколько ушло. Не цитируй тексты писем и не показывай пароли.
```
