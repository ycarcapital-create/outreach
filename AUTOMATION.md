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

В `install` среды: `pip install -e .`

Сеть среды должна пускать сайты компаний, `overpass-api.de`, SMTP-порт и IMAP.

## Расписание

Раз в сутки. Репозиторий `outreach`, ветка с этим кодом. В задание вставьте текст ниже целиком.

Один запуск обходит 4 города и до 20 сайтов, затем отправляет не больше 15 писем. Полный список городов перебирается по кругу. Тридцать писем с паузой 60–180 секунд занимают около часа; 15 укладываются спокойнее. Лимит можно поднять флагом `--limit`, когда прогон стабильно доходит до конца.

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

Дальше сбор и поиск ящиков только для сегодняшнего окна городов:

python3 -m asimo_outreach collect --osm --rotate-daily --city-limit 4 --max-per-query 8
python3 -m asimo_outreach find-emails --limit 20
python3 -m asimo_outreach pending --limit 15 > /tmp/pending.json

Прочитай /tmp/pending.json. Один адрес в этом списке встречается один раз. Для каждой компании напиши отдельное коммерческое предложение на русском по полям site_text, description, name, city и industry_label. Это не общее знакомство.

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
python3 -m asimo_outreach send --limit 15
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
