#!/usr/bin/env python3
"""
Скрипт для создания SRT субтитров из MP4 видео с русской песней
и сверки распознанного текста с оригинальным текстом.
"""

import argparse
import os
import sys
import subprocess
import re
from pathlib import Path
from typing import List, Tuple, Dict
import difflib


def extract_audio(video_path: str, audio_output: str) -> bool:
    """
    Извлекает аудио из MP4 файла в WAV формат используя ffmpeg.
    
    Args:
        video_path: Путь к входному MP4 файлу
        audio_output: Путь для сохранения аудио файла
        
    Returns:
        True если успешно, False в противном случае
    """
    try:
        cmd = [
            'ffmpeg',
            '-i', video_path,
            '-vn',  # без видео
            '-acodec', 'pcm_s16le',  # PCM 16-bit
            '-ar', '16000',  # sample rate для Whisper (оптимально для русской речи)
            '-ac', '1',  # моно
            '-af', 'highpass=f=80,lowpass=f=8000',  # Фильтр для улучшения качества
            '-y',  # перезаписать выходной файл
            audio_output
        ]
        
        print(f"Извлечение аудио из {video_path}...")
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True
        )
        print(f"Аудио извлечено: {audio_output}")
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"Ошибка при извлечении аудио: {e.stderr}", file=sys.stderr)
        return False
    except FileNotFoundError:
        print("Ошибка: ffmpeg не найден. Установите ffmpeg.", file=sys.stderr)
        return False


