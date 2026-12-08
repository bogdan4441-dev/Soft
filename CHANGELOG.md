## Unreleased (2026-12-08, real-file pass)
- Fixed: GDTF import crashed (dmxTo = -1) on real files with mode-dependent ChannelFunctions starting at the same DMX value (3 of 29 real GDTF files); all 29 now import, validate and round-trip.
- Added: Avolites `.d4` personality import as a creation source (modes, channels, DMX ranges; identity prefilled). ChamSys `.hed` is binary and NOT supported.
- Improved manual extraction: header-less tables, repeated channel numbers, Cyrillic look-alike glyphs, prose lines, settings/menu tables, cross-mode matrix tables, multi-mode header (second mode flagged PDF-MULTIMODE).
- Docs: docs/COMPETITIVE_ANALYSIS.md.

## Unreleased
- Локальний ШІ (EXPERIMENTAL): аналізатори працюють з моделлю на цьому комп'ютері через Ollama / LM Studio / llama.cpp (OpenAI-сумісний localhost). Без ключа й без мережі назовні; адреса примусово лише localhost/127.0.0.1; автовиявлення рантайму й моделей; довгі документи ріжуться на частини, режими зливаються.
- ШІ-аналізатори (EXPERIMENTAL, опційно): «Видобути за допомогою ШІ» і «Перевірка ШІ» у діалозі створення приладу. Anthropic Messages API з ключем користувача (лише в пам'яті), явна згода перед надсиланням тексту, вихід ШІ суворо валідується, довіра ≤ MEDIUM, режими ШІ вимкнені за замовчуванням, метод у доказах `ai-inferred`. Перевірено лише на імітації API.
- Створення приладу з документів: PDF, CSV/TSV/TXT, XLSX, DOCX (EXPERIMENTAL, без додаткових залежностей). Фото/скани відхиляються з поясненням (OCR відсутній).
- Створення приладу з нуля за PDF-мануалом: кнопка «Створити прилад із PDF…» (Реєстр і Мануали), не потребує наявного приладу.
- Firmware Registry (EXPERIMENTAL): таблиця `firmware_versions` (міграція v6), сервіс `services/firmware.py`, діалог «Прошивки» в Інспекторі. Режими задаються окремо для кожної версії; версія без записаних режимів = UNKNOWN і не успадковує режими іншої. Порівняння прошивок A↔B.
- Докази PDF: `provenance.evidence` (режим, DMX-адреса, канал, сторінка, метод, примітки) пишеться при імпорті з PDF; нова вкладка «Докази (PDF)» в Інспекторі.

# Changelog

## 0.1.0-alpha
- FixtureIR core (derived `modeCount`, canonical hash), SQLite з міграціями, аудит, життєвий цикл.
- GDTF-адаптер підключено до UI; валідація з кодами DMX/REF/RDM/META/STRUCT; повідомлення UA/EN.
- Конвертер з бар'єрами CONV-*, round-trip, схема сесії; чесний реєстр адаптерів.
- Сторінка порівняння профілів, палітра команд Ctrl+K, режими Standard/Engineering, щільність, високий контраст.
- Windows: каталог «Документи» через Known Folder API (OneDrive), PyInstaller, Inno Setup, GitHub Actions.
- Мануали: прикріплення PDF до приладу (копія в Documents\B-LumaForge\Manuals, SHA-256, перевірка %PDF-, без розбору вмісту).
- EXPERIMENTAL: видобування таблиць DMX із PDF-мануалів → чернетка → перегляд/правка → новий прилад (позначений як PDF-derived, не верифікований).
- Редактор приладу: правка назви режиму, назви/атрибута/адрес каналу та DMX-діапазону функції прямо в таблицях; додавання й видалення каналів; Undo/Redo; жива валідація робочої копії; поле «Проблеми» з переходом до каналу.
- Ревізії: «Зберегти» створює нову незмінну ревізію (стара не змінюється), стан повертається в DRAFT і запускається валідація; «Історія» — повернення до старої ревізії як нової; усе в аудиті. Міграція БД v3.
- Автозбереження (чернетка кожні 15 с і при зміні приладу/закритті), відновлення після збою з запитом; експорт завжди зі збереженої ревізії.
- Profile Diff Studio: порівняння ревізій одного приладу, режим↔режим, прилад↔прилад; рівні (метадані/режим/канал/fine/атрибут/функція/діапазон DMX/типове/фізичний/колесо/геометрія/RDM) і стани; фільтри; лічильники по станах. Станів INFERRED/CONFLICT поки немає (потребують provenance).
- EXPERIMENTAL: Manual Version Diff — порівняння двох PDF одного приладу (додані/прибрані/перенесені канали, назви, діапазони, режими, кількість каналів) та Fixture Impact Analysis (які канали FixtureIR можуть бути зачеплені). FixtureIR не змінюється.
- Fixture Fingerprint (похідні дані) і EXPERIMENTAL Discovery лише по ЛОКАЛЬНИХ джерелах: реєстр + тека Documents\B-LumaForge\Library (.gdtf / .fixtureir.json). Режими Smart/Identity/Channels, оцінки Identity/Mode/DMX/Function/Physical/RDM, поріг збігу. Довіра до локальних файлів — UNKNOWN. Дії: Порівняти / Використати як доказ / Імпорт у пісочницю (новий DRAFT) / Відхилити; жодного перезапису FixtureIR. Онлайн-конектори не реалізовані й не імітуються. Міграція БД v4.
- Discovery: онлайн-джерело GDTF Share (документований REST API gdtf-share.com/apis/public: login → список → завантаження). Потрібен власний акаунт; пароль лише в пам'яті; кеш списку 120 хв, файлів ≤24 год; мережа лише під час пошуку, у фоновому потоці. Довіра — як позначено сервісом (Manuf. → VERIFIED_OFFICIAL_LIBRARY, User → COMMUNITY). Топ-3 кандидати завантажуються для повної оцінки каналів, решта — лише за назвою й режимами. НЕ перевірялось на живому сервісі (немає доступу з середовища розробки): протестовано на імітації за документацією. MA/Avolites/ChamSys/ETC/Fixture.ID без публічного API — не підключені. Міграція БД v5.
