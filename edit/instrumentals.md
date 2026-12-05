# Музыкальные версии ролика

У каждого монтажа свой стереомикс из инструментальной записи и записанных шумовых акцентов. Закодированные дорожки подходят для замены аудио с сохранением всех видеокадров.

| Монтаж | Файл | Длительность и число отсчётов на канал | Интегральная громкость | Истинный пик |
| --- | --- | --- | --- | --- |
| Вертикальный Reels | [reel-instrumental.flac](assets/audio/reel-instrumental.flac) | 47,833333 с · 2 296 000 | −16,1 LUFS | −1,6 dBTP |
| Горизонтальный YouTube | [youtube-instrumental.flac](assets/audio/youtube-instrumental.flac) | 42,200000 с · 2 025 600 | −14,7 LUFS | −2,7 dBTP |

## Записи и атрибуция

- **Reels.** *The Complex* — Kevin MacLeod (incompetech.com), лицензия Creative Commons Attribution 4.0. Для ролика взято начало композиции, изменены уровни и добавлено затухание. Местный исходник содержит первые 49 секунд оригинального MP3, сохранённые без повторного сжатия. При публикации Reels укажите название, автора, ссылку на лицензию и изменения. [Страница записи и атрибуция автора](https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1300025) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [Музыкальный фрагмент](assets/audio/music-sources/the-complex-opening.mp3)
- **YouTube.** *Unsolved Investigation* — isaiah658. Автор опубликовал инструментальную пьесу в 2018 году под CC0 и указал инструменты записи — LMMS и ZynAddSubFX. Полный 48-секундный авторский WAV сохранён в FLAC без потерь, с исходными 44,1 кГц, 16 бит, стерео. Для ролика взяты первые 42,2 секунды, частота приведена к 48 кГц, настроены уровни и затухание. SHA-256 скачанного WAV — `47c7db1ed04ba0e4ea62d2543aca3f961694bc0feca1b79126bef3f691371042`. [Публикация и лицензия автора](https://opengameart.org/content/unsolved-investigation) · [Оригинальный WAV](https://opengameart.org/sites/default/files/Unsolved-Investigation-isaiah658.wav) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) · [Исходный трек в FLAC](assets/audio/music-sources/unsolved-investigation.flac)
- **Шумовые акценты.** Записи затвора камеры от roachpowder, двух взмахов от qubodup и падения книги от LightDJ опубликованы под CC0. В обоих миксах применяется общая смонтированная дорожка с привязкой к склейкам. [Дорожка эффектов](assets/audio/fx.flac) · [Camera Shutter](https://freesound.org/people/roachpowder/sounds/170229/) · [Whoosh](https://freesound.org/people/qubodup/sounds/60013/) · [Whoosh 24](https://freesound.org/people/qubodup/sounds/60011/) · [Book Dropping 1](https://freesound.org/people/LightDJ/sounds/267481/)

## Пересборка звука

Из корня репозитория запустите команду ниже. Нужны Python 3 и FFmpeg. Исходные записи лежат в `edit/assets/audio/music-sources/`, монтаж эффектов — в `edit/assets/audio/fx.flac`.

```sh
python edit/mix_instrumentals.py
```

Скрипт поднимает эффекты на 5 дБ. Громкие акценты слегка приглушают музыку с атакой 6 мс и восстановлением 100 мс. В Reels музыка затихает за последние 0,7 с, в YouTube — за 0,8 с. Эффекты в горизонтальной версии заканчиваются в 42,14 с. Мастер записывается в 24-битный стерео FLAC, 48 кГц. [Полная цепочка FFmpeg](mix_instrumentals.py)

Для подстановки в готовый вертикальный MP4 используйте команды ниже. Во второй команде `youtube.mp4` — готовый горизонтальный монтаж на 42,2 секунды. Видеопоток в обоих случаях копируется, звук кодируется в AAC.

```sh
ffmpeg -i huang.mp4 -i edit/assets/audio/reel-instrumental.flac -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 256k -movflags +faststart huang-instrumental.mp4
ffmpeg -i youtube.mp4 -i edit/assets/audio/youtube-instrumental.flac -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 256k -movflags +faststart youtube-instrumental.mp4
```

Когда готовы оба смонтированных мастер-файла, `python edit/export_music_versions.py` создаёт два MP4 с суффиксом `-music`. Видеопотоки копируются побайтно.