def transcribe_audio(audio_path: str, language: str = 'ru', model_size: str = 'base', 
                     initial_prompt: str = None, beam_size: int = 5, best_of: int = 5,
                     temperature: float = 0.0, condition_on_previous_text: bool = True,
                     word_timestamps: bool = True, no_speech_threshold: float = 0.6) -> List[Dict]:
    """
    Распознает речь в аудио файле используя Whisper.
    
    Args:
        audio_path: Путь к аудио файлу
        language: Язык для распознавания ('ru' для русского)
        model_size: Размер модели ('tiny', 'base', 'small', 'medium', 'large')
        initial_prompt: Начальный промпт с текстом для лучшего контекста
        beam_size: Размер луча для beam search (больше = точнее, медленнее)
        best_of: Количество вариантов для выбора лучшего
        temperature: Температура для sampling (0.0 = детерминированный, только beam search)
        condition_on_previous_text: Учитывать предыдущий контекст
        word_timestamps: Получать временные метки для каждого слова
        no_speech_threshold: Порог для определения отсутствия речи (0.0-1.0)
                            Меньше значение = больше сегментов (лучше для быстрой речи)
        
    Returns:
        Список словарей с информацией о сегментах:
        [{'start': float, 'end': float, 'text': str, 'words': [...]}, ...]
    """
    try:
        import whisper
        
        print(f"Загрузка модели Whisper ({model_size})...")
        # Модели: tiny (быстрая, менее точно), base (баланс), medium/large (точнее, медленнее)
        model = whisper.load_model(model_size)
        
        # Параметры для улучшения точности
        transcribe_options = {
            'language': language,
            'task': 'transcribe',
            'beam_size': beam_size,
            'best_of': best_of,
            'temperature': temperature if temperature > 0 else (0.0, 0.2, 0.4, 0.6, 0.8, 1.0),
            'condition_on_previous_text': condition_on_previous_text,
            'word_timestamps': word_timestamps,  # Временные метки для каждого слова
            'no_speech_threshold': no_speech_threshold,  # Порог для сегментации
            'fp16': False,  # Используем fp32 для большей точности (медленнее, но точнее)
        }
        
        # Добавляем initial_prompt если предоставлен
        if initial_prompt:
            transcribe_options['initial_prompt'] = initial_prompt
            print(f"Используется initial_prompt (первые {len(initial_prompt)} символов)...")
        
        print(f"Распознавание речи в {audio_path}...")
        print(f"Параметры: beam_size={beam_size}, best_of={best_of}, word_timestamps={word_timestamps}, no_speech_threshold={no_speech_threshold}, fp16=False")
        result = model.transcribe(audio_path, **transcribe_options)
        
        segments = result['segments']
        
        # Очищаем текст каждого сегмента
        for segment in segments:
            segment['text'] = clean_recognized_text(segment['text']).strip()
        
        print(f"Распознано {len(segments)} сегментов")
        
        return segments
        
    except ImportError:
        print("Ошибка: openai-whisper не установлен. Установите: pip install openai-whisper", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Ошибка при распознавании речи: {e}", file=sys.stderr)
        sys.exit(1)


def normalize_text(text: str) -> str:
    """
    Нормализует текст для сравнения: убирает пунктуацию, приводит к нижнему регистру.
    
    Args:
        text: Исходный текст
        
    Returns:
        Нормализованный текст
    """
    # Приводим к нижнему регистру
    text = text.lower()
    # Убираем лишние пробелы и переносы строк
    text = ' '.join(text.split())
    # Убираем пунктуацию для лучшего сравнения
    text = re.sub(r'[^\w\s]', ' ', text)
    # Убираем множественные пробелы
    text = ' '.join(text.split())
    return text.strip()


def filter_duplicate_segments(segments: List[Dict]) -> List[Dict]:
    """
    Фильтрует дублирующиеся сегменты с одинаковым временем окончания.
    
    Если два последовательных сегмента имеют одинаковое время окончания (end),
    и вторая часть короче по длительности первой, то вторая часть удаляется.
    
    Args:
        segments: Список сегментов с 'start', 'end', 'text'
        
    Returns:
        Отфильтрованный список сегментов без дубликатов
    """
    if len(segments) < 2:
        return segments
    
    filtered = []
    i = 0
    
    while i < len(segments):
        current = segments[i]
        
        # Если это не последний элемент, проверяем следующий
        if i < len(segments) - 1:
            next_seg = segments[i + 1]
            
            # Проверяем условие: одинаковое время окончания (с допуском 1мс)
            if abs(current['end'] - next_seg['end']) < 0.001:
                # Вычисляем длительности
                current_duration = current['end'] - current['start']
                next_duration = next_seg['end'] - next_seg['start']
                
                # Если вторая часть короче по длительности, пропускаем её
                if next_duration < current_duration:
                    # Добавляем current, пропускаем next_seg
                    filtered.append(current)
                    # Пропускаем next_seg (увеличиваем i на 2, чтобы пропустить next_seg)
                    i += 2
                    continue
        
        # Если не попало под условия фильтрации, добавляем сегмент
        filtered.append(current)
        i += 1
    
    removed_count = len(segments) - len(filtered)
    if removed_count > 0:
        print(f"Удалено {removed_count} дублирующихся сегментов")
    
    return filtered


def create_srt_file(segments: List[Dict], output_path: str):
    """
    Создает SRT файл из сегментов с временными метками.
    
    Args:
        segments: Список сегментов с 'start', 'end', 'text'
        output_path: Путь для сохранения SRT файла
    """
    subtitle_num = 1
    with open(output_path, 'w', encoding='utf-8') as f:
        for segment in segments:
            start_time = format_timestamp(segment['start'])
            end_time = format_timestamp(segment['end'])
            text = segment['text'].strip()
            
            # Пропускаем сегменты со служебной информацией
            if filter_service_text(text).strip() == '':
                continue
            
            # Фильтруем служебный текст из содержимого
            text = filter_service_text(text).strip()
            if not text:
                continue
            
            f.write(f"{subtitle_num}\n")
            f.write(f"{start_time} --> {end_time}\n")
            f.write(f"{text}\n\n")
            subtitle_num += 1
    
    print(f"SRT файл создан: {output_path}")


def format_timestamp(seconds: float) -> str:
    """
    Форматирует секунды в формат SRT (HH:MM:SS,mmm).
    
    Args:
        seconds: Время в секундах
        
    Returns:
        Отформатированная строка времени
    """
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def read_lyrics(lyrics_path: str) -> str:
    """
    Читает текст песни из файла.
    
    Args:
        lyrics_path: Путь к TXT файлу с текстом
        
    Returns:
        Содержимое файла
    """
    try:
        with open(lyrics_path, 'r', encoding='utf-8') as f:
            return f.read()
    except FileNotFoundError:
        print(f"Ошибка: файл {lyrics_path} не найден", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Ошибка при чтении файла: {e}", file=sys.stderr)
        sys.exit(1)


def filter_service_text(text: str) -> str:
    """
    Удаляет служебные фразы типа "Редактор субтитров", "Корректор" и т.д.
    
    Args:
        text: Исходный текст
        
    Returns:
        Текст без служебных фраз
    """
    # Паттерны для удаления служебной информации
    patterns = [
        r'редактор\s+субтитров[^\n]*',
        r'корректор[^\n]*',
        r'редактор[^\n]*',
    ]
    
    for pattern in patterns:
        text = re.sub(pattern, '', text, flags=re.IGNORECASE)
    
    return text


def clean_recognized_text(text: str) -> str:
    """
    Очищает распознанный текст от мусора: иероглифов, латиницы в неправильных местах и т.д.
    
    Args:
        text: Распознанный текст
        
    Returns:
        Очищенный текст
    """
    # Удаляем одиночные символы не из кириллицы/латиницы
    # Удаляем строки с китайскими/японскими иероглифами (если они не в контексте русского текста)
    lines = text.split('\n')
    cleaned_lines = []
    
    for line in lines:
        # Пропускаем строки, состоящие только из не-кириллических символов (кроме знаков препинания и пробелов)
        cyrillic_count = len(re.findall(r'[а-яёА-ЯЁ]', line))
        total_letters = len(re.findall(r'[а-яёА-ЯЁa-zA-Z]', line))
        
        # Если в строке нет кириллицы, но есть другие символы - вероятно мусор
        if total_letters > 0 and cyrillic_count == 0 and len(line.strip()) < 20:
            # Пропускаем короткие строки без кириллицы (вероятно мусор)
            continue
        
        # Удаляем изолированные латинские слова, если они не "O-o-o" (вокализация)
        if re.match(r'^[a-zA-Z\s]+$', line) and 'o-o' not in line.lower():
            if len(line.strip()) < 15:  # Короткие латинские строки - вероятно мусор
                continue
        
        cleaned_lines.append(line)
    
    return '\n'.join(cleaned_lines)


def post_process_with_original(segments: List[Dict], original_text: str) -> List[Dict]:
    """
    Постобработка распознанных сегментов с использованием оригинального текста.
    Использует fuzzy matching для точного сопоставления и замены текста на оригинал.
    
    Args:
        segments: Список распознанных сегментов
        original_text: Оригинальный текст песни
        
    Returns:
        Улучшенный список сегментов
    """
    # Нормализуем оригинальный текст для сравнения
    original_lines = [line.strip() for line in original_text.split('\n') if line.strip()]
    original_normalized = [normalize_text(line) for line in original_lines]
    
    improved_segments = []
    
    # Проходим по оригинальному тексту и пытаемся сопоставить с распознанным
    original_idx = 0
    segment_idx = 0
    
    while original_idx < len(original_normalized) and segment_idx < len(segments):
        original_line = original_normalized[original_idx]
        original_words = original_line.split()
        
        if not original_words:
            original_idx += 1
            continue
        
        # Используем fuzzy matching для поиска лучшего совпадения
        best_match_score = 0.0
        best_match_segment_idx = segment_idx
        best_match_method = None  # 'full', 'partial', 'start'
        
        # Адаптивное окно поиска: расширяем при низком качестве совпадений
        search_window = 10  # Начинаем с 10 сегментов вперед
        max_window = min(20, len(segments) - segment_idx)  # Максимум 20 или до конца
        
        # Ищем лучшее совпадение среди оставшихся сегментов
        for i in range(segment_idx, min(segment_idx + search_window, len(segments))):
            seg_text = normalize_text(segments[i]['text'])
            seg_words = seg_text.split()
            
            if not seg_words:
                continue
            
            # 1. Полное сравнение через SequenceMatcher (лучший метод)
            matcher_full = difflib.SequenceMatcher(None, original_words, seg_words)
            full_ratio = matcher_full.ratio()
            
            # 2. Проверка совпадения в начале (для быстрого поиска)
            start_match = 0
            min_len = min(len(original_words), len(seg_words))
            if min_len > 0:
                for j in range(min_len):
                    if j < len(seg_words) and seg_words[j] == original_words[j]:
                        start_match += 1
                start_ratio = start_match / len(original_words)
            else:
                start_ratio = 0.0
            
            # 3. Проверка частичного совпадения (substring matching)
            # Ищем оригинальные слова внутри распознанного текста
            original_text_lower = ' '.join(original_words).lower()
            seg_text_lower = ' '.join(seg_words).lower()
            
            # Если оригинальный текст содержится в распознанном (или наоборот)
            if original_text_lower in seg_text_lower or seg_text_lower in original_text_lower:
                partial_ratio = min(len(original_words), len(seg_words)) / max(len(original_words), len(seg_words))
            else:
                # Ищем общие слова
                common_words = set(original_words) & set(seg_words)
                if len(original_words) > 0:
                    partial_ratio = len(common_words) / len(original_words)
                else:
                    partial_ratio = 0.0
            
            # Выбираем лучший метод оценки
            best_score_for_seg = max(full_ratio, start_ratio * 0.8, partial_ratio * 0.7)
            
            if best_score_for_seg > best_match_score:
                best_match_score = best_score_for_seg
                best_match_segment_idx = i
                
                # Определяем метод совпадения для логики
                if full_ratio >= 0.7:
                    best_match_method = 'full'
                elif start_ratio >= 0.5:
                    best_match_method = 'start'
                elif partial_ratio >= 0.5:
                    best_match_method = 'partial'
        
        # Если нашли хорошее совпадение (порог повышен до 55% для лучшей точности)
        if best_match_score >= 0.55:
            seg = segments[best_match_segment_idx].copy()
            
            # Используем оригинальный текст если совпадение хорошее
            normalized_seg = normalize_text(seg['text'])
            seg_normalized_words = normalized_seg.split()
            orig_normalized_words = original_normalized[original_idx].split()
            
            # Проверяем финальную схожесть через SequenceMatcher
            final_similarity = difflib.SequenceMatcher(None, seg_normalized_words, orig_normalized_words).ratio()
            
            # Заменяем на оригинал если:
            # 1. Совпадение достаточно хорошее (>= 70%) ИЛИ
            # 2. Оригинал длиннее и схожесть >= 60% (оригинал может быть полнее)
            should_replace = (
                final_similarity >= 0.70 or
                (final_similarity >= 0.60 and len(orig_normalized_words) >= len(seg_normalized_words) * 0.9)
            )
            
            if should_replace:
                # Используем оригинальный текст, но сохраняем временные метки
                seg['text'] = original_lines[original_idx]
                seg['improved'] = True
            
            improved_segments.append(seg)
            segment_idx = best_match_segment_idx + 1
        else:
            # Не нашли совпадение - создаем новый сегмент из оригинала
            # Используем временные метки последнего сегмента с небольшим смещением
            if improved_segments:
                last_seg = improved_segments[-1]
                start_time = last_seg['end']
                # Оцениваем длительность на основе количества слов (примерно 0.5 сек на слово)
                word_count = len(original_words)
                duration = max(2.0, word_count * 0.5)
                end_time = start_time + duration
            elif segments:
                start_time = segments[segment_idx]['start']
                word_count = len(original_words)
                duration = max(2.0, word_count * 0.5)
                end_time = start_time + duration
            else:
                start_time = 0.0
                word_count = len(original_words)
                duration = max(2.0, word_count * 0.5)
                end_time = start_time + duration
            
            new_seg = {
                'start': start_time,
                'end': end_time,
                'text': original_lines[original_idx],
                'added_from_original': True
            }
            improved_segments.append(new_seg)
        
        original_idx += 1
    
    # Добавляем оставшиеся сегменты, которые не были сопоставлены
    while segment_idx < len(segments):
        improved_segments.append(segments[segment_idx].copy())
        segment_idx += 1
    
    return improved_segments


def compare_texts(recognized_text: str, original_text: str) -> Dict:
    """
    Сравнивает распознанный текст с оригиналом.
    
    Args:
        recognized_text: Текст, распознанный из аудио
        original_text: Оригинальный текст из файла
        
    Returns:
        Словарь с результатами сравнения
    """
    # Убираем служебные фразы из распознанного текста
    recognized_cleaned = filter_service_text(recognized_text)
    
    # Объединяем все сегменты распознанного текста
    recognized_full = ' '.join(recognized_cleaned.split())
    original_full = ' '.join(original_text.split())
    
    # Нормализуем для сравнения
    recognized_norm = normalize_text(recognized_full)
    original_norm = normalize_text(original_full)
    
    # Вычисляем схожесть по символам
    char_similarity = difflib.SequenceMatcher(None, recognized_norm, original_norm).ratio()
    
    # Вычисляем схожесть по словам
    recognized_words = recognized_norm.split()
    original_words = original_norm.split()
    word_similarity = difflib.SequenceMatcher(None, recognized_words, original_words).ratio()
    
    # Находим различия по словам (для вывода)
    diff_words = list(difflib.unified_diff(
        original_words,
        recognized_words,
        lineterm='',
        n=5
    ))
    
    # Находим совпадающие последовательности
    matcher = difflib.SequenceMatcher(None, recognized_words, original_words)
    matching_blocks = matcher.get_matching_blocks()
    
    return {
        'similarity': char_similarity,
        'similarity_percent': char_similarity * 100,
        'word_similarity': word_similarity,
        'word_similarity_percent': word_similarity * 100,
        'recognized_length': len(recognized_norm),
        'original_length': len(original_norm),
        'recognized_words_count': len(recognized_words),
        'original_words_count': len(original_words),
        'diff': diff_words[:50],  # Ограничиваем вывод
        'matching_blocks': len(matching_blocks),
        'recognized_sample': recognized_full[:200] + '...' if len(recognized_full) > 200 else recognized_full,
        'original_sample': original_full[:200] + '...' if len(original_full) > 200 else original_full,
    }


def main():
    parser = argparse.ArgumentParser(
        description='Создание SRT субтитров из MP4 видео с проверкой текста'
    )
    parser.add_argument('video', help='Путь к MP4 файлу с видео')
    parser.add_argument('lyrics', help='Путь к TXT файлу с текстом песни')
    parser.add_argument('output', help='Путь для выходного SRT файла')
    parser.add_argument(
        '--keep-audio',
        action='store_true',
        help='Не удалять временный аудио файл после обработки'
    )
    parser.add_argument(
        '--model',
        default='base',
        choices=['tiny', 'base', 'small', 'medium', 'large'],
        help='Размер модели Whisper (default: base). Больше = точнее, но медленнее'
    )
    parser.add_argument(
        '--beam-size',
        type=int,
        default=5,
        help='Размер луча для beam search (default: 5). Больше = точнее, медленнее'
    )
    parser.add_argument(
        '--best-of',
        type=int,
        default=5,
        help='Количество вариантов для выбора лучшего (default: 5)'
    )
    parser.add_argument(
        '--use-prompt',
        action='store_true',
        help='Использовать начало текста как initial_prompt для улучшения точности (рекомендуется)'
    )
    parser.add_argument(
        '--no-speech-threshold',
        type=float,
        default=0.5,
        help='Порог для определения отсутствия речи (0.0-1.0, default: 0.5). Меньше = больше сегментов'
    )
    
    args = parser.parse_args()
    
    # Проверяем существование входных файлов
    if not os.path.exists(args.video):
        print(f"Ошибка: файл {args.video} не найден", file=sys.stderr)
        sys.exit(1)
    
    if not os.path.exists(args.lyrics):
        print(f"Ошибка: файл {args.lyrics} не найден", file=sys.stderr)
        sys.exit(1)
    
    # Временный файл для аудио
    audio_temp = Path(args.video).stem + '_temp.wav'
    
    # Читаем оригинальный текст заранее (нужен для initial_prompt)
    original_text = read_lyrics(args.lyrics)
    
    try:
        # Шаг 1: Извлечение аудио
        if not extract_audio(args.video, audio_temp):
            sys.exit(1)
        
        # Подготовка initial_prompt из первых строк текста (увеличено до 500 символов)
        initial_prompt = None
        if args.use_prompt:
            # Берем больше строк текста для лучшего контекста
            prompt_lines = original_text.split('\n')[:10]  # Первые 10 строк
            initial_prompt = ' '.join(prompt_lines).strip()[:500]  # Ограничиваем 500 символами
            print(f"Подготовлен initial_prompt из первых строк текста ({len(initial_prompt)} символов)...")
        
        # Шаг 2: Распознавание речи с улучшенными параметрами
        segments = transcribe_audio(
            audio_temp,
            language='ru',
            model_size=args.model,
            initial_prompt=initial_prompt,
            beam_size=args.beam_size,
            best_of=args.best_of,
            condition_on_previous_text=True,
            word_timestamps=True,
            no_speech_threshold=args.no_speech_threshold
        )
        
        # Шаг 2.5: Постобработка с использованием оригинального текста
        print("Постобработка с использованием оригинального текста...")
        segments = post_process_with_original(segments, original_text)
        improved_count = sum(1 for seg in segments if seg.get('improved') or seg.get('added_from_original'))
        if improved_count > 0:
            print(f"Улучшено {improved_count} сегментов на основе оригинального текста")
        
        # Шаг 2.6: Фильтрация дублирующихся сегментов
        print("Фильтрация дублирующихся сегментов...")
        segments = filter_duplicate_segments(segments)
        
        # Шаг 3: Создание SRT файла
        create_srt_file(segments, args.output)
        
        # Шаг 4: Сверка текстов
        recognized_text = ' '.join([seg['text'] for seg in segments])
        comparison = compare_texts(recognized_text, original_text)
        
        # Вывод результатов
        print("\n" + "="*70)
        print("РЕЗУЛЬТАТЫ СВЕРКИ")
        print("="*70)
        print(f"Схожесть по символам: {comparison['similarity_percent']:.2f}%")
        print(f"Схожесть по словам:   {comparison['word_similarity_percent']:.2f}%")
        print(f"\nОригинальный текст:")
        print(f"  - Длина: {comparison['original_length']} символов")
        print(f"  - Слов: {comparison['original_words_count']}")
        print(f"\nРаспознанный текст:")
        print(f"  - Длина: {comparison['recognized_length']} символов")
        print(f"  - Слов: {comparison['recognized_words_count']}")
        print(f"  - Совпадающих блоков: {comparison['matching_blocks']}")
        
        print(f"\nПример оригинального текста:")
        print(f"  {comparison['original_sample']}")
        print(f"\nПример распознанного текста:")
        print(f"  {comparison['recognized_sample']}")
        
        if comparison['diff'] and len(comparison['diff']) > 3:
            print(f"\nРазличия (первые 30 строк из {len(comparison['diff'])}):")
            for line in comparison['diff'][:30]:
                if line.startswith('@@'):
                    print(f"  {line}")
                elif line.startswith('-'):
                    print(f"  \033[91m{line}\033[0m")  # Красный цвет для удаленного
                elif line.startswith('+'):
                    print(f"  \033[92m{line}\033[0m")  # Зеленый цвет для добавленного
                elif not line.startswith('\\'):
                    print(f"  {line}")
        
        print("\n" + "="*70)
        if comparison['word_similarity_percent'] >= 85:
            print("✓ Тексты хорошо совпадают!")
        elif comparison['word_similarity_percent'] >= 60:
            print("⚠ Тексты частично совпадают, есть различия")
        else:
            print("✗ Тексты сильно отличаются, возможны проблемы с распознаванием")
        print("="*70)
        
    finally:
        # Удаляем временный аудио файл
        if not args.keep_audio and os.path.exists(audio_temp):
            os.remove(audio_temp)
            print(f"\nВременный файл {audio_temp} удален")


if __name__ == '__main__':
    main()

