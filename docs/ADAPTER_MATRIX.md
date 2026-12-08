# Матриця адаптерів (джерело істини: `registries/conversion-adapter-registry.v1.json`)

| Формат | Імпорт | Експорт | Пріоритет |
|---|---|---|---|
| FixtureIR JSON | VERIFIED | VERIFIED | P0 |
| GDTF | EXPERIMENTAL | EXPERIMENTAL | P0 |
| grandMA3 XML, Avolites D4, ChamSys | PLANNED | PLANNED | P2 |
| Hog, ETC Eos, ONYX | RESEARCH_REQUIRED | RESEARCH_REQUIRED | P3 |

VERIFIED вимагає незалежних доказів; GDTF лишається EXPERIMENTAL, доки немає перевірки на реальних файлах і Windows.
Конвертер відмовляє для PLANNED/RESEARCH_REQUIRED (`CONV-UNSUPPORTED-001`).

## PDF-мануали (не консольний формат)
Видобування каналів із PDF — **EXPERIMENTAL** (`services/pdf_extract.py`). Підтримує таблиці з лініями та текстові списки каналів; сканів (без текстового шару) не розпізнає, OCR немає. Результат завжди чернетка з попередженням `PDF-EXTRACT-001`.


## Онлайн-джерела Discovery
| Джерело | Статус | Примітка |
|---|---|---|
| Реєстр / тека Library | EXPERIMENTAL | локально, довіра UNKNOWN |
| GDTF Share | EXPERIMENTAL | REST API за документацією; потрібен акаунт; не перевірено на живому сервісі |
| MA Fixture Share, Avolites, ChamSys, ETC/Hog, Fixture.ID | НЕ ПІДКЛЮЧЕНО | публічного API не знайдено; результати не імітуються |


## Вхідні документи для створення фікстури
| Формат | Статус | Примітка |
|---|---|---|
| PDF з текстовим шаром | EXPERIMENTAL | таблиці й текстові списки; PDF зберігається як мануал приладу |
| CSV / TSV / TXT | EXPERIMENTAL | колонки Channel / Function / DMX value / Description; кодування UTF-8 або cp1251 |
| XLSX | EXPERIMENTAL | усі аркуші; формули не обчислюються (беруться збережені значення) |
| DOCX | EXPERIMENTAL | таблиці Word; без таблиць — текстові рядки |
| Фото, скани (PNG/JPG/TIFF…) | НЕ ПІДТРИМУЄТЬСЯ | потрібен OCR, його в програмі немає; відмова `DOC-OCR-001` |
| Профілі консолей (MA3/Avolites/ChamSys) | PLANNED | потрібні реальні файли для перевірки |

## ШІ-аналізатори
| Аналізатор | Статус | Примітка |
|---|---|---|
| ШІ-видобування режимів/каналів із тексту документа | EXPERIMENTAL | потрібен API-ключ користувача і мережа; результат — чернетка (🤖), довіра ≤ MEDIUM |
| ШІ-перевірка чернетки режиму проти тексту | EXPERIMENTAL | лише зауваження, нічого не редагує |
| Локальна модель (Ollama / LM Studio / llama.cpp) | EXPERIMENTAL | дані не залишають комп'ютер; потрібен встановлений рантайм і модель; перевірено на справжньому loopback-сервері-імітації, не на реальній моделі |
| Не підключено живий сервіс у цьому середовищі | — | клієнт перевірено на імітації API; перший реальний запуск зробить користувач |
ШІ ніколи не встановлює CROSS_VERIFIED / PHYSICALLY_VERIFIED / CERTIFIED.


## Real-file verification (2026-12-08)
| Format | Direction | Status |
|---|---|---|
| GDTF (.gdtf) | import + export | verified on 29 real files (import, validate, round-trip); validator still reports overlaps for mode-dependent functions (mode dependencies not modelled) |
| Avolites (.d4) | import only | verified on 4 real files; export PLANNED |
| ChamSys (.hed) | - | NOT supported: binary/obfuscated, no specification available |
| grandMA3 | - | PLANNED (no sample) |
