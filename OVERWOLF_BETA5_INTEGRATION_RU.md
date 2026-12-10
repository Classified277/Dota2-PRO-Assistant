# Интеграция Overwolf с Dota 2 PRO Assistant 5.0.0-beta.5

Эта ветка объединяет базовую архитектуру beta.5 с экспериментальным Overwolf Native runtime.

## Архитектура
- Python-приложение beta.5 сохраняет основной UI, Draft Assistant, Smart Builds, Replay Analyzer, аналитику и существующий Dota GSI.
- Dota GSI продолжает работать на 127.0.0.1:3000.
- Overwolf обнаруживает Dota 2 (game class ID 7314), подписывается на доступные GEP-события и пересылает именованные события в Python bridge на 127.0.0.1:3011/events.
- Python bridge ограничивает входной JSON 64 КБ и принимает соединения только на loopback.
- События GEP пока диагностические: неизвестные поля не преобразуются в GSI и не меняют пики/сборки до проверки реальных payload на Windows.

## Локальный запуск
1. Запустить Python приложение.
2. Загрузить папку over wolf runtime из интегрированного исходного архива как unpacked app в Overwolf Developer Tools.
3. Запустить Dota 2.
4. Проверить обнаружение игры, GEP и статус Python bridge.

## Проверки
- Python compileall: успешно.
- Python unit tests: 71 пройден.
- Node.js syntax check для Overwolf main.js: успешно.
- manifest.json: успешно разбирается.
- Реальный Overwolf + Dota 2 runtime на Windows: ещё не проверен.

## Безопасность
Нет чтения памяти игры, DLL injection, обхода античита, автоматизации управления героем или попыток получить скрытые пики. GEP payload не сохраняются на диск.
