# B·LumaForge 0.1.0 Alpha

FixtureIR-центричний інструмент для профілів світлових приладів. **Платформа: Windows 10/11 x64.**
Автор: LightBohdan Ukraine · © 2026 LightBohdan Ukraine · FixtureIR 3.2-G · Тип ліцензії: Не визначено.

## Запуск
```powershell
.\run_windows.ps1                 # з вихідного коду (Python 3.12 x64)
.\packaging\windows\build.ps1     # тести + PyInstaller + self-test exe
```
Тести (будь-яка ОС): `pip install -r requirements-dev.txt && python -m pytest`

## Що працює (автоматично перевірено на Linux/offscreen Qt)
Імпорт GDTF → FixtureIR → SQLite-реєстр → інспектор → валідація (DMX/REF/RDM) → експорт GDTF/FixtureIR з round-trip,
порівняння профілів, палітра команд (Ctrl+K), режими Standard/Engineering, щільність, UA/EN, темна/світла тема.

## Що НЕ перевірено
Збірка `.exe`, інсталятор Inno Setup та CI **ще жодного разу не запускались на Windows**. Перший запуск
GitHub Actions (`build-windows.yml`) — це перша реальна перевірка. Адаптер GDTF має статус EXPERIMENTAL.
Інші формати (MA3, Avolites, ChamSys, Hog, Eos, ONYX) — PLANNED / RESEARCH_REQUIRED, функціональність не імітується.

Див. `docs/GAP_REPORT.md`, `docs/ADAPTER_MATRIX.md`, `docs/ARCHITECTURE.md`.
