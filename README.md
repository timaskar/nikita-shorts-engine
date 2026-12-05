# @nikita.shorts · видео и монтажный проект

**[Открыть все выпуски и скачать файлы](https://github.com/timaskar/nikita-shorts-engine/releases/latest)**

[Скачать все восемь роликов и движок одним архивом](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/all-eight-videos-and-engine.tar.zst) · [Скачать все шесть версий про Хуанга с полными дублями Никиты одним ZIP](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/huang-complete-collection.zip)

Для общего TAR.ZST с расширенным окном Zstandard подходят две команды. Выполните `zstd --long=30 -d all-eight-videos-and-engine.tar.zst`, затем `tar -xf all-eight-videos-and-engine.tar`. Обычные ZIP открываются стандартным архиватором. В него включены исходные фрагменты обоих дублей Никиты с запасом до и после монтажа. Их полные записи с камеры также включены в ZIP коллекции Хуанга.

| Выпуск | Русская озвучка | Музыка без диктора | Проект и исходники |
| --- | --- | --- | --- |
| Дженсен Хуанг · YouTube 4K · 8:00 | [Скачать MP4](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/huang-8min-4k.mp4) | [Скачать MP4](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/huang-8min-4k-instrumental.mp4) | [Полный ZIP](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/huang-8min-complete.zip) |
| «Гайя» · YouTube 4K · 8:00 | [Скачать MP4](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/gaia-8min-4k.mp4) | [Скачать MP4](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/gaia-8min-4k-instrumental.mp4) | [Полный ZIP](https://github.com/timaskar/nikita-shorts-engine/releases/download/v3.0/gaia-8min-complete.zip) |
| Пять юристов Хуанга · короткие версии | [Reels](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-v2.mp4) · [YouTube](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-youtube.mp4) | [Reels](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-v2-music.mp4) · [YouTube](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-youtube-music.mp4) | [Полный ZIP](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-complete.zip) |

В длинном выпуске о Хуанге кадр присяги сопоставлен со стенограммой. Затем фильм проходит через историю NVIDIA, две видеокарты в Торонто и апрельский отчёт об экспортных ограничениях. В папках выпусков лежат монтаж, русские субтитры, пословные таймкоды и ссылки на первоисточники. В каждом полном ZIP есть готовые ролики и исходные материалы для автономной сборки. [Сборка длинных выпусков](next/README.md) · [Подлинные документы Хуанга](next/huang/documents/README.md) · [Промпты](prompts/)

## Движок короткого выпуска

Локальный монтажный движок для вертикальных роликов на русском языке. На входе — сценарий, видео автора и проект в JSON. На выходе — MP4 в 1080 × 1920 при 30 кадрах в секунду, с русской озвучкой, титрами по словам и финальным призывом. В комплекте есть короткий редактируемый пример, вертикальный монтаж и горизонтальная версия 4K о Дженсене Хуанге и пяти юристах.

**[Скачать весь комплект одним ZIP](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-complete.zip)**

Внутри четыре готовых MP4, исходные видео, отдельные реплики диктора, музыкальные записи и шумовые эффекты, монтажный код, пословные таймкоды, промпты, логотип, готовая подпись и пример нового проекта. Распакуйте ZIP и откройте нужный MP4 в корне. Для точной пересборки этих выпусков все подготовленные материалы лежат в `edit/assets/`. Веса для синтеза нового голоса и автоматического выравнивания скачиваются при первом запуске соответствующих команд.

| Формат | С озвучкой | С музыкой, без диктора |
| --- | --- | --- |
| Instagram Reels · 1080 × 1920 · 47,83 с | [Скачать Reels](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-v2.mp4) | [Скачать музыкальный Reels](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-v2-music.mp4) |
| YouTube 4K · 3840 × 2160 · 42,20 с | [Скачать YouTube](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-youtube.mp4) | [Скачать музыкальный YouTube](https://github.com/timaskar/nikita-shorts-engine/releases/download/v2.0/nikita-shorts-huang-ru-youtube-music.mp4) |

В Reels есть два живых плана Никиты и финальный призыв. Горизонтальные версии заканчиваются на Хуанге. В горизонтальном монтаже с диктором слышны только голос и записанные эффекты. Для музыкального YouTube выбран инструментальный трек *Unsolved Investigation* автора isaiah658 с лицензией CC0. [Источники музыки и сборка музыкальных версий](edit/instrumentals.md) · [Подпись для Instagram](edit/instagram-caption.txt)

## Собрать пример

Понадобятся Git, Python 3.12 и FFmpeg с `ffprobe`, кодировщиками `libx264` и `aac`. В macOS или Linux выполните команды ниже. В Windows окружение можно активировать командой `.venv\Scripts\Activate.ps1` в PowerShell.

```sh
git clone https://github.com/timaskar/nikita-shorts-engine.git
cd nikita-shorts-engine
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r edit/requirements.txt
python engine/render_reel.py examples/new-reel/project.json example.mp4
```

`example.mp4` длится 5,6 секунды. Откройте монтажный JSON, чтобы поменять кадры, текст или моменты склеек. [Пример проекта](examples/new-reel/project.json) · [Формат проекта и типы сцен](engine/PROJECT.md)

Чтобы пересобрать полный выпуск с готовой звуковой дорожкой, запустите команду из того же каталога.

```sh
python edit/render.py
python edit/render_youtube.py
python edit/export_music_versions.py
```

В этих сборках используются приложенные видео и аудио. Для широкой версии подготовлены 4K-слои, полные фотографические портреты и восстановленный указатель. [Подготовка 4K](edit/UPSCALE.md) Веса моделей нужны при записи нового голоса. [Субтитры выпуска](edit/russian.srt) · [Пословные таймкоды](edit/words.json) · [Речь, музыка, эффекты и микс](edit/assets/audio)

## Сделать свой выпуск

1. Заполните бриф и пройдите четыре шаблона от сценария до проверки готового MP4. [Промпты](prompts/README.md) · [Пример брифа](prompts/example-brief.json)
2. Подготовьте реплики, запишите голос или синтезируйте его локально. Выравнивание привяжет экранные слова к голосу. [Озвучка и выравнивание](engine/VOICE.md) · [Сценарий выпуска с произношением](examples/huang/script.json)
3. Расставьте сцены и паузы, укажите файлы истории и автора. Для раздельных звуковых дорожек настройте микс, затем запустите рендер. [Схема монтажа и команды](engine/PROJECT.md)

## Авторы и материалы примера

- Кадры слушаний происходят из заседания банковского комитета Сената США 3 декабря 2026 года. В карточке записи на Wikimedia Commons указан статус общественного достояния в США. [Страница слушаний](https://www.banking.senate.gov/hearings/protecting-americas-ai-advantage-oversight-of-us-export-controls) · [Запись на Commons](https://commons.wikimedia.org/wiki/File:Protecting_America%E2%80%99s_AI_Advantage-_Oversight_of_U.S._Export_Controls_%283_Dec_2026_senate_hearing%29.webm)
- Референс монтажа и портретных перебивок — ролик Counsel Growth. Съёмки автора в двух планах финала предоставил Никита. [Оригинальный Reel](https://www.instagram.com/reel/DgkPap-uXgN/) · [Страница Никиты](https://www.instagram.com/nikita.shorts/)
- Музыка — **The Complex**, Kevin MacLeod (incompetech.com). Для монтажа композиция укорочена, уровень под голосом снижен. При использовании этой музыки укажите автора, название, лицензию и свои изменения. [Страница композиции](https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1300025) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Звуки — затвор камеры **roachpowder**, два взмаха **qubodup** и падение книги **LightDJ**. Фрагменты подрезаны и привязаны к монтажным акцентам. [Camera Shutter](https://freesound.org/people/roachpowder/sounds/170229/) · [Whoosh](https://freesound.org/people/qubodup/sounds/60013/) · [Whoosh 24](https://freesound.org/people/qubodup/sounds/60011/) · [Book Dropping 1](https://freesound.org/people/LightDJ/sounds/267481/) · [CC0](https://creativecommons.org/publicdomain/zero/1.0/)
- Шрифт титров — Montserrat. Русская речь примера создана локально с помощью Mat-TTS v2, мужской студийный голос, seed 7007. [Лицензия шрифта](edit/assets/fonts/OFL-Montserrat.txt) · [Модель озвучки и её условия](https://huggingface.co/matreek/mat-tts-v2) · [Модель выравнивания](https://huggingface.co/onnx-community/wav2vec2-large-xlsr-53-russian-ONNX)
