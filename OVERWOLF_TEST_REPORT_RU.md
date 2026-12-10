# Отчёт проверки Overwolf prototype 0.1.1

Дата: 10.12.2026  
Ветка: `prototype/overwolf-integration`

## Исправлено после проверки

1. Обработчик `setRequiredFeatures` проверял несуществующее для Native поле `status`. Исправлено на документированный контракт `success`, `error`, `supportedFeatures`.
2. Вызов `overwolf.games.getGameInfo` не передавал обязательный `gameClassId`. Исправлено на `getGameInfo(7314, callback)`.
3. Обнаружение Dota 2 теперь использует `classId` и документированный fallback `Math.floor(id / 10)`.
4. Начальное состояние игры запрашивается через актуальный `getRunningGameInfo2`, с fallback на устаревший `getRunningGameInfo`.
5. Проверка GSI читает `gameInfo.GameInfo.ProcessCommandLine` и выполняется с правильным аргументом class ID.
6. В manifest исправлены имена координат `start_position.top/left` (lowercase).
7. Минимальная версия Overwolf поднята до 0.170.0; описание и структура манифеста сверены с актуальной документацией.

## Автоматические проверки, выполненные в изолированной среде

- JavaScript синтаксически разбирается.
- manifest.json корректно разбирается как JSON.
- Dota 2 game ID 7314 присутствует в `game_targeting` и `game_events`.
- Проверены координаты окна в формате manifest.
- Mock Overwolf runtime подтвердил сценарий обнаружения Dota 2.
- Проверен вызов `getGameInfo(7314, callback)`.
- Проверено обнаружение `-gamestateintegration`.
- Проверена обработка успешного `setRequiredFeatures({success:true,...})`.
- Проверен callback входящего игрового события и обновление журнала.
- Проверено наличие основных HTML/CSS/JS/manifest файлов.

Результат: статические проверки и имитационный интеграционный тест пройдены.

## Что не проверено и требует запуска пользователем на Windows

- Загрузка unpacked app в Overwolf Developer Environment.
- Фактическое обнаружение установленной Dota 2 клиентом Overwolf.
- Реальная регистрация GEP provider и доступность каждого feature.
- Реальные payloads lobby / hero selection / active match.
- Показ оверлея поверх Dota 2, в том числе exclusive fullscreen.
- Производительность и отсутствие конфликтов с другими оверлеями.

## Важные ограничения прототипа

Это диагностическое desktop окно, а не законченный in-game overlay. Пока нет настоящих overlay-окон, глобальных горячих клавиш, hero draft UI или аналитических модулей. Наличие GEP feature в документации не гарантирует, что событие доступно в каждом игровом состоянии; приложение журналирует фактический ответ provider.

## Инструкция для первого ручного теста

1. Скачать ZIP ветки `prototype/overwolf-integration` из GitHub и распаковать.
2. В Overwolf Developer Tools загрузить как unpacked app папку `overwolf-prototype`, в которой лежит `manifest.json`.
3. В Steam → Dota 2 → Properties → Launch Options добавить `-gamestateintegration`.
4. Запустить приложение-прототип в Overwolf, затем Dota 2.
5. Проверить индикаторы API / Dota 2 / GSI / Event Stream.
6. Открыть лобби или матч и посмотреть, появляются ли новые записи в журнале.

Если событие не появляется, не делать вывод, что оно отсутствует навсегда: сохранить ошибку/лог Overwolf и сверить статус Dota 2 GEP provider. Не публиковать и не использовать как production build до отдельного runtime теста.
