# Диктор, музыкальная версия и источники

Выпуск длится восемь минут. Русский сценарий разделён на восемь глав, каждая реплика записывается отдельным файлом. У слов есть таймкоды относительно начала готового фильма. Для субтитров, карточек и двух звуковых версий применяется общий таймлайн. [Сценарий](script.json) · [Таймлайн](timeline.json) · [Слова](words.json) · [Субтитры](russian.srt)

## Научные источники по главам

| Главы | Что проверялось | Источник |
| --- | --- | --- |
| 1, 8 | Остановка научных наблюдений в январе 2025 года. Срок получения данных для четвёртого выпуска и полная длительность наблюдений. | [Завершение обзора](https://www.esa.int/Science_Exploration/Space_Science/Gaia/Last_starlight_for_ground-breaking_Gaia) · [Официальное сообщение ESA от 2 декабря 2026 года](https://www.esa.int/articles/about-us/directorates/science/gaia/gaia-unveils-two-billion-star-map-of-our-galaxy-and-beyond) |
| 2 | Два поля зрения, общий детектор, повторные прохождения и калибровка. | [Сканирование Gaia](https://www.cosmos.esa.int/web/gaia/scanning-law) · [Научные инструменты](https://www.esa.int/Science_Exploration/Space_Science/Gaia/Science_instruments) · [Обработка астрометрии](https://gea.esac.esa.int/archive/documentation/GDR4/) |
| 3, 4 | Годовой параллакс, собственное движение и неопределённости измерений. | [ESA, описание приборов](https://www.esa.int/Science_Exploration/Space_Science/Gaia/Science_instruments) · [Решение Gaia DR4 по астрометрии](https://arxiv.org/abs/2612.03167) |
| 5, 6 | Лучевые скорости, фотометрия и спектры. Около 2 млрд источников в основной таблице, у 85 млн есть надёжная лучевая скорость. В обработку вошли 2,8 млрд источников. | [Документация четвёртого выпуска, раздел Introduction](https://gea.esac.esa.int/archive/documentation/GDR4/) · [Страница выпуска](https://www.cosmos.esa.int/web/gaia/data-release-4) |
| 7, 8 | Двадцать три новые спящие чёрные дыры, астрометрический метод, затмения, транзитный поиск кандидатов в экзопланеты, перспективы полного срока миссии. | [Объявление ESA, примечание об обнаружении чёрных дыр](https://www.esa.int/articles/about-us/directorates/science/gaia/gaia-unveils-two-billion-star-map-of-our-galaxy-and-beyond) · [Документация каталога](https://gea.esac.esa.int/archive/documentation/GDR4/) |

## Звук

- Диктор синтезирован локально в Mat-TTS v2 с мужским студийным голосом 7007. Для привязки слов использована русская модель wav2vec2. [Mat-TTS и условия OpenRAIL](https://huggingface.co/matreek/mat-tts-v2) · [Выравнивание](https://huggingface.co/onnx-community/wav2vec2-large-xlsr-53-russian-ONNX)
- В речевой версии звучат записи взмахов бамбука **qubodup**, затвора камеры **roachpowder** и падения книги **LightDJ**. Короткие фрагменты подрезаны, отфильтрованы и сведены под смены глав. Все четыре записи распространяются под CC0. [Whoosh](https://freesound.org/people/qubodup/sounds/60013/) · [Whoosh 24](https://freesound.org/people/qubodup/sounds/60011/) · [Camera Shutter](https://freesound.org/people/roachpowder/sounds/170229/) · [Book Dropping 1](https://freesound.org/people/LightDJ/sounds/267481/)
- В инструментальной версии звучат три авторские записи с CC0. *Steller Dreams* написал Synth-thetic, *Calm Track* — pmiller, *Unsolved Investigation* — isaiah658. Фрагменты подрезаны и соединены плавными переходами, громкость выровнена. [Steller Dreams](https://opengameart.org/content/steller-dreams) · [Calm Track](https://opengameart.org/content/calm-track) · [Unsolved Investigation](https://opengameart.org/content/unsolved-investigation) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)

## Пересборка звука

Команды рассчитаны на Python 3.12 и FFmpeg. Веса нужны для первых двух этапов работы с голосом. [Переносимая установка моделей](../../engine/VOICE.md) · [Музыкальные переходы и записанные эффекты](audio-plan.json)

```sh
python -m pip install -r engine/requirements-voice.txt
python next/narration.py synth next/gaia/script.json build/gaia/raw
python next/narration.py fit build/gaia/raw/manifest.json build/gaia/timed --chapter-ends 5 10 15 20 25 30 35
python engine/align.py build/gaia/timed/manifest.json build/gaia/aligned.json
python next/narration.py join build/gaia/timed/clock.json build/gaia/aligned.json build/gaia/joined --script next/gaia/script.json
python next/documentary_mix.py next/gaia narrated --speech build/gaia/joined/speech.flac --timeline build/gaia/joined/timeline.json
python next/documentary_mix.py next/gaia music
```

Для монтажа из уже утверждённого голоса откройте [42 записи реплик](audio/voice/manifest.json), [их пословное выравнивание](audio/voice/aligned.json) и [границы реплик в отсчётах](audio/voice/clock.json). Пути в этих файлах считаются от каталога `audio/voice`. Для локальной пересборки этих дублей можно сразу начать с команды ниже, затем выполнить сведение `narrated` из предыдущего блока.

```sh
python next/narration.py join next/gaia/audio/voice/clock.json next/gaia/audio/voice/aligned.json build/gaia/joined --script next/gaia/script.json
```
