# Архітектура
Source → Importer → **FixtureIR** → Validation → Mapping → Exporter → Target. Реєстр і UI — проєкції FixtureIR.
- `core/` — схема, похідні (`mode_count`, footprints), канонічний JSON/хеш, семантичний diff.
- `validation/` — рушій правил зі стабільними кодами; тексти UA у `resources/i18n/validation.uk.json`.
- `storage/` — SQLite (`PRAGMA user_version`, `BEGIN IMMEDIATE`). `services/` — реєстр, конвертація, аудит, налаштування.
- `adapters/` — GDTF та реєстр адаптерів. `ui/` — PySide6. Оригінальний файл-джерело не змінюється.
Стани CROSS_VERIFIED / PHYSICALLY_VERIFIED / CERTIFIED програма встановити не може (`PermissionError`).
