# Dota2 PRO Assistant

Исходный проект Dota2 PRO Assistant. Приложение собирается в Windows EXE и установщик через GitHub Actions.

## Загрузка исходников

В корне репозитория должен находиться архив `Dota2_PRO_Assistant_v0.9.zip`. Внутри архива ожидается папка `Dota2_PRO_Assistant` с `app.py`, `requirements.txt`, `assets/` и файлом установщика Inno Setup.

После добавления архива откройте вкладку **Actions**, выберите **Build Windows EXE and installer** и нажмите **Run workflow**. Готовые EXE-файлы появятся в артефактах успешного запуска; для релиза создайте тег вида `v0.9`.

> Сборка выполняется на Windows runner GitHub Actions. Сам EXE не хранится в репозитории до успешной сборки.
