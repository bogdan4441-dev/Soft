# Gap report (станом на 0.1.0-alpha)

## Закрито в цій збірці
Каталог «Документи» (Known Folder API), порівняння профілів, Ctrl+K, Standard/Engineering, щільність, чесні статуси адаптерів, CI-файли.

## Додано: PDF
Прикріплення PDF до приладу та EXPERIMENTAL-видобування каналів (перевірено на синтетичних PDF; реальні мануали різних виробників — не перевірялись).

## Відкрито / не перевірено
1. **Windows-збірка, інсталятор і CI не запускались.** Перший прогін `build-windows.yml` — обов'язковий.
2. Припущення GDTF 1.2: типові PhysicalFrom/To = 0/1 — звірити зі специфікацією.
3. `Ukrainian.isl` у Chocolatey-пакеті Inno Setup — звірити, інакше прибрати мову з `.iss`.
4. Версії GitHub Actions (checkout@v4, setup-python@v5, upload-artifact@v4) — звірити актуальність.
5. Обов'язки LGPL для Qt при поширенні — юридична перевірка (див. THIRD_PARTY_NOTICES.md).
6. Переклад мови застосовується після перезапуску (живе перемикання не реалізоване).
7. Не реалізовано: Pixels, Discovery, ручні mapping-рішення, адаптери P2/P3, редагування профілів.
8. Точність видобування PDF на реальних мануалах невідома: потрібна вибірка справжніх файлів. Багатоколонкові макети, зображення таблиць і скани не підтримуються.
9. Тип ліцензії не визначено навмисно.


## Оновлення: редактор, diff, discovery
- ГОТОВО (Alpha): редактор каналів з ревізіями та автозбереженням; Profile Diff Studio (ревізії/режими/прилади); Manual Version Diff (EXPERIMENTAL); локальний Discovery (EXPERIMENTAL).
- НЕ ГОТОВО: онлайн-бібліотеки (GDTF Share, MA, Avolites, ChamSys, ETC/Hog, Fixture.ID); адаптери MA3/Avolites/ChamSys/Hog/Eos/ONYX (потрібні реальні зразки файлів і перевірка на пультах — до того лишаються PLANNED/RESEARCH_REQUIRED); Expert Council; Firmware Registry; provenance/evidence на рівні кожного факту; повний нижній IDE-панель; Windows-інсталятор і CI не запускались.


## Оновлення: Firmware Registry і докази
- Firmware Registry — реалізовано (EXPERIMENTAL): версії, явна доступність режимів, порівняння A↔B, без перенесення між прошивками. Не реалізовано: автоматичне визначення прошивки з RDM-відповіді пристрою.
- Докази по факту — реалізовано для PDF-імпорту (сторінка, метод). Для GDTF/інших джерел докази лишаються на рівні `provenance.sources`.
- Лишається: адаптери MA3/Avolites/ChamSys (потрібні реальні файли), Expert Council, Source Registry UI, нижня IDE-панель, інсталятор/CI.


## 2026-12-08 live test on 12 real manuals
- Reliable: clean DMX tables (Flash 2 Magic, PRO LUX arc 4418IP 11CH, Strobe Line 7/13CH, Hot Profile 36CH).
- Fixed: header-less tables, repeated channel numbers per value row, Cyrillic look-alike glyphs, prose lines read as channels, settings/menu tables.
- Still unreliable: multi-column dual-mode tables (second mode not read, flagged PDF-MULTIMODE), channel numbers in merged cells, K150/Twister/Warcraft/led beam (extra low-confidence candidates), uplight 418 (nothing found).
- Not verified: AI analyzers with a real model; console formats; GDTF Share live.
