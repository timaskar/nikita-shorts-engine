# «Гайя». Телескоп уже выключили. Откуда взялась новая карта?

Восемь минут о том, как из измерений телескопа получился каталог 2,8 миллиарда источников света. Основа выпуска — архивные съёмки телескопов и работы обсерваторий, реальные наблюдения и научные визуализации с указанием авторства. Поясняющие линии, даты и подписи добавлены в монтаже. [Новость Европейского космического агентства](https://www.esa.int/articles/about-us/directorates/science/gaia/gaia-unveils-two-billion-star-map-of-our-galaxy-and-beyond) · [Все материалы и загрузки](https://github.com/timaskar/nikita-shorts-engine/releases)

Готовые версии в распакованном архиве:

- `next/gaia/gaia-8min-4k.mp4` — русский голос, записанные эффекты и субтитры.
- `next/gaia/gaia-8min-4k-instrumental.mp4` — тот же видеоряд и музыкальная дорожка без диктора.

Формат обоих файлов — 3840 × 2160, 30 кадров в секунду, HEVC. Для пересборки из корня архива нужны Python 3.12, FFmpeg с libass и libx265, а также ffprobe.

```sh
python -m pip install -r edit/requirements.txt
python next/fetch_media.py gaia
python next/gaia/render.py --encoder software
```

Покадровый монтаж зафиксирован в [монтажном листе](picture-edl.json), включая исходники, точки входа, границы планов и время появления схем и чисел. Для сверки плана без кодирования выполните команду `python next/gaia/render.py --plan-only --work gaia-plan`.

Команда проверки медиа сверяет файлы по SHA-256. Если проект загружен только из Git, она также восстанавливает недостающие записи. Полная ведомость видеоизображений и их условий находится в `next/gaia/SOURCE.md`, информация о музыке и голосе — в `next/gaia/AUDIO.md`, предпосылки и назначение каждого графического слоя — в `next/gaia/FIGURES.md`. [Репозиторий](https://github.com/timaskar/nikita-shorts-engine)
