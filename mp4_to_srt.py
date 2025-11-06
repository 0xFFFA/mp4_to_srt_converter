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
import shutil
from pathlib import Path
from typing import List, Tuple, Dict
import difflib
import json
try:
    import requests
except ImportError:
    requests = None


def extract_vocals(audio_path: str, output_path: str = None) -> str:
    """
    Извлекает вокал из аудио файла используя Demucs.
    
    Args:
        audio_path: Путь к входному аудио файлу
        output_path: Путь для сохранения файла с вокалом (если None, создается автоматически)
        
    Returns:
        Путь к файлу с извлеченным вокалом, или None в случае ошибки
    """
    try:
        # Проверяем наличие demucs
        result = subprocess.run(
            ['demucs', '--help'],
            capture_output=True,
            text=True
        )
        if result.returncode != 0:
            raise FileNotFoundError("demucs не найден")
    except FileNotFoundError:
        print("Ошибка: demucs не найден. Установите: pip install demucs", file=sys.stderr)
        return None
    
    # Определяем путь для выходного файла
    if output_path is None:
        audio_stem = Path(audio_path).stem
        output_dir = Path(audio_path).parent
        output_path = str(output_dir / f"{audio_stem}_vocals.wav")
    
    print(f"Извлечение вокала из {audio_path} с помощью Demucs...")
    print("Это может занять некоторое время...")
    
    try:
        # Используем Demucs с моделью htdemucs (лучшее качество)
        # --two-stems=vocals извлекает только вокал
        cmd = [
            'demucs',
            '--two-stems=vocals',  # Извлекаем только вокал
            '--out', str(Path(output_path).parent),  # Директория для вывода
            audio_path
        ]
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False  # Не проверяем код возврата, т.к. может быть ошибка torchcodec, но файл создан
        )
        
        # Demucs создает структуру: separated/htdemucs/input_name/vocals.wav
        # Или может быть в htdemucs/input_name/vocals.wav (если --out не указан)
        # Нужно найти созданный файл
        audio_name = Path(audio_path).stem
        
        # Проверяем различные возможные пути
        possible_paths = [
            Path(output_path).parent / 'separated' / 'htdemucs' / audio_name / 'vocals.wav',
            Path(output_path).parent / 'htdemucs' / audio_name / 'vocals.wav',
            Path(audio_path).parent / 'separated' / 'htdemucs' / audio_name / 'vocals.wav',
            Path(audio_path).parent / 'htdemucs' / audio_name / 'vocals.wav',
            Path.cwd() / 'separated' / 'htdemucs' / audio_name / 'vocals.wav',
            Path.cwd() / 'htdemucs' / audio_name / 'vocals.wav',
        ]
        
        vocals_file = None
        for path in possible_paths:
            if path.exists():
                vocals_file = path
                break
        
        if not vocals_file:
            # Если файл не найден, проверяем, может быть ошибка torchcodec, но файл все равно создан
            # Проверяем stderr на наличие ошибки torchcodec
            if result.returncode != 0 and 'torchcodec' in result.stderr.lower():
                print("Предупреждение: ошибка torchcodec при сохранении, но файл может быть создан...", file=sys.stderr)
                # Пробуем найти файл еще раз, возможно с другим расширением или в другом формате
                for ext in ['.wav', '.mp3', '.flac']:
                    for path_template in possible_paths:
                        path = path_template.with_suffix(ext)
                        if path.exists():
                            vocals_file = path
                            print(f"Найден файл вокала: {vocals_file}", file=sys.stderr)
                            break
                    if vocals_file:
                        break
            
            if not vocals_file:
                print(f"Ошибка: не удалось найти извлеченный вокал", file=sys.stderr)
                if result.stderr:
                    print(f"Ошибка Demucs: {result.stderr[-500:]}", file=sys.stderr)  # Последние 500 символов
                if result.stdout:
                    print(f"Вывод Demucs: {result.stdout[-500:]}", file=sys.stderr)
                return None
        
        # Копируем файл в нужное место (или используем найденный)
        final_path = output_path
        if str(vocals_file) != final_path:
            shutil.copy2(vocals_file, final_path)
            print(f"Вокал извлечен: {final_path}")
        else:
            print(f"Вокал извлечен: {final_path}")
        
        return final_path
        
    except subprocess.CalledProcessError as e:
        print(f"Ошибка при извлечении вокала: {e.stderr}", file=sys.stderr)
        if e.stdout:
            print(f"Вывод: {e.stdout}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"Ошибка при извлечении вокала: {e}", file=sys.stderr)
        return None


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
                     word_timestamps: bool = True, no_speech_threshold: float = 0.6,
                     device: str = 'auto') -> List[Dict]:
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
        import torch
        
        # Определяем устройство для обработки
        if device == 'auto':
            device = "cuda" if torch.cuda.is_available() else "cpu"
        elif device == 'cuda' and not torch.cuda.is_available():
            print("⚠ Предупреждение: GPU запрошен, но недоступен. Используется CPU", file=sys.stderr)
            device = "cpu"
        
        if device == "cuda":
            print(f"✓ GPU доступен: {torch.cuda.get_device_name(0)}")
        else:
            print("⚠ Используется CPU")
        
        print(f"Загрузка модели Whisper ({model_size}) на {device}...")
        # Модели: tiny (быстрая, менее точно), base (баланс), medium/large (точнее, медленнее)
        model = whisper.load_model(model_size, device=device)
        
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
            'fp16': device == "cuda",  # Используем fp16 на GPU (быстрее), fp32 на CPU (точнее)
        }
        
        # Добавляем initial_prompt если предоставлен
        if initial_prompt:
            transcribe_options['initial_prompt'] = initial_prompt
            print(f"Используется initial_prompt (первые {len(initial_prompt)} символов)...")
        
        print(f"Распознавание речи в {audio_path}...")
        print(f"Параметры: device={device}, beam_size={beam_size}, best_of={best_of}, word_timestamps={word_timestamps}, no_speech_threshold={no_speech_threshold}, fp16={device == 'cuda'}")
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


def calculate_singing_speed(segments: List[Dict], segment_idx: int, log_fp=None) -> float:
    """
    Рассчитывает скорость пения (слов/сек) на основе предыдущего и/или следующего сегмента.
    
    Args:
        segments: Список распознанных сегментов
        segment_idx: Индекс текущего сегмента (для поиска соседних)
        log_fp: Опциональный файл для логирования
        
    Returns:
        Скорость пения в словах в секунду, или None если не удалось рассчитать
    """
    speeds = []
    
    # Проверяем предыдущий сегмент
    if segment_idx > 0:
        prev_seg = segments[segment_idx - 1]
        prev_text = prev_seg['text']
        prev_words = normalize_text(prev_text).split()
        if len(prev_words) > 0:
            prev_duration = prev_seg['end'] - prev_seg['start']
            if prev_duration > 0:
                prev_speed = len(prev_words) / prev_duration
                speeds.append(prev_speed)
                if log_fp:
                    log_fp.write(f"    Скорость из предыдущего сегмента #{segment_idx}: {prev_speed:.2f} слов/сек ({len(prev_words)} слов за {prev_duration:.2f} сек)\n")
    
    # Проверяем следующий сегмент
    if segment_idx < len(segments) - 1:
        next_seg = segments[segment_idx + 1]
        next_text = next_seg['text']
        next_words = normalize_text(next_text).split()
        if len(next_words) > 0:
            next_duration = next_seg['end'] - next_seg['start']
            if next_duration > 0:
                next_speed = len(next_words) / next_duration
                speeds.append(next_speed)
                if log_fp:
                    log_fp.write(f"    Скорость из следующего сегмента #{segment_idx + 2}: {next_speed:.2f} слов/сек ({len(next_words)} слов за {next_duration:.2f} сек)\n")
    
    if speeds:
        avg_speed = sum(speeds) / len(speeds)
        if log_fp:
            if len(speeds) > 1:
                log_fp.write(f"    Средняя скорость: {avg_speed:.2f} слов/сек\n")
            else:
                log_fp.write(f"    Используемая скорость: {avg_speed:.2f} слов/сек\n")
        return avg_speed
    
    return None


def post_process_with_original2(segments: List[Dict], original_text: str, log_file: str = None) -> List[Dict]:
    """
    Постобработка распознанных сегментов с использованием оригинального текста (обратная логика).
    Идет по распознанным сегментам и ищет совпадения в оригинальном тексте.
    Если совпадение найдено, заменяет текст на оригинал.
    Использованные строки оригинального текста больше не используются.
    
    Args:
        segments: Список распознанных сегментов
        original_text: Оригинальный текст песни
        log_file: Опциональный путь к файлу для логирования (если None, логирование отключено)
        
    Returns:
        Улучшенный список сегментов
    """
    log_fp = None
    if log_file:
        try:
            log_fp = open(log_file, 'a', encoding='utf-8')  # Открываем в режиме append
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write("ЛОГ РАБОТЫ post_process_with_original2\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.write(f"Всего оригинальных строк: {len([line.strip() for line in original_text.split('\n') if line.strip()])}\n")
            log_fp.write(f"Всего распознанных сегментов: {len(segments)}\n\n")
            log_fp.flush()
        except Exception as e:
            print(f"Предупреждение: не удалось открыть файл лога {log_file}: {e}", file=sys.stderr)
            log_fp = None
    
    # Нормализуем оригинальный текст для сравнения
    original_lines = [line.strip() for line in original_text.split('\n') if line.strip()]
    original_normalized = [normalize_text(line) for line in original_lines]
    
    # Отслеживаем использованные строки оригинального текста
    used_original_indices = set()
    
    # Отслеживаем сегменты для записи в .unused
    unmatched_segments = []  # Удаленные из SRT (оценка = 0)
    inaccurate_segments = []  # Неточные, но оставленные в SRT (0 < оценка < 0.20)
    
    improved_segments = []
    
    # Проходим по распознанным сегментам и ищем совпадения в оригинальном тексте
    for seg_idx, seg in enumerate(segments):
        seg_text = seg['text']
        seg_normalized = normalize_text(seg_text)
        seg_words = seg_normalized.split()
        
        if log_fp:
            log_fp.write(f"\n{'='*80}\n")
            log_fp.write(f"РАСПОЗНАННЫЙ СЕГМЕНТ #{seg_idx + 1}/{len(segments)}\n")
            log_fp.write(f"{'='*80}\n")
            log_fp.write(f"Распознанный текст: {seg_text}\n")
            log_fp.write(f"Нормализованный: {seg_normalized}\n")
            log_fp.write(f"Время: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
            log_fp.write(f"Количество слов: {len(seg_words)}\n\n")
            log_fp.flush()
        
        if not seg_words:
            # Пустой сегмент - оставляем как есть
            improved_segments.append(seg.copy())
            continue
        
        # Ищем лучшее совпадение в оригинальном тексте (только среди неиспользованных строк)
        best_match_score = 0.0
        best_match_original_idx = None
        best_match_method = None
        
        # Определяем окно поиска в оригинальном тексте (5 строк)
        window_size = 5  # Размер окна для поиска
        
        # Находим первую неиспользованную строку (начинаем с 0, если ничего не использовано)
        window_start = 0
        if used_original_indices:
            # Начинаем с первой строки после последней использованной
            window_start = max(used_original_indices) + 1
        
        if log_fp:
            log_fp.write(f"Поиск совпадения в оригинальном тексте:\n")
            log_fp.write(f"  Начинаем поиск с неиспользованной строки #{window_start + 1}\n")
            log_fp.write(f"  Проверяем максимум {window_size} неиспользованных строк\n\n")
            log_fp.flush()
        
        # Проверяем только window_size неиспользованных строк
        checked_count = 0  # Счетчик проверенных неиспользованных строк
        for orig_idx in range(window_start, len(original_normalized)):
            if checked_count >= window_size:
                break  # Проверили достаточно строк
            
            if orig_idx in used_original_indices:
                continue  # Пропускаем уже использованные строки
            
            orig_line = original_normalized[orig_idx]
            orig_words = orig_line.split()
            
            if not orig_words:
                continue  # Пропускаем пустые строки (не увеличиваем счетчик)
            
            checked_count += 1  # Увеличиваем счетчик только для непустых неиспользованных строк
            
            # 1. Полное сравнение через SequenceMatcher
            matcher_full = difflib.SequenceMatcher(None, seg_words, orig_words)
            full_ratio = matcher_full.ratio()
            
            # 2. Проверка совпадения в начале
            start_match = 0
            min_len = min(len(seg_words), len(orig_words))
            if min_len > 0:
                for j in range(min_len):
                    if j < len(orig_words) and seg_words[j] == orig_words[j]:
                        start_match += 1
                start_ratio = start_match / len(seg_words) if len(seg_words) > 0 else 0.0
            else:
                start_ratio = 0.0
            
            # 3. Проверка частичного совпадения
            seg_text_lower = ' '.join(seg_words).lower()
            orig_text_lower = ' '.join(orig_words).lower()
            
            if seg_text_lower in orig_text_lower or orig_text_lower in seg_text_lower:
                partial_ratio = min(len(seg_words), len(orig_words)) / max(len(seg_words), len(orig_words))
            else:
                common_words = set(seg_words) & set(orig_words)
                if len(seg_words) > 0:
                    partial_ratio = len(common_words) / len(seg_words)
                else:
                    partial_ratio = 0.0
            
            # Выбираем лучший метод оценки
            best_score_for_orig = max(full_ratio, start_ratio * 0.8, partial_ratio * 0.7)
            
            # Если найдено 100% совпадение, прекращаем поиск сразу
            if full_ratio >= 1.0:
                best_match_score = best_score_for_orig
                best_match_original_idx = orig_idx
                best_match_method = 'full'
                if log_fp:
                    log_fp.write(f"  Оригинальная строка #{orig_idx + 1}:\n")
                    log_fp.write(f"    Оригинальный текст: {original_lines[orig_idx]}\n")
                    log_fp.write(f"    Нормализованный: {orig_line}\n")
                    log_fp.write(f"    Полное сравнение (SequenceMatcher): {full_ratio:.3f} ({full_ratio*100:.1f}%)\n")
                    log_fp.write(f"    ✓ Найдено 100% совпадение! Прекращаем поиск для этого сегмента.\n\n")
                    log_fp.flush()
                break
            
            if log_fp and orig_idx < len(original_normalized):
                log_fp.write(f"  Оригинальная строка #{orig_idx + 1}:\n")
                log_fp.write(f"    Оригинальный текст: {original_lines[orig_idx]}\n")
                log_fp.write(f"    Нормализованный: {orig_line}\n")
                log_fp.write(f"    Оценки:\n")
                log_fp.write(f"      - Полное сравнение (SequenceMatcher): {full_ratio:.3f} ({full_ratio*100:.1f}%)\n")
                log_fp.write(f"      - Совпадение в начале: {start_ratio:.3f} ({start_ratio*100:.1f}%)\n")
                log_fp.write(f"      - Частичное совпадение: {partial_ratio:.3f} ({partial_ratio*100:.1f}%)\n")
                log_fp.write(f"      - Итоговая оценка: {best_score_for_orig:.3f} ({best_score_for_orig*100:.1f}%)\n")
                if best_score_for_orig > best_match_score:
                    log_fp.write(f"    ✓ Новое лучшее совпадение!\n")
                log_fp.write(f"\n")
            
            if best_score_for_orig > best_match_score:
                best_match_score = best_score_for_orig
                best_match_original_idx = orig_idx
                
                # Определяем метод совпадения
                if full_ratio >= 0.7:
                    best_match_method = 'full'
                elif start_ratio >= 0.5:
                    best_match_method = 'start'
                elif partial_ratio >= 0.5:
                    best_match_method = 'partial'
        
        # Обрабатываем результат поиска
        if best_match_score >= 0.20 and best_match_original_idx is not None:
            # Найдено хорошее совпадение - заменяем текст на оригинал
            new_seg = seg.copy()
            old_text = new_seg['text']
            new_seg['text'] = original_lines[best_match_original_idx]
            new_seg['improved'] = True
            new_seg['match_score'] = best_match_score
            
            # Помечаем строку оригинального текста как использованную
            used_original_indices.add(best_match_original_idx)
            
            if log_fp:
                log_fp.write(f"\nРЕЗУЛЬТАТ: Найдено совпадение!\n")
                log_fp.write(f"  Лучшая оригинальная строка: #{best_match_original_idx + 1}\n")
                log_fp.write(f"  Оценка совпадения: {best_match_score:.3f} ({best_match_score*100:.1f}%)\n")
                if best_match_method:
                    log_fp.write(f"  Метод совпадения: {best_match_method}\n")
                log_fp.write(f"  ✓ ТЕКСТ ЗАМЕНЕН НА ОРИГИНАЛ\n")
                log_fp.write(f"    Было: {old_text}\n")
                log_fp.write(f"    Стало: {new_seg['text']}\n")
                log_fp.write(f"    Временные метки сохранены: {format_timestamp(new_seg['start'])} --> {format_timestamp(new_seg['end'])}\n")
                log_fp.flush()
            
            improved_segments.append(new_seg)
        else:
            # Совпадение не найдено или ниже порога
            if best_match_score == 0.0:
                # Оценка = 0 - удаляем из SRT, добавляем в .unused
                if log_fp:
                    log_fp.write(f"\nРЕЗУЛЬТАТ: Совпадение НЕ найдено (лучшая оценка: {best_match_score:.3f})\n")
                    log_fp.write(f"  Сегмент УДАЛЕН из SRT, будет добавлен в .unused\n")
                    log_fp.write(f"  Распознанный текст: {seg_text}\n")
                    log_fp.write(f"  Время: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
                    log_fp.flush()
                
                # Сохраняем информацию о не найденном сегменте
                unmatched_segments.append({
                    'seg_idx': seg_idx + 1,
                    'text': seg_text,
                    'start': seg['start'],
                    'end': seg['end'],
                    'score': best_match_score
                })
                
                # Не добавляем сегмент в improved_segments - он будет удален из итогового SRT
            else:
                # Оценка > 0 но < 0.20 - оставляем в SRT, но помечаем как неточное
                if log_fp:
                    log_fp.write(f"\nРЕЗУЛЬТАТ: Неточное совпадение (лучшая оценка: {best_match_score:.3f}, порог: 0.20)\n")
                    log_fp.write(f"  Сегмент остается в SRT, но будет добавлен в .unused как неточный\n")
                    log_fp.write(f"  Распознанный текст: {seg_text}\n")
                    log_fp.write(f"  Время: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
                    log_fp.flush()
                
                # Сохраняем информацию о неточном сегменте
                inaccurate_segments.append({
                    'seg_idx': seg_idx + 1,
                    'text': seg_text,
                    'start': seg['start'],
                    'end': seg['end'],
                    'score': best_match_score
                })
                
                # Добавляем сегмент в improved_segments - он остается в SRT
                improved_segments.append(seg.copy())
    
    if log_fp:
        log_fp.write("\n" + "="*80 + "\n")
        log_fp.write(f"ИТОГО:\n")
        log_fp.write(f"  Обработано исходных сегментов: {len(segments)}\n")
        log_fp.write(f"  Сегментов в итоговом SRT: {len(improved_segments)}\n")
        log_fp.write(f"  Удалено сегментов (оценка = 0): {len(unmatched_segments)}\n")
        log_fp.write(f"  Неточных сегментов (0 < оценка < 20%): {len(inaccurate_segments)}\n")
        improved_count = sum(1 for seg in improved_segments if seg.get('improved', False))
        log_fp.write(f"  Улучшено сегментов (заменено на оригинал): {improved_count}\n")
        log_fp.write(f"  Использовано строк оригинального текста: {len(used_original_indices)}\n")
        log_fp.write("="*80 + "\n\n")
        log_fp.close()
    
    # Записываем неиспользованные строки оригинального текста и сегменты в файл .unused
    unused_indices = set(range(len(original_lines))) - used_original_indices
    if (unused_indices or unmatched_segments or inaccurate_segments) and log_file:
        try:
            unused_file_path = Path(log_file).with_suffix('.unused')
            with open(unused_file_path, 'w', encoding='utf-8') as unused_fp:
                # Неиспользованные строки оригинального текста
                if unused_indices:
                    unused_fp.write("="*80 + "\n")
                    unused_fp.write("НЕИСПОЛЬЗОВАННЫЕ СТРОКИ ОРИГИНАЛЬНОГО ТЕКСТА\n")
                    unused_fp.write("="*80 + "\n\n")
                    unused_fp.write(f"Всего неиспользованных строк: {len(unused_indices)}\n\n")
                    
                    for idx in sorted(unused_indices):
                        unused_fp.write(f"Строка #{idx + 1}:\n")
                        unused_fp.write(f"  {original_lines[idx]}\n\n")
                
                # Не найденные сегменты (удаленные из SRT, оценка = 0)
                if unmatched_segments:
                    if unused_indices:
                        unused_fp.write("\n" + "="*80 + "\n\n")
                    unused_fp.write("="*80 + "\n")
                    unused_fp.write("НЕ НАЙДЕННЫЕ СЕГМЕНТЫ (УДАЛЕНЫ ИЗ SRT)\n")
                    unused_fp.write("="*80 + "\n\n")
                    unused_fp.write(f"Всего не найденных сегментов: {len(unmatched_segments)}\n\n")
                    
                    for unmatched in unmatched_segments:
                        unused_fp.write(f"Сегмент #{unmatched['seg_idx']}:\n")
                        unused_fp.write(f"  Время: {format_timestamp(unmatched['start'])} --> {format_timestamp(unmatched['end'])}\n")
                        unused_fp.write(f"  Распознанный текст: {unmatched['text']}\n")
                        unused_fp.write(f"  Лучшая оценка совпадения: {unmatched['score']:.3f} ({unmatched['score']*100:.1f}%)\n\n")
                
                # Неточные сегменты (остались в SRT, но 0 < оценка < 20%)
                if inaccurate_segments:
                    if unused_indices or unmatched_segments:
                        unused_fp.write("\n" + "="*80 + "\n\n")
                    unused_fp.write("="*80 + "\n")
                    unused_fp.write("НЕТОЧНОЕ РАСПОЗНАНИЕ\n")
                    unused_fp.write("="*80 + "\n\n")
                    unused_fp.write(f"Всего неточных сегментов: {len(inaccurate_segments)}\n\n")
                    
                    for inaccurate in inaccurate_segments:
                        unused_fp.write(f"Сегмент #{inaccurate['seg_idx']}:\n")
                        unused_fp.write(f"  Время: {format_timestamp(inaccurate['start'])} --> {format_timestamp(inaccurate['end'])}\n")
                        unused_fp.write(f"  Текст: {inaccurate['text']}\n\n")
        except Exception as e:
            print(f"Предупреждение: не удалось записать файл неиспользованных строк: {e}", file=sys.stderr)
    
    return improved_segments


def segments_to_srt_string(segments: List[Dict]) -> str:
    """
    Преобразует список сегментов в строку формата SRT.
    
    Args:
        segments: Список сегментов с 'start', 'end', 'text'
        
    Returns:
        Строка в формате SRT
    """
    srt_lines = []
    subtitle_num = 1
    
    for segment in segments:
        start_time = format_timestamp(segment['start'])
        end_time = format_timestamp(segment['end'])
        text = segment['text'].strip()
        
        # Пропускаем пустые сегменты
        if not text or filter_service_text(text).strip() == '':
            continue
        
        # Фильтруем служебный текст
        text = filter_service_text(text).strip()
        if not text:
            continue
        
        srt_lines.append(f"{subtitle_num}")
        srt_lines.append(f"{start_time} --> {end_time}")
        srt_lines.append(f"{text}")
        srt_lines.append("")  # Пустая строка между блоками
        subtitle_num += 1
    
    return "\n".join(srt_lines)


def parse_srt_string(srt_content: str) -> List[Dict]:
    """
    Парсит строку SRT и возвращает список сегментов.
    
    Args:
        srt_content: Содержимое SRT файла в виде строки
        
    Returns:
        Список сегментов с 'start', 'end', 'text'
    """
    segments = []
    blocks = re.split(r'\n\s*\n', srt_content.strip())
    
    for block in blocks:
        lines = [line.strip() for line in block.split('\n') if line.strip()]
        if len(lines) < 3:
            continue
        
        # Пропускаем номер сегмента (первая строка)
        # Вторая строка - таймкод
        # Остальные строки - текст
        timecode_line = lines[1] if len(lines) > 1 else lines[0]
        text_lines = lines[2:] if len(lines) > 2 else []
        
        # Парсим таймкод
        timecode_match = re.match(r'(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})', timecode_line)
        if not timecode_match:
            continue
        
        # Преобразуем таймкод в секунды
        start_h, start_m, start_s, start_ms = map(int, timecode_match.groups()[:4])
        end_h, end_m, end_s, end_ms = map(int, timecode_match.groups()[4:])
        
        start_seconds = start_h * 3600 + start_m * 60 + start_s + start_ms / 1000.0
        end_seconds = end_h * 3600 + end_m * 60 + end_s + end_ms / 1000.0
        
        # Объединяем строки текста
        text = ' '.join(text_lines)
        
        segments.append({
            'start': start_seconds,
            'end': end_seconds,
            'text': text
        })
    
    return segments


def post_process_with_original3(segments: List[Dict], original_text: str, log_file: str = None) -> List[Dict]:
    """
    Постобработка распознанных сегментов с использованием оригинального текста через LLM (Ollama + Yandex).
    Использует промпт для сопоставления распознанного текста с оригинальным и создания исправленного SRT.
    
    Args:
        segments: Список распознанных сегментов
        original_text: Оригинальный текст песни
        log_file: Опциональный путь к файлу для логирования
        
    Returns:
        Улучшенный список сегментов
    """
    if requests is None:
        print("Ошибка: библиотека requests не установлена. Установите: pip install requests", file=sys.stderr)
        return segments
    
    log_fp = None
    if log_file:
        try:
            log_fp = open(log_file, 'a', encoding='utf-8')
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write("ЛОГ РАБОТЫ post_process_with_original3 (LLM)\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        except Exception as e:
            print(f"Предупреждение: не удалось открыть файл лога {log_file}: {e}", file=sys.stderr)
            log_fp = None
    
    # Формируем SRT из распознанных сегментов
    whisper_srt = segments_to_srt_string(segments)
    
    if log_fp:
        log_fp.write(f"Всего распознанных сегментов: {len(segments)}\n")
        log_fp.write(f"Оригинальный текст (строк): {len([line.strip() for line in original_text.split('\n') if line.strip()])}\n\n")
        log_fp.flush()
    
    # Формируем промпт
    prompt = f"""Ты — эксперт по работе с файлами субтитров в формате SRT. Твоя задача — создать новый SRT файл на основе двух источников: SRT файла с распознанным текстом и файла с оригинальным, правильным текстом.

КРИТИЧЕСКИ ВАЖНО: Временные метки (тайм-коды) должны быть скопированы ТОЧНО, без малейших изменений!

ФОРМАТ SRT (пример):
1
00:00:20,279 --> 00:00:24,379
Текст первой строки

2
00:00:24,379 --> 00:00:29,620
Текст второй строки

ПРАВИЛА (следуй СТРОГО):

1. СОХРАНИ ВСЕ ВРЕМЕННЫЕ МЕТКИ БЕЗ ИЗМЕНЕНИЙ:
   - Для каждого блока из WHISPER SRT скопируй номер блока и временные метки ТОЧНО как есть
   - Формат времени: HH:MM:SS,mmm --> HH:MM:SS,mmm
   - НЕ изменяй ни миллисекунды, ни секунды, ни минуты, ни часы
   - НЕ переставляй блоки местами - сохрани их порядок

2. СОПОСТАВЬ ТЕКСТ:
   - Для каждого блока из WHISPER SRT найди соответствующий текст в "ОРИГИНАЛЬНЫЙ ТЕКСТ"
   - Сопоставление делай по смыслу и содержанию распознанного текста
   - Если в WHISPER SRT несколько строк в одном блоке, разбей оригинальный текст аналогично

3. ЗАМЕНИ ТЕКСТ НА ОРИГИНАЛ:
   - Замени распознанный текст на правильный текст из "ОРИГИНАЛЬНЫЙ ТЕКСТ"
   - Сохрани логическую разбивку на строки, как в WHISPER SRT

4. СТРУКТУРА РЕЗУЛЬТАТА:
   - Количество блоков должно совпадать с WHISPER SRT
   - Каждый блок: номер (на новой строке), временные метки (на новой строке), текст (на новой строке), пустая строка
   - НЕ добавляй комментарии, объяснения или дополнительные символы
   - ТОЛЬКО валидный SRT формат

5. ПРОВЕРКА:
   - Убедись, что каждый блок имеет тот же номер и те же временные метки, что и в WHISPER SRT
   - Порядок блоков должен совпадать с WHISPER SRT

WHISPER SRT:
{whisper_srt}

ОРИГИНАЛЬНЫЙ ТЕКСТ:
{original_text}

Выдай исправленный SRT файл (только SRT, без комментариев):"""
    
    # Параметры для Ollama API
    ollama_host = "193.247.73.14:443"
    model = "yandex/YandexGPT-5-Lite-8B-instruct-GGUF"
    api_key = "k6Svw7EldnQLhBpivenz7E2Z01H8FF"
    
    # URL для Ollama API
    api_url = f"https://{ollama_host}/api/generate"
    
    if log_fp:
        log_fp.write(f"Отправка запроса в LLM...\n")
        log_fp.write(f"Хост: {ollama_host}\n")
        log_fp.write(f"Модель: {model}\n\n")
        log_fp.flush()
    
    try:
        # Формируем запрос к Ollama API
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False
        }
        
        # Используем заголовок X-Access-Token (как в рабочем коде)
        headers = {
            "Content-Type": "application/json",
            "X-Access-Token": api_key
        }
        
        if log_fp:
            log_fp.write("Выполнение HTTP запроса...\n")
            log_fp.write(f"Заголовки: {list(headers.keys())}\n")
            log_fp.flush()
        
        # Отправляем запрос (verify=False для игнорирования проверки SSL сертификата)
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        
        response = requests.post(
            api_url,
            json=payload,
            headers=headers,
            timeout=300,  # 5 минут таймаут
            verify=False  # Игнорируем проверку SSL сертификата для self-signed сертификатов
        )
        
        if log_fp:
            log_fp.write(f"Статус ответа: {response.status_code}\n")
            log_fp.flush()
        
        response.raise_for_status()
        
        # Получаем ответ
        result = response.json()
        
        if log_fp:
            log_fp.write("Ответ получен от LLM\n\n")
            log_fp.flush()
        
        # Извлекаем текст ответа
        if 'response' in result:
            corrected_srt = result['response']
        elif 'text' in result:
            corrected_srt = result['text']
        else:
            # Пытаемся найти текст в ответе
            corrected_srt = str(result)
            if log_fp:
                log_fp.write(f"Предупреждение: нестандартный формат ответа, используется весь ответ\n")
                log_fp.flush()
        
        if log_fp:
            log_fp.write("="*80 + "\n")
            log_fp.write("ИСПРАВЛЕННЫЙ SRT ОТ LLM:\n")
            log_fp.write("="*80 + "\n")
            log_fp.write(corrected_srt)
            log_fp.write("\n" + "="*80 + "\n\n")
            log_fp.flush()
        
        # Парсим исправленный SRT от LLM
        corrected_segments = parse_srt_string(corrected_srt)
        
        if log_fp:
            log_fp.write(f"Распарсено сегментов из исправленного SRT от LLM: {len(corrected_segments)}\n\n")
            log_fp.write("="*80 + "\n")
            log_fp.write(f"ИТОГО: получено {len(corrected_segments)} сегментов от LLM\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        
        # ПЕРВЫЙ ПРОХОД: Поиск 100% совпадений по тексту
        if log_fp:
            log_fp.write("="*80 + "\n")
            log_fp.write("ПЕРВЫЙ ПРОХОД: Поиск эталонных сегментов (100% совпадение по тексту)\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        
        # Помечаем эталонные сегменты
        llm_reference_indices = set()  # Индексы эталонных сегментов в LLM SRT
        orig_reference_indices = set()  # Индексы эталонных сегментов в оригинальном SRT
        
        # Ищем 100% совпадения по тексту (без проверки времени)
        for llm_idx, llm_seg in enumerate(corrected_segments):
            llm_text_norm = normalize_text(llm_seg['text'])
            
            if not llm_text_norm:
                continue
            
            # Ищем совпадение в оригинальном SRT
            for orig_idx, orig_seg in enumerate(segments):
                if orig_idx in orig_reference_indices:
                    continue  # Уже помечен как эталонный
                
                orig_text_norm = normalize_text(orig_seg['text'])
                
                if not orig_text_norm:
                    continue
                
                # Проверяем 100% совпадение по тексту
                if llm_text_norm == orig_text_norm:
                    # Найдено 100% совпадение по тексту!
                    llm_reference_indices.add(llm_idx)
                    orig_reference_indices.add(orig_idx)
                    
                    if log_fp:
                        log_fp.write(f"✓ ЭТАЛОННЫЙ СЕГМЕНТ (100% совпадение по тексту):\n")
                        log_fp.write(f"  LLM сегмент #{llm_idx+1}: {format_timestamp(llm_seg['start'])} --> {format_timestamp(llm_seg['end'])}\n")
                        log_fp.write(f"  Ориг сегмент #{orig_idx+1}: {format_timestamp(orig_seg['start'])} --> {format_timestamp(orig_seg['end'])}\n")
                        log_fp.write(f"  Текст: {llm_seg['text'][:80]}{'...' if len(llm_seg['text']) > 80 else ''}\n\n")
                        log_fp.flush()
                    break
        
        if log_fp:
            log_fp.write(f"Найдено эталонных сегментов: {len(llm_reference_indices)}\n\n")
            log_fp.write("="*80 + "\n")
            log_fp.write("ВЫРАВНИВАНИЕ SRT LLM И ОРИГИНАЛЬНОГО SRT ПО ЭТАЛОННЫМ СЕГМЕНТАМ\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        
        # Выравнивание и вывод в два столбца
        # Создаем словари для быстрого доступа к эталонным сегментам
        llm_ref_map = {}  # llm_idx -> orig_idx для эталонных
        orig_ref_map = {}  # orig_idx -> llm_idx для эталонных
        
        for llm_idx in llm_reference_indices:
            for orig_idx in orig_reference_indices:
                llm_seg = corrected_segments[llm_idx]
                orig_seg = segments[orig_idx]
                # Проверяем только по тексту (время может отличаться)
                if normalize_text(llm_seg['text']) == normalize_text(orig_seg['text']):
                    llm_ref_map[llm_idx] = orig_idx
                    orig_ref_map[orig_idx] = llm_idx
                    break
        
        # Выводим в два столбца, выровненные по эталонным сегментам
        column_width = 80
        
        if log_fp:
            log_fp.write(f"{'SRT LLM':<{column_width}} | {'ОРИГИНАЛЬНЫЙ SRT':<{column_width}}\n")
            log_fp.write("-" * column_width + " | " + "-" * column_width + "\n\n")
            log_fp.flush()
        
        # Сортируем эталонные пары по позиции в LLM
        reference_pairs = sorted(llm_ref_map.items(), key=lambda x: x[0])
        
        # Создаем обратное отображение: orig_idx -> llm_idx для эталонных
        orig_to_llm_ref = {v: k for k, v in llm_ref_map.items()}
        
        # Выводим все сегменты, выравнивая по эталонным
        llm_idx = 0
        orig_idx = 0
        
        while llm_idx < len(corrected_segments) or orig_idx < len(segments):
            llm_seg = corrected_segments[llm_idx] if llm_idx < len(corrected_segments) else None
            orig_seg = segments[orig_idx] if orig_idx < len(segments) else None
            
            llm_is_ref = llm_idx in llm_reference_indices
            orig_is_ref = orig_idx in orig_reference_indices
            
            # Если оба эталонные и соответствуют друг другу - выравниваем на одной строке
            if llm_is_ref and orig_is_ref and llm_ref_map.get(llm_idx) == orig_idx:
                llm_text = f"#{llm_idx+1} [{format_timestamp(llm_seg['start'])} --> {format_timestamp(llm_seg['end'])}] {llm_seg['text'][:60]}"
                orig_text = f"#{orig_idx+1} [{format_timestamp(orig_seg['start'])} --> {format_timestamp(orig_seg['end'])}] {orig_seg['text'][:60]}"
                if log_fp:
                    log_fp.write(f"{'✓ ' + llm_text:<{column_width}} | {'✓ ' + orig_text:<{column_width}}\n")
                    log_fp.flush()
                llm_idx += 1
                orig_idx += 1
            elif llm_is_ref:
                # LLM эталонный, но оригинал еще не дошел - выводим LLM, ждем оригинал
                llm_text = f"#{llm_idx+1} [{format_timestamp(llm_seg['start'])} --> {format_timestamp(llm_seg['end'])}] {llm_seg['text'][:60]}"
                if log_fp:
                    log_fp.write(f"{'✓ ' + llm_text:<{column_width}} | {'':<{column_width}}\n")
                    log_fp.flush()
                llm_idx += 1
            elif orig_is_ref:
                # Оригинал эталонный, но LLM еще не дошел - выводим оригинал, ждем LLM
                orig_text = f"#{orig_idx+1} [{format_timestamp(orig_seg['start'])} --> {format_timestamp(orig_seg['end'])}] {orig_seg['text'][:60]}"
                if log_fp:
                    log_fp.write(f"{'':<{column_width}} | {'✓ ' + orig_text:<{column_width}}\n")
                    log_fp.flush()
                orig_idx += 1
            else:
                # Оба не эталонные - выводим оба на одной строке
                if llm_seg is not None and orig_seg is not None:
                    llm_text = f"#{llm_idx+1} [{format_timestamp(llm_seg['start'])} --> {format_timestamp(llm_seg['end'])}] {llm_seg['text'][:60]}"
                    orig_text = f"#{orig_idx+1} [{format_timestamp(orig_seg['start'])} --> {format_timestamp(orig_seg['end'])}] {orig_seg['text'][:60]}"
                    if log_fp:
                        log_fp.write(f"{llm_text:<{column_width}} | {orig_text:<{column_width}}\n")
                        log_fp.flush()
                    llm_idx += 1
                    orig_idx += 1
                elif llm_seg is not None:
                    llm_text = f"#{llm_idx+1} [{format_timestamp(llm_seg['start'])} --> {format_timestamp(llm_seg['end'])}] {llm_seg['text'][:60]}"
                    if log_fp:
                        log_fp.write(f"{llm_text:<{column_width}} | {'':<{column_width}}\n")
                        log_fp.flush()
                    llm_idx += 1
                elif orig_seg is not None:
                    orig_text = f"#{orig_idx+1} [{format_timestamp(orig_seg['start'])} --> {format_timestamp(orig_seg['end'])}] {orig_seg['text'][:60]}"
                    if log_fp:
                        log_fp.write(f"{'':<{column_width}} | {orig_text:<{column_width}}\n")
                        log_fp.flush()
                    orig_idx += 1
                else:
                    break
        
        if log_fp:
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write(f"ИТОГ ПЕРВОГО ПРОХОДА: найдено {len(llm_reference_indices)} эталонных сегментов\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        
        # Сохраняем информацию об эталонных сегментах в сегментах
        for llm_idx in llm_reference_indices:
            corrected_segments[llm_idx]['is_reference'] = True
        for orig_idx in orig_reference_indices:
            segments[orig_idx]['is_reference'] = True
        
        # Возвращаем сегменты от LLM (пока без изменений, только помечены эталонные)
        return corrected_segments
        
    except requests.exceptions.RequestException as e:
        error_msg = f"Ошибка при запросе к LLM API: {e}"
        print(error_msg, file=sys.stderr)
        if log_fp:
            log_fp.write(f"ОШИБКА: {error_msg}\n")
            log_fp.close()
        return segments
    except Exception as e:
        error_msg = f"Неожиданная ошибка при обработке через LLM: {e}"
        print(error_msg, file=sys.stderr)
        if log_fp:
            log_fp.write(f"ОШИБКА: {error_msg}\n")
            log_fp.close()
        return segments


def post_process_with_original4(segments: List[Dict], original_text: str, log_file: str = None) -> List[Dict]:
    """
    Постобработка распознанных сегментов с использованием оригинального текста.
    Идет по сегментам SRT и ищет подходящие строки в оригинальном тексте (окно 4 строки вперед).
    
    Args:
        segments: Список распознанных сегментов
        original_text: Оригинальный текст песни
        log_file: Опциональный путь к файлу для логирования
        
    Returns:
        Улучшенный список сегментов
    """
    log_fp = None
    if log_file:
        try:
            log_fp = open(log_file, 'a', encoding='utf-8')
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write("ЛОГ РАБОТЫ post_process_with_original4\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.write(f"Всего сегментов SRT: {len(segments)}\n")
            log_fp.write(f"Всего строк в оригинальном тексте: {len([line.strip() for line in original_text.split('\n') if line.strip()])}\n")
            log_fp.write(f"Порог совпадения: 49.9%\n")
            log_fp.write(f"Окно поиска: 4 строки вперед\n\n")
            log_fp.flush()
        except Exception as e:
            print(f"Предупреждение: не удалось открыть файл лога {log_file}: {e}", file=sys.stderr)
            log_fp = None
    
    # Нормализуем оригинальный текст для сравнения
    original_lines = [line.strip() for line in original_text.split('\n') if line.strip()]
    original_normalized = [normalize_text(line) for line in original_lines]
    
    # Отслеживаем использованные строки оригинального текста
    used_original_indices = set()
    
    # Отслеживаем соответствия между сегментами SRT и строками оригинального текста
    seg_to_orig_map = {}  # seg_idx -> orig_idx для совпавших сегментов
    
    improved_segments = []
    original_text_idx = 0  # Текущая позиция в оригинальном тексте
    
    # Идем по сегментам SRT последовательно
    for seg_idx, seg in enumerate(segments):
        seg_text = seg['text']
        seg_text_norm = normalize_text(seg_text)
        seg_words = seg_text_norm.split()
        
        if log_fp:
            log_fp.write(f"\n{'='*80}\n")
            log_fp.write(f"СЕГМЕНТ SRT #{seg_idx + 1}/{len(segments)}\n")
            log_fp.write(f"{'='*80}\n")
            log_fp.write(f"Время: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
            log_fp.write(f"Текст: {seg_text}\n")
            log_fp.write(f"Нормализованный: {seg_text_norm}\n")
            log_fp.write(f"Текущая позиция в оригинальном тексте: {original_text_idx + 1}\n\n")
            log_fp.flush()
        
        if not seg_words:
            # Пустой сегмент - оставляем как есть
            improved_segments.append(seg.copy())
            if log_fp:
                log_fp.write("  → Пустой сегмент, пропускаем\n")
                log_fp.flush()
            continue
        
        # Ищем подходящую строку в оригинальном тексте
        # Окно: максимум 4 строки вперед от текущей позиции
        window_start = original_text_idx
        window_end = min(original_text_idx + 4, len(original_normalized))
        
        best_match_idx = None
        best_match_score = 0.0
        
        if log_fp:
            log_fp.write(f"Поиск в окне: строки {window_start + 1}-{window_end} оригинального текста\n")
            log_fp.flush()
        
        # Ищем в окне
        for orig_idx in range(window_start, window_end):
            if orig_idx in used_original_indices:
                continue  # Пропускаем уже использованные строки
            
            orig_line_norm = original_normalized[orig_idx]
            orig_words = orig_line_norm.split()
            
            if not orig_words:
                continue
            
            # Сравниваем через SequenceMatcher
            matcher = difflib.SequenceMatcher(None, seg_words, orig_words)
            similarity = matcher.ratio()
            
            if log_fp:
                log_fp.write(f"  Строка #{orig_idx + 1}: similarity={similarity:.3f} | {original_lines[orig_idx][:60]}\n")
                log_fp.flush()
            
            if similarity > best_match_score:
                best_match_score = similarity
                best_match_idx = orig_idx
        
        # Проверяем, нашли ли подходящую строку (порог 49.9%)
        if best_match_score >= 0.499 and best_match_idx is not None:
            # Найдено совпадение - заменяем текст
            used_original_indices.add(best_match_idx)
            original_text_idx = best_match_idx + 1  # Переходим к следующей позиции
            
            # Сохраняем соответствие
            seg_to_orig_map[seg_idx] = best_match_idx
            
            new_seg = seg.copy()
            new_seg['text'] = original_lines[best_match_idx]  # Заменяем на оригинальный текст
            new_seg['improved'] = True
            improved_segments.append(new_seg)
            
            if log_fp:
                log_fp.write(f"\n  ✓ НАЙДЕНО СОВПАДЕНИЕ (точность: {best_match_score:.1%})\n")
                log_fp.write(f"  Оригинальная строка #{best_match_idx + 1}: {original_lines[best_match_idx]}\n")
                log_fp.write(f"  Текст заменен, временные метки сохранены\n")
                log_fp.write(f"  Новая позиция в оригинальном тексте: {original_text_idx + 1}\n")
                log_fp.flush()
        else:
            # Не найдено совпадение - оставляем сегмент как есть
            improved_segments.append(seg.copy())
            
            if log_fp:
                if best_match_idx is not None:
                    log_fp.write(f"\n  ✗ СОВПАДЕНИЕ НЕ НАЙДЕНО (лучшая оценка: {best_match_score:.1%}, ниже порога 49.9%)\n")
                    log_fp.write(f"  Лучшая строка #{best_match_idx + 1}: {original_lines[best_match_idx][:60]}\n")
                else:
                    log_fp.write(f"\n  ✗ СОВПАДЕНИЕ НЕ НАЙДЕНО (нет подходящих строк в окне)\n")
                log_fp.write(f"  Сегмент оставлен без изменений\n")
                log_fp.flush()
    
    if log_fp:
        log_fp.write("\n" + "="*80 + "\n")
        log_fp.write(f"ИТОГО:\n")
        log_fp.write(f"  Обработано сегментов: {len(improved_segments)}\n")
        log_fp.write(f"  Заменено текстов: {len([s for s in improved_segments if s.get('improved', False)])}\n")
        log_fp.write(f"  Использовано строк оригинального текста: {len(used_original_indices)}\n")
        log_fp.write("="*80 + "\n\n")
        
        # Выравнивание в два столбца
        log_fp.write("="*80 + "\n")
        log_fp.write("ВЫРАВНИВАНИЕ: ОРИГИНАЛЬНЫЙ ТЕКСТ | SRT СЕГМЕНТЫ\n")
        log_fp.write("="*80 + "\n")
        log_fp.write("(* = не найдено соответствие)\n\n")
        
        column_width = 80
        
        log_fp.write(f"{'ОРИГИНАЛЬНЫЙ ТЕКСТ':<{column_width}} | {'SRT СЕГМЕНТЫ':<{column_width}}\n")
        log_fp.write("-" * column_width + " | " + "-" * column_width + "\n\n")
        log_fp.flush()
        
        # Создаем обратное отображение: orig_idx -> seg_idx
        orig_to_seg_map = {v: k for k, v in seg_to_orig_map.items()}
        
        # Сортируем совпавшие пары по позиции в SRT
        matched_pairs = sorted(seg_to_orig_map.items(), key=lambda x: x[0])
        
        # Выравниваем по совпавшим строкам
        seg_idx = 0
        orig_idx = 0
        pair_idx = 0
        
        while seg_idx < len(improved_segments) or orig_idx < len(original_lines):
            # Проверяем, есть ли совпавшая пара на текущих позициях
            next_matched_seg_idx = None
            next_matched_orig_idx = None
            if pair_idx < len(matched_pairs):
                next_matched_seg_idx, next_matched_orig_idx = matched_pairs[pair_idx]
            
            seg = improved_segments[seg_idx] if seg_idx < len(improved_segments) else None
            orig_line = original_lines[orig_idx] if orig_idx < len(original_lines) else None
            
            seg_is_matched = seg_idx in seg_to_orig_map
            orig_is_matched = orig_idx in used_original_indices
            
            # Если оба совпали и соответствуют друг другу - выравниваем на одной строке
            if seg_is_matched and orig_is_matched and seg_to_orig_map.get(seg_idx) == orig_idx:
                orig_text = f"#{orig_idx + 1} {orig_line[:70]}"
                seg_text = f"#{seg_idx + 1} [{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}] {seg['text'][:60]}"
                log_fp.write(f"{orig_text:<{column_width}} | {seg_text:<{column_width}}\n")
                log_fp.flush()
                seg_idx += 1
                orig_idx += 1
                pair_idx += 1
            elif next_matched_seg_idx is not None and seg_idx < next_matched_seg_idx and orig_idx < next_matched_orig_idx:
                # До следующей совпавшей пары - выводим несовпавшие с пометкой *
                if seg is not None and orig_line is not None:
                    orig_text = f"* #{orig_idx + 1} {orig_line[:68]}"
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}] {seg['text'][:58]}"
                    log_fp.write(f"{orig_text:<{column_width}} | {seg_text:<{column_width}}\n")
                    log_fp.flush()
                    seg_idx += 1
                    orig_idx += 1
                elif seg is not None:
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}] {seg['text'][:60]}"
                    log_fp.write(f"{'':<{column_width}} | {seg_text:<{column_width}}\n")
                    log_fp.flush()
                    seg_idx += 1
                elif orig_line is not None:
                    orig_text = f"* #{orig_idx + 1} {orig_line[:70]}"
                    log_fp.write(f"{orig_text:<{column_width}} | {'':<{column_width}}\n")
                    log_fp.flush()
                    orig_idx += 1
                else:
                    break
            elif next_matched_seg_idx is not None and seg_idx < next_matched_seg_idx:
                # SRT еще не дошел до совпавшей пары - выводим SRT с пометкой *
                if seg is not None:
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}] {seg['text'][:60]}"
                    log_fp.write(f"{'':<{column_width}} | {seg_text:<{column_width}}\n")
                    log_fp.flush()
                    seg_idx += 1
                else:
                    break
            elif next_matched_orig_idx is not None and orig_idx < next_matched_orig_idx:
                # Оригинал еще не дошел до совпавшей пары - выводим оригинал с пометкой *
                if orig_line is not None:
                    orig_text = f"* #{orig_idx + 1} {orig_line[:70]}"
                    log_fp.write(f"{orig_text:<{column_width}} | {'':<{column_width}}\n")
                    log_fp.flush()
                    orig_idx += 1
                else:
                    break
            else:
                # После последней совпавшей пары - выводим оставшиеся с пометкой *
                if seg is not None and orig_line is not None:
                    orig_text = f"* #{orig_idx + 1} {orig_line[:68]}"
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}] {seg['text'][:58]}"
                    log_fp.write(f"{orig_text:<{column_width}} | {seg_text:<{column_width}}\n")
                    log_fp.flush()
                    seg_idx += 1
                    orig_idx += 1
                elif seg is not None:
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}] {seg['text'][:60]}"
                    log_fp.write(f"{'':<{column_width}} | {seg_text:<{column_width}}\n")
                    log_fp.flush()
                    seg_idx += 1
                elif orig_line is not None:
                    orig_text = f"* #{orig_idx + 1} {orig_line[:70]}"
                    log_fp.write(f"{orig_text:<{column_width}} | {'':<{column_width}}\n")
                    log_fp.flush()
                    orig_idx += 1
                else:
                    break
        
        log_fp.write("\n" + "="*80 + "\n\n")
        log_fp.flush()
    
    return improved_segments, seg_to_orig_map, used_original_indices


def fix_unmatched_segments(segments: List[Dict], original_text: str, seg_to_orig_map: Dict[int, int], 
                          used_original_indices: set, log_file: str = None) -> List[Dict]:
    """
    Обрабатывает плохо распознанные сегменты и пропуски в SRT.
    
    Логика:
    1. Плохо распознанный текст в SRT, в оригинале ничего нет -> удалить текст
    2. Плохо распознанный текст в SRT, в оригинале есть текст -> заменить на оригинал, вычислить время
    3. Пропуск в SRT, в оригинале есть текст -> вставить новый сегмент
    4. Пропуск в SRT и в оригинале -> удалить сегмент
    
    Args:
        segments: Список сегментов после post_process_with_original4
        original_text: Оригинальный текст
        seg_to_orig_map: Словарь соответствий seg_idx -> orig_idx для совпавших сегментов
        used_original_indices: Множество использованных индексов оригинального текста
        log_file: Путь к файлу для логирования
        
    Returns:
        Обработанный список сегментов
    """
    log_fp = None
    if log_file:
        try:
            log_fp = open(log_file, 'a', encoding='utf-8')
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write("ОБРАБОТКА ПЛОХО РАСПОЗНАННЫХ СЕГМЕНТОВ И ПРОПУСКОВ\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        except Exception as e:
            print(f"Предупреждение: не удалось открыть файл лога {log_file}: {e}", file=sys.stderr)
            log_fp = None
    
    # Нормализуем оригинальный текст
    original_lines = [line.strip() for line in original_text.split('\n') if line.strip()]
    
    # Создаем обратное отображение: orig_idx -> seg_idx
    orig_to_seg_map = {v: k for k, v in seg_to_orig_map.items()}
    
    # Находим все совпавшие сегменты, отсортированные по позиции
    matched_seg_indices = sorted(seg_to_orig_map.keys())
    
    if log_fp:
        log_fp.write(f"Найдено совпавших сегментов: {len(matched_seg_indices)}\n")
        log_fp.write(f"Совпавшие сегменты: {matched_seg_indices}\n\n")
        log_fp.write("="*80 + "\n")
        log_fp.write("ЛОГ ОБРАБОТКИ:\n")
        log_fp.write("="*80 + "\n")
        log_fp.write(f"{'ОРИГИНАЛЬНЫЙ ТЕКСТ':<80} | {'SRT СЕГМЕНТЫ':<80}\n")
        log_fp.write("-" * 80 + " | " + "-" * 80 + "\n\n")
        log_fp.flush()
    
    result_segments = []
    added_seg_indices = set()  # Отслеживаем уже добавленные сегменты
    
    # Если нет совпавших сегментов вообще - удаляем текст из всех
    if not matched_seg_indices:
        if log_fp:
            log_fp.write("Нет совпавших сегментов - удаляем текст из всех сегментов\n\n")
            log_fp.flush()
        for seg in segments:
            new_seg = seg.copy()
            new_seg['text'] = ''
            result_segments.append(new_seg)
        return result_segments
    
    # Обрабатываем сегменты до первого совпавшего
    first_matched_seg_idx = matched_seg_indices[0]
    for seg_idx in range(first_matched_seg_idx):
        if seg_idx not in seg_to_orig_map:
            new_seg = segments[seg_idx].copy()
            new_seg['text'] = ''  # Удаляем текст
            result_segments.append(new_seg)
            added_seg_indices.add(seg_idx)
            if log_fp:
                orig_text = f"  (пусто)"
                seg_text = f"* #{seg_idx + 1} [{format_timestamp(segments[seg_idx]['start'])} --> {format_timestamp(segments[seg_idx]['end'])}] (текст удален)"
                log_fp.write(f"{orig_text:<80} | {seg_text:<80}\n")
                log_fp.flush()
    
    # Обрабатываем сегменты между совпавшими парами
    for i in range(len(matched_seg_indices)):
        left_matched_seg_idx = matched_seg_indices[i]
        left_orig_idx = seg_to_orig_map[left_matched_seg_idx]
        
        # Определяем правую границу
        if i + 1 < len(matched_seg_indices):
            right_matched_seg_idx = matched_seg_indices[i + 1]
            right_orig_idx = seg_to_orig_map[right_matched_seg_idx]
        else:
            # Последний совпавший сегмент - обрабатываем до конца
            right_matched_seg_idx = len(segments)
            right_orig_idx = len(original_lines)
        
        # Добавляем левый совпавший сегмент (если еще не добавлен)
        if left_matched_seg_idx not in added_seg_indices:
            result_segments.append(segments[left_matched_seg_idx].copy())
            added_seg_indices.add(left_matched_seg_idx)
        
        if log_fp:
            log_fp.write(f"Обработка между сегментами #{left_matched_seg_idx + 1} и #{right_matched_seg_idx + 1}\n")
            log_fp.write(f"  Оригинальные строки между #{left_orig_idx + 1} и #{right_orig_idx + 1}\n\n")
            log_fp.flush()
        
        # Находим несовпавшие сегменты между границами (не включая границы)
        unmatched_seg_indices = []
        for seg_idx in range(left_matched_seg_idx + 1, right_matched_seg_idx):
            if seg_idx not in seg_to_orig_map:
                unmatched_seg_indices.append(seg_idx)
        
        # Находим неиспользованные строки оригинала между границами (не включая границы)
        unmatched_orig_indices = []
        for orig_idx in range(left_orig_idx + 1, right_orig_idx):
            if orig_idx not in used_original_indices:
                unmatched_orig_indices.append(orig_idx)
        
        if log_fp:
            log_fp.write(f"  Несовпавшие сегменты SRT: {[idx + 1 for idx in unmatched_seg_indices]}\n")
            log_fp.write(f"  Неиспользованные строки оригинала: {[idx + 1 for idx in unmatched_orig_indices]}\n\n")
            log_fp.flush()
        
        # Применяем логику
        if unmatched_seg_indices and not unmatched_orig_indices:
            # Случай 1: Плохо распознанный текст в SRT, в оригинале ничего нет -> удалить текст
            if log_fp:
                log_fp.write(f"  СЛУЧАЙ 1: Плохо распознанный текст в SRT, в оригинале ничего нет\n")
                log_fp.write(f"  → Удаляем текст из сегментов {[idx + 1 for idx in unmatched_seg_indices]}\n\n")
                log_fp.flush()
            
            for seg_idx in unmatched_seg_indices:
                new_seg = segments[seg_idx].copy()
                new_seg['text'] = ''  # Удаляем текст
                result_segments.append(new_seg)
                added_seg_indices.add(seg_idx)
                
                if log_fp:
                    orig_text = f"  (пусто)"
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(segments[seg_idx]['start'])} --> {format_timestamp(segments[seg_idx]['end'])}] (текст удален)"
                    log_fp.write(f"{orig_text:<80} | {seg_text:<80}\n")
                    log_fp.flush()
        
        elif unmatched_seg_indices and unmatched_orig_indices:
            # Случай 2: Плохо распознанный текст в SRT, в оригинале есть текст -> заменить на оригинал
            if log_fp:
                log_fp.write(f"  СЛУЧАЙ 2: Плохо распознанный текст в SRT, в оригинале есть текст\n")
                log_fp.write(f"  → Заменяем текст в сегментах {[idx + 1 for idx in unmatched_seg_indices]} на оригинал\n\n")
                log_fp.flush()
            
            # Объединяем текст из оригинала
            original_text_combined = ' '.join([original_lines[idx] for idx in unmatched_orig_indices])
            
            # Вычисляем время посередине между ограничивающими сегментами
            left_seg = segments[left_matched_seg_idx]
            right_seg = segments[right_matched_seg_idx] if right_matched_seg_idx < len(segments) else segments[-1]
            
            mid_time = (left_seg['end'] + right_seg['start']) / 2
            
            # Заменяем все несовпавшие сегменты одним сегментом с объединенным текстом
            # Используем время первого несовпавшего сегмента как начало, последнего как конец
            first_unmatched = segments[unmatched_seg_indices[0]]
            last_unmatched = segments[unmatched_seg_indices[-1]]
            
            # Вычисляем время так, чтобы текст был посередине
            duration = last_unmatched['end'] - first_unmatched['start']
            new_start = mid_time - duration / 2
            new_end = mid_time + duration / 2
            
            new_seg = {
                'start': new_start,
                'end': new_end,
                'text': original_text_combined,
                'improved': True,
                'replaced_from_original': True
            }
            result_segments.append(new_seg)
            # Помечаем все замененные сегменты как добавленные
            for seg_idx in unmatched_seg_indices:
                added_seg_indices.add(seg_idx)
            
            if log_fp:
                orig_text = f"  #{unmatched_orig_indices[0] + 1}-#{unmatched_orig_indices[-1] + 1} {original_text_combined[:70]}"
                seg_text = f"  #{unmatched_seg_indices[0] + 1}-#{unmatched_seg_indices[-1] + 1} [{format_timestamp(new_start)} --> {format_timestamp(new_end)}] {original_text_combined[:60]}"
                log_fp.write(f"{orig_text:<80} | {seg_text:<80}\n")
                log_fp.flush()
        
        elif not unmatched_seg_indices and unmatched_orig_indices:
            # Случай 3: Пропуск в SRT, в оригинале есть текст -> вставить новый сегмент
            if log_fp:
                log_fp.write(f"  СЛУЧАЙ 3: Пропуск в SRT, в оригинале есть текст\n")
                log_fp.write(f"  → Вставляем новый сегмент с текстом из оригинала\n\n")
                log_fp.flush()
            
            # Объединяем текст из оригинала
            original_text_combined = ' '.join([original_lines[idx] for idx in unmatched_orig_indices])
            
            # Вычисляем время посередине между ограничивающими сегментами
            left_seg = segments[left_matched_seg_idx]
            right_seg = segments[right_matched_seg_idx] if right_matched_seg_idx < len(segments) else segments[-1]
            
            mid_time = (left_seg['end'] + right_seg['start']) / 2
            
            # Оцениваем длительность на основе количества слов (примерно 2 слова в секунду)
            word_count = len(original_text_combined.split())
            estimated_duration = word_count / 2.0  # 2 слова в секунду
            
            new_seg = {
                'start': mid_time - estimated_duration / 2,
                'end': mid_time + estimated_duration / 2,
                'text': original_text_combined,
                'improved': True,
                'inserted_from_original': True
            }
            result_segments.append(new_seg)
            
            if log_fp:
                orig_text = f"  #{unmatched_orig_indices[0] + 1}-#{unmatched_orig_indices[-1] + 1} {original_text_combined[:70]}"
                seg_text = f"  (новый) [{format_timestamp(new_seg['start'])} --> {format_timestamp(new_seg['end'])}] {original_text_combined[:60]}"
                log_fp.write(f"{orig_text:<80} | {seg_text:<80}\n")
                log_fp.flush()
        
        elif not unmatched_seg_indices and not unmatched_orig_indices:
            # Случай 4: Пропуск в SRT и в оригинале -> удаляем сегменты (если они есть между границами)
            # На самом деле, если нет несовпавших сегментов и нет неиспользованных строк,
            # то между границами ничего нет, просто переходим к следующей паре
            if log_fp:
                log_fp.write(f"  СЛУЧАЙ 4: Пропуск в SRT и в оригинале\n")
                log_fp.write(f"  → Ничего не делаем (границы уже добавлены)\n\n")
                log_fp.flush()
    
    # Добавляем последний совпавший сегмент
    if matched_seg_indices:
        last_matched_seg_idx = matched_seg_indices[-1]
        # Проверяем, не добавлен ли уже последний сегмент
        if last_matched_seg_idx not in added_seg_indices:
            result_segments.append(segments[last_matched_seg_idx].copy())
            added_seg_indices.add(last_matched_seg_idx)
        
        # Обрабатываем оставшиеся сегменты после последнего совпавшего
        for seg_idx in range(last_matched_seg_idx + 1, len(segments)):
            if seg_idx not in seg_to_orig_map:
                # Несовпавший сегмент - удаляем текст (случай 1)
                new_seg = segments[seg_idx].copy()
                new_seg['text'] = ''
                result_segments.append(new_seg)
                if log_fp:
                    orig_text = f"  (пусто)"
                    seg_text = f"* #{seg_idx + 1} [{format_timestamp(segments[seg_idx]['start'])} --> {format_timestamp(segments[seg_idx]['end'])}] (текст удален)"
                    log_fp.write(f"{orig_text:<80} | {seg_text:<80}\n")
                    log_fp.flush()
    
    if log_fp:
        log_fp.write("\n" + "="*80 + "\n")
        log_fp.write(f"ИТОГО: обработано {len(result_segments)} сегментов\n")
        log_fp.write("="*80 + "\n\n")
        log_fp.flush()
    
    return result_segments


def post_process_with_original(segments: List[Dict], original_text: str, log_file: str = None) -> List[Dict]:
    """
    Постобработка распознанных сегментов с использованием оригинального текста.
    Использует fuzzy matching для точного сопоставления и замены текста на оригинал.
    
    Args:
        segments: Список распознанных сегментов
        original_text: Оригинальный текст песни
        log_file: Опциональный путь к файлу для логирования (если None, логирование отключено)
        
    Returns:
        Улучшенный список сегментов
    """
    log_fp = None
    if log_file:
        try:
            log_fp = open(log_file, 'a', encoding='utf-8')  # Открываем в режиме append
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write("ЛОГ РАБОТЫ post_process_with_original\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.write(f"Всего оригинальных строк: {len([line.strip() for line in original_text.split('\n') if line.strip()])}\n")
            log_fp.write(f"Всего распознанных сегментов: {len(segments)}\n\n")
            log_fp.flush()
        except Exception as e:
            print(f"Предупреждение: не удалось открыть файл лога {log_file}: {e}", file=sys.stderr)
            log_fp = None
    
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
        
        if log_fp:
            log_fp.write(f"\n{'='*80}\n")
            log_fp.write(f"ОРИГИНАЛЬНАЯ СТРОКА #{original_idx + 1}/{len(original_normalized)}\n")
            log_fp.write(f"{'='*80}\n")
            log_fp.write(f"Оригинальный текст: {original_lines[original_idx]}\n")
            log_fp.write(f"Нормализованный: {original_line}\n")
            log_fp.write(f"Количество слов: {len(original_words)}\n")
            log_fp.write(f"Начинаем поиск с сегмента #{segment_idx + 1}\n\n")
            log_fp.flush()
        
        if not original_words:
            original_idx += 1
            continue
        
        # Используем fuzzy matching для поиска лучшего совпадения
        best_match_score = 0.0
        best_match_segment_idx = segment_idx
        best_match_method = None  # 'full', 'partial', 'start'
        
        # Скользящее окно с запаздыванием на 6 позиций
        # Для строк 1-6: окно начинается с 0, для строки 7: окно начинается с сегмента 1, для строки 8: с сегмента 2 и т.д.
        window_start = max(0, original_idx - 6)  # Начало окна (0-based индекс, запаздывание на 6 позиций)
        search_window = 10  # Размер окна
        window_end = min(window_start + search_window, len(segments))  # Конец окна
        
        if log_fp:
            log_fp.write(f"Поиск совпадения в скользящем окне:\n")
            log_fp.write(f"  Строка оригинала #{original_idx + 1}, окно сегментов от #{window_start + 1} до #{window_end}\n\n")
            log_fp.flush()
        
        # Ищем лучшее совпадение в скользящем окне
        for i in range(window_start, window_end):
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
            
            if log_fp:
                log_fp.write(f"  Сегмент #{i + 1}:\n")
                log_fp.write(f"    Распознанный текст: {segments[i]['text']}\n")
                log_fp.write(f"    Нормализованный: {seg_text}\n")
                log_fp.write(f"    Время: {format_timestamp(segments[i]['start'])} --> {format_timestamp(segments[i]['end'])}\n")
                log_fp.write(f"    Оценки:\n")
                log_fp.write(f"      - Полное сравнение (SequenceMatcher): {full_ratio:.3f} ({full_ratio*100:.1f}%)\n")
                log_fp.write(f"      - Совпадение в начале: {start_ratio:.3f} ({start_ratio*100:.1f}%)\n")
                log_fp.write(f"      - Частичное совпадение: {partial_ratio:.3f} ({partial_ratio*100:.1f}%)\n")
                log_fp.write(f"      - Итоговая оценка: {best_score_for_seg:.3f} ({best_score_for_seg*100:.1f}%)\n")
                if best_score_for_seg > best_match_score:
                    log_fp.write(f"    ✓ Новое лучшее совпадение!\n")
                log_fp.write(f"\n")
                log_fp.flush()
            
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
        
        # Всегда используем временные метки из сегмента с наилучшим совпадением (даже если оценка ниже порога)
        # Всегда проверяем финальную схожесть и заменяем текст на оригинальный, если совпадение < 100%
        if best_match_score > 0.0:
            # Есть хотя бы какое-то совпадение - используем временные метки из лучшего сегмента
            seg = segments[best_match_segment_idx].copy()
            
            if log_fp:
                if best_match_score >= 0.48:
                    log_fp.write(f"\nРЕЗУЛЬТАТ: Найдено совпадение!\n")
                else:
                    log_fp.write(f"\nРЕЗУЛЬТАТ: Совпадение ниже порога, но используется лучший сегмент\n")
                log_fp.write(f"  Лучший сегмент: #{best_match_segment_idx + 1}\n")
                log_fp.write(f"  Оценка совпадения: {best_match_score:.3f} ({best_match_score*100:.1f}%)\n")
                if best_match_method:
                    log_fp.write(f"  Метод совпадения: {best_match_method}\n")
                log_fp.flush()
            
            # Всегда проверяем финальную схожесть и заменяем текст, если не 100%
            normalized_seg = normalize_text(seg['text'])
            seg_normalized_words = normalized_seg.split()
            orig_normalized_words = original_normalized[original_idx].split()
            
            # Проверяем финальную схожесть через SequenceMatcher
            final_similarity = difflib.SequenceMatcher(None, seg_normalized_words, orig_normalized_words).ratio()
            
            if log_fp:
                log_fp.write(f"  Финальная проверка схожести:\n")
                log_fp.write(f"    Распознанный текст: {seg['text']}\n")
                log_fp.write(f"    Оригинальный текст: {original_lines[original_idx]}\n")
                log_fp.write(f"    Финальная схожесть: {final_similarity:.3f} ({final_similarity*100:.1f}%)\n")
                log_fp.write(f"    Длина оригинального: {len(orig_normalized_words)} слов\n")
                log_fp.write(f"    Длина распознанного: {len(seg_normalized_words)} слов\n")
                log_fp.flush()
            
            # Заменяем на оригинал если совпадение НЕ 100%
            # Если 100% - распознанный текст уже идеален, не меняем
            # Если меньше 100% - в любом случае меняем на оригинал
            if final_similarity < 1.0:
                # Используем оригинальный текст
                old_text = seg['text']
                seg['text'] = original_lines[original_idx]
                seg['improved'] = True
                seg['match_score'] = final_similarity  # Сохраняем оценку совпадения
                
                # Если схожесть меньше 48%, пересчитываем временные метки
                if best_match_score < 0.48:
                    # Время начала = окончание предыдущего улучшенного сегмента
                    if improved_segments:
                        last_improved = improved_segments[-1]
                        new_start = last_improved['end']
                        if log_fp:
                            log_fp.write(f"  Время начала переназначено: {format_timestamp(seg['start'])} -> {format_timestamp(new_start)}\n")
                    else:
                        new_start = seg['start']  # Используем текущее, если нет предыдущих
                    
                    # Рассчитываем время окончания на основе скорости пения
                    word_count = len(original_words)
                    if improved_segments:
                        # Используем последний улучшенный сегмент для расчета скорости
                        last_improved = improved_segments[-1]
                        last_text = last_improved['text']
                        last_words = normalize_text(last_text).split()
                        if len(last_words) > 0:
                            last_duration = last_improved['end'] - last_improved['start']
                            if last_duration > 0:
                                speed = len(last_words) / last_duration
                                duration = word_count / speed
                                new_end = new_start + duration
                                if log_fp:
                                    log_fp.write(f"    Скорость из предыдущего улучшенного сегмента: {speed:.2f} слов/сек\n")
                                    log_fp.write(f"    Длительность: {duration:.2f} сек\n")
                            else:
                                duration = max(2.0, word_count * 0.5)
                                new_end = new_start + duration
                        else:
                            duration = max(2.0, word_count * 0.5)
                            new_end = new_start + duration
                    else:
                        # Используем лучший сегмент для расчета скорости
                        speed = calculate_singing_speed(segments, best_match_segment_idx, log_fp)
                        if speed and speed > 0:
                            duration = word_count / speed
                            new_end = new_start + duration
                        else:
                            duration = max(2.0, word_count * 0.5)
                            new_end = new_start + duration
                    
                    seg['start'] = new_start
                    seg['end'] = new_end
                    
                    if log_fp:
                        log_fp.write(f"  ✓ ТЕКСТ ЗАМЕНЕН НА ОРИГИНАЛ\n")
                        log_fp.write(f"    Было: {old_text}\n")
                        log_fp.write(f"    Стало: {seg['text']}\n")
                        log_fp.write(f"    Оценка совпадения: {final_similarity:.3f} ({final_similarity*100:.1f}%)\n")
                        log_fp.write(f"    Временные метки (пересчитаны): {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
                else:
                    # Схожесть >= 48% - используем временные метки из лучшего сегмента
                    if log_fp:
                        log_fp.write(f"  ✓ ТЕКСТ ЗАМЕНЕН НА ОРИГИНАЛ\n")
                        log_fp.write(f"    Было: {old_text}\n")
                        log_fp.write(f"    Стало: {seg['text']}\n")
                        log_fp.write(f"    Оценка совпадения: {final_similarity:.3f} ({final_similarity*100:.1f}%)\n")
                        log_fp.write(f"    Временные метки (из лучшего сегмента): {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
            else:
                # 100% совпадение - распознанный текст идеален, не меняем
                if log_fp:
                    log_fp.write(f"  - Текст НЕ заменен (100% совпадение, распознанный текст идеален)\n")
                    log_fp.write(f"    Используется распознанный текст: {seg['text']}\n")
                    log_fp.write(f"    Временные метки (из лучшего сегмента): {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
            
            if log_fp:
                log_fp.flush()
            
            improved_segments.append(seg)
            # После совпадения сразу сдвигаемся к следующему сегменту
            segment_idx = best_match_segment_idx + 1
        else:
            # Если не нашли ни одного совпадения (best_match_score == 0.0), создаем новый сегмент
            # Не нашли совпадение - создаем новый сегмент из оригинала
            if log_fp:
                log_fp.write(f"\nРЕЗУЛЬТАТ: Совпадение НЕ найдено (лучшая оценка: {best_match_score:.3f}, порог: 0.40)\n")
                log_fp.write(f"  Создается новый сегмент из оригинального текста\n")
                log_fp.write(f"  Оригинальный текст: {original_lines[original_idx]}\n")
                log_fp.flush()
            
            # Определяем временные метки для нового сегмента
            word_count = len(original_words)
            
            # Время начала = время окончания предыдущего улучшенного сегмента
            if improved_segments:
                last_seg = improved_segments[-1]
                start_time = last_seg['end']
                if log_fp:
                    log_fp.write(f"  Время начала = время окончания предыдущего улучшенного сегмента: {format_timestamp(start_time)}\n")
            elif window_start < len(segments):
                start_time = segments[window_start]['start']
                if log_fp:
                    log_fp.write(f"  Время начала = время начала первого сегмента в окне #{window_start + 1}: {format_timestamp(start_time)}\n")
            else:
                start_time = 0.0
                if log_fp:
                    log_fp.write(f"  Время начала установлено по умолчанию: {format_timestamp(start_time)}\n")
            
            # Рассчитываем время окончания на основе скорости пения
            if log_fp:
                log_fp.write(f"  Расчет времени окончания на основе скорости пения:\n")
            
            # Используем улучшенные сегменты для расчета скорости (более точно), если есть
            # Иначе используем исходные распознанные сегменты
            if improved_segments and len(improved_segments) >= 1:
                # Берем последний улучшенный сегмент для расчета скорости
                last_improved = improved_segments[-1]
                last_text = last_improved['text']
                last_words = normalize_text(last_text).split()
                if len(last_words) > 0:
                    last_duration = last_improved['end'] - last_improved['start']
                    if last_duration > 0:
                        speed = len(last_words) / last_duration
                        if log_fp:
                            log_fp.write(f"    Скорость из предыдущего улучшенного сегмента: {speed:.2f} слов/сек ({len(last_words)} слов за {last_duration:.2f} сек)\n")
                    else:
                        speed = None
                else:
                    speed = None
            else:
                # Используем сегмент из окна для расчета скорости
                speed_seg_idx = window_start if window_start < len(segments) else (segment_idx if segment_idx < len(segments) else 0)
                speed = calculate_singing_speed(segments, speed_seg_idx, log_fp)
            
            if speed and speed > 0:
                duration = word_count / speed
                end_time = start_time + duration
                if log_fp:
                    log_fp.write(f"    Количество слов: {word_count}\n")
                    log_fp.write(f"    Скорость: {speed:.2f} слов/сек\n")
                    log_fp.write(f"    Длительность: {duration:.2f} сек\n")
                    log_fp.write(f"    Время окончания (рассчитано): {format_timestamp(end_time)}\n")
            else:
                # Если не удалось рассчитать скорость, используем дефолт
                duration = max(2.0, word_count * 0.5)
                end_time = start_time + duration
                if log_fp:
                    log_fp.write(f"    Не удалось рассчитать скорость, используем дефолт (0.5 сек/слово)\n")
                    log_fp.write(f"    Длительность: {duration:.2f} сек\n")
                    log_fp.write(f"    Время окончания: {format_timestamp(end_time)}\n")
            
            new_seg = {
                'start': start_time,
                'end': end_time,
                'text': original_lines[original_idx],
                'added_from_original': True
            }
            
            improved_segments.append(new_seg)
            
            if log_fp:
                duration = end_time - start_time
                log_fp.write(f"  ✓ Новый сегмент добавлен (длительность: {duration:.2f} сек, слов: {word_count})\n")
                log_fp.flush()
            
            segment_idx += 1  # Переходим к следующему сегменту
        
        original_idx += 1
    
    # Добавляем оставшиеся сегменты, которые не были сопоставлены
    if log_fp:
        remaining = len(segments) - segment_idx
        if remaining > 0:
            log_fp.write(f"\n{'='*80}\n")
            log_fp.write(f"Добавление оставшихся {remaining} несопоставленных сегментов\n")
            log_fp.write(f"{'='*80}\n\n")
            log_fp.flush()
    
    while segment_idx < len(segments):
        if log_fp:
            log_fp.write(f"  Сегмент #{segment_idx + 1}: {segments[segment_idx]['text']}\n")
            log_fp.write(f"    Время: {format_timestamp(segments[segment_idx]['start'])} --> {format_timestamp(segments[segment_idx]['end'])}\n\n")
            log_fp.flush()
        improved_segments.append(segments[segment_idx].copy())
        segment_idx += 1
    
    if log_fp:
        log_fp.write(f"\n{'='*80}\n")
        log_fp.write(f"ИТОГИ post_process_with_original\n")
        log_fp.write(f"{'='*80}\n")
        improved_count = sum(1 for seg in improved_segments if seg.get('improved'))
        added_count = sum(1 for seg in improved_segments if seg.get('added_from_original'))
        log_fp.write(f"Всего обработано оригинальных строк: {len(original_lines)}\n")
        log_fp.write(f"Всего сегментов в результате: {len(improved_segments)}\n")
        log_fp.write(f"  - Улучшено (текст заменен на оригинал): {improved_count}\n")
        log_fp.write(f"  - Добавлено из оригинала: {added_count}\n")
        log_fp.write(f"  - Осталось без изменений: {len(improved_segments) - improved_count - added_count}\n")
        log_fp.write(f"\n{'='*80}\n")
        log_fp.close()
        log_fp = None
    
    return improved_segments


def analyze_segment_overlaps(segments: List[Dict], error_file: str) -> None:
    """
    Анализирует сегменты на наличие перекрытий временных меток.
    Выводит найденные перекрытия в файл .err в формате: номер сегмента, время, текст.
    
    Args:
        segments: Список сегментов для анализа
        error_file: Путь к файлу для вывода ошибок (.err)
    """
    if not segments:
        return
    
    try:
        with open(error_file, 'w', encoding='utf-8') as err_fp:
            err_fp.write("АНАЛИЗ ПЕРЕКРЫТИЙ ВРЕМЕННЫХ МЕТОК СЕГМЕНТОВ\n")
            err_fp.write("="*80 + "\n\n")
            
            # Раздел 1: Эталонные сегменты (100% совпадение)
            err_fp.write("ЭТАЛОННЫЕ СЕГМЕНТЫ (100% СОВПАДЕНИЕ)\n")
            err_fp.write("-" * 80 + "\n\n")
            
            reference_segments = []
            for i, seg in enumerate(segments):
                if seg.get('improved', False) and seg.get('match_score', 0.0) >= 1.0:
                    reference_segments.append((i + 1, seg))
            
            if reference_segments:
                for seg_num, seg in reference_segments:
                    err_fp.write(f"Сегмент #{seg_num}:\n")
                    err_fp.write(f"  Время: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
                    err_fp.write(f"  Текст: {seg['text']}\n")
                    err_fp.write(f"  Оценка совпадения: {seg.get('match_score', 0.0):.3f} (100.0%)\n")
                    err_fp.write("\n")
                err_fp.write(f"Всего эталонных сегментов: {len(reference_segments)}\n")
            else:
                err_fp.write("Эталонные сегменты (100% совпадение) не найдены.\n")
            
            err_fp.write("\n" + "="*80 + "\n\n")
            
            # Раздел 2: Перекрытия
            err_fp.write("ПЕРЕКРЫТИЯ ВРЕМЕННЫХ МЕТОК\n")
            err_fp.write("-" * 80 + "\n\n")
            
            overlaps_found = False
            
            # Проверяем все пары соседних сегментов
            for i in range(len(segments) - 1):
                current_seg = segments[i]
                next_seg = segments[i + 1]
                
                current_start = current_seg['start']
                current_end = current_seg['end']
                next_start = next_seg['start']
                next_end = next_seg['end']
                
                # Перекрытие: end текущего > start следующего ИЛИ start текущего >= start следующего
                has_overlap = (current_end > next_start) or (current_start >= next_start)
                
                if has_overlap:
                    overlaps_found = True
                    err_fp.write(f"ПЕРЕКРЫТИЕ: Сегмент #{i + 1} и Сегмент #{i + 2}\n")
                    err_fp.write(f"  Сегмент #{i + 1}:\n")
                    err_fp.write(f"    Время: {format_timestamp(current_start)} --> {format_timestamp(current_end)}\n")
                    err_fp.write(f"    Текст: {current_seg['text']}\n")
                    err_fp.write(f"  Сегмент #{i + 2}:\n")
                    err_fp.write(f"    Время: {format_timestamp(next_start)} --> {format_timestamp(next_end)}\n")
                    err_fp.write(f"    Текст: {next_seg['text']}\n")
                    if current_end > next_start:
                        err_fp.write(f"  Проблема: end сегмента #{i + 1} ({format_timestamp(current_end)}) > start сегмента #{i + 2} ({format_timestamp(next_start)})\n")
                    if current_start >= next_start:
                        err_fp.write(f"  Проблема: start сегмента #{i + 1} ({format_timestamp(current_start)}) >= start сегмента #{i + 2} ({format_timestamp(next_start)})\n")
                    err_fp.write("\n")
            
            if not overlaps_found:
                err_fp.write("Перекрытия не найдены. Все сегменты корректны.\n")
            else:
                err_fp.write(f"\nВсего найдено перекрытий: {sum(1 for i in range(len(segments) - 1) if (segments[i]['end'] > segments[i+1]['start']) or (segments[i]['start'] >= segments[i+1]['start']))}\n")
            
    except Exception as e:
        print(f"Предупреждение: не удалось сохранить анализ перекрытий в {error_file}: {e}", file=sys.stderr)


def normalize_segment_times(segments: List[Dict], log_file: str = None) -> List[Dict]:
    """
    Нормализует временные метки сегментов, используя эталонный сегмент (100% совпадение).
    Исправляет перекрытия между соседними сегментами.
    
    Args:
        segments: Список сегментов после post_process_with_original
        log_file: Опциональный путь к файлу для логирования
        
    Returns:
        Список сегментов с нормализованными временными метками
    """
    log_fp = None
    if log_file:
        try:
            log_fp = open(log_file, 'a', encoding='utf-8')
            log_fp.write("\n" + "="*80 + "\n")
            log_fp.write("ЛОГ РАБОТЫ normalize_segment_times\n")
            log_fp.write("="*80 + "\n\n")
            log_fp.flush()
        except Exception as e:
            print(f"Предупреждение: не удалось открыть файл лога {log_file}: {e}", file=sys.stderr)
            log_fp = None
    
    if not segments:
        if log_fp:
            log_fp.write("Список сегментов пуст, нормализация не требуется\n")
            log_fp.close()
        return segments
    
    # Создаем копию сегментов для работы
    normalized_segments = [seg.copy() for seg in segments]
    
    # Ищем первый эталонный сегмент (100% совпадение)
    reference_idx = None
    for i, seg in enumerate(normalized_segments):
        if seg.get('improved', False) and seg.get('match_score', 0.0) >= 1.0:
            reference_idx = i
            break
    
    if reference_idx is None:
        if log_fp:
            log_fp.write("Эталонный сегмент (100% совпадение) не найден, нормализация не выполняется\n")
            log_fp.close()
        return normalized_segments
    
    reference_seg = normalized_segments[reference_idx]
    if log_fp:
        log_fp.write(f"Найден эталонный сегмент #{reference_idx + 1}:\n")
        log_fp.write(f"  Текст: {reference_seg['text']}\n")
        log_fp.write(f"  Оценка совпадения: {reference_seg.get('match_score', 0.0):.3f} (100.0%)\n")
        log_fp.write(f"  Временные метки: {format_timestamp(reference_seg['start'])} --> {format_timestamp(reference_seg['end'])}\n")
        log_fp.write(f"  Эталон не изменяется\n\n")
        log_fp.flush()
    
    # Обработка вниз от эталона (к началу списка)
    # Сохраняем исходные временные метки для правильной проверки перекрытий
    original_times = [(seg['start'], seg['end']) for seg in normalized_segments]
    
    if log_fp:
        log_fp.write("Обработка сегментов ВНИЗ от эталона (к началу):\n")
        log_fp.write("-" * 80 + "\n")
    
    for i in range(reference_idx - 1, -1, -1):
        current_seg = normalized_segments[i]
        next_seg = normalized_segments[i + 1]
        
        # Используем исходные временные метки для проверки перекрытия
        current_orig_start, current_orig_end = original_times[i]
        next_orig_start, next_orig_end = original_times[i + 1]
        
        # Проверяем перекрытие: есть если end > start ИЛИ start >= start (перекрытие начала)
        # Перекрытие есть если: end текущего > start следующего ИЛИ start текущего >= start следующего
        has_overlap = (current_orig_end > next_orig_start) or (current_orig_start >= next_orig_start)
        
        if has_overlap:
            # Есть перекрытие - исправляем
            original_duration = current_orig_end - current_orig_start
            new_end = next_seg['start']  # Время окончания = время начала следующего (уже исправленного)
            new_start = new_end - original_duration
            
            if log_fp:
                log_fp.write(f"\nСегмент #{i + 1}:\n")
                log_fp.write(f"  Текст: {current_seg['text']}\n")
                log_fp.write(f"  Было (исходное): {format_timestamp(current_orig_start)} --> {format_timestamp(current_orig_end)}\n")
                log_fp.write(f"  Сегмент #{i + 2} (исходное): {format_timestamp(next_orig_start)} --> {format_timestamp(next_orig_end)}\n")
                if current_orig_end > next_orig_start:
                    log_fp.write(f"  Перекрытие: end текущего ({format_timestamp(current_orig_end)}) > start следующего ({format_timestamp(next_orig_start)})\n")
                if current_orig_start >= next_orig_start:
                    log_fp.write(f"  Перекрытие: start текущего ({format_timestamp(current_orig_start)}) >= start следующего ({format_timestamp(next_orig_start)})\n")
                log_fp.write(f"  Исходная длительность: {original_duration:.3f} сек\n")
            
            current_seg['end'] = new_end
            current_seg['start'] = new_start
            
            if log_fp:
                log_fp.write(f"  Стало: {format_timestamp(current_seg['start'])} --> {format_timestamp(current_seg['end'])}\n")
                log_fp.write(f"  ✓ Исправлено (end теперь равен start следующего сегмента)\n")
        else:
            if log_fp:
                log_fp.write(f"\nСегмент #{i + 1}:\n")
                log_fp.write(f"  Текст: {current_seg['text']}\n")
                log_fp.write(f"  Время (исходное): {format_timestamp(current_orig_start)} --> {format_timestamp(current_orig_end)}\n")
                log_fp.write(f"  Сегмент #{i + 2} (исходное): {format_timestamp(next_orig_start)} --> {format_timestamp(next_orig_end)}\n")
                if current_orig_end == next_orig_start:
                    log_fp.write(f"  Перекрытия нет (end={format_timestamp(current_orig_end)} == start={format_timestamp(next_orig_start)}, это нормально)\n")
                else:
                    log_fp.write(f"  Перекрытия нет (end={format_timestamp(current_orig_end)} < start={format_timestamp(next_orig_start)} и start={format_timestamp(current_orig_start)} < start={format_timestamp(next_orig_start)})\n")
                log_fp.write(f"  ✓ Оставлено без изменений\n")
    
    if log_fp:
        log_fp.write("\n" + "-" * 80 + "\n")
        log_fp.write("Обработка сегментов ВВЕРХ от эталона (к концу):\n")
        log_fp.write("-" * 80 + "\n")
    
    # Обработка вверх от эталона (к концу списка)
    for i in range(reference_idx, len(normalized_segments) - 1):
        current_seg = normalized_segments[i]
        next_seg = normalized_segments[i + 1]
        
        # Проверяем перекрытие (end > start означает перекрытие, end == start - нормально)
        if current_seg['end'] > next_seg['start']:
            # Есть перекрытие - исправляем текущий сегмент
            original_duration = current_seg['end'] - current_seg['start']
            new_end = next_seg['start']  # Время окончания = время начала следующего
            new_start = new_end - original_duration
            
            if log_fp:
                log_fp.write(f"\nСегмент #{i + 1}:\n")
                log_fp.write(f"  Текст: {current_seg['text']}\n")
                log_fp.write(f"  Было: {format_timestamp(current_seg['start'])} --> {format_timestamp(current_seg['end'])}\n")
                log_fp.write(f"  Перекрытие с сегментом #{i + 2} (end={format_timestamp(current_seg['end'])} > start={format_timestamp(next_seg['start'])})\n")
                log_fp.write(f"  Исходная длительность: {original_duration:.3f} сек\n")
            
            current_seg['end'] = new_end
            current_seg['start'] = new_start
            
            if log_fp:
                log_fp.write(f"  Стало: {format_timestamp(current_seg['start'])} --> {format_timestamp(current_seg['end'])}\n")
                log_fp.write(f"  ✓ Исправлено (end теперь равен start следующего сегмента)\n")
        else:
            if log_fp:
                log_fp.write(f"\nСегмент #{i + 1}:\n")
                log_fp.write(f"  Текст: {current_seg['text']}\n")
                log_fp.write(f"  Время: {format_timestamp(current_seg['start'])} --> {format_timestamp(current_seg['end'])}\n")
                if current_seg['end'] == next_seg['start']:
                    log_fp.write(f"  Перекрытия нет (end={format_timestamp(current_seg['end'])} == start={format_timestamp(next_seg['start'])}, это нормально)\n")
                else:
                    log_fp.write(f"  Перекрытия нет (end={format_timestamp(current_seg['end'])} < start={format_timestamp(next_seg['start'])})\n")
                log_fp.write(f"  ✓ Оставлено без изменений\n")
    
    if log_fp:
        log_fp.write("\n" + "="*80 + "\n")
        log_fp.write(f"ИТОГО: нормализовано {len(normalized_segments)} сегментов\n")
        log_fp.write("="*80 + "\n\n")
        log_fp.close()
    
    return normalized_segments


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
        description='Создание SRT субтитров из MP4 видео или WAV аудио с проверкой текста'
    )
    parser.add_argument('video', nargs='?', help='Путь к MP4 файлу с видео (опционально, если используется --audio)')
    parser.add_argument('lyrics', help='Путь к TXT файлу с текстом песни')
    parser.add_argument('output', help='Путь для выходного SRT файла')
    parser.add_argument(
        '--audio',
        '--wav',
        dest='audio',
        help='Путь к WAV файлу с аудио (если указан, используется вместо извлечения из MP4)'
    )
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
    parser.add_argument(
        '--device',
        choices=['auto', 'cuda', 'cpu'],
        default='auto',
        help='Устройство для обработки: auto (автоматически), cuda (GPU), cpu (CPU). По умолчанию: auto'
    )
    parser.add_argument(
        '--log',
        action='store_true',
        help='Сохранить распознанный текст до постобработки в .tmp файл для отладки'
    )
    parser.add_argument(
        '--extract-vocals',
        '--vocals',
        dest='extract_vocals',
        action='store_true',
        help='Извлечь вокал из аудио перед распознаванием (использует Demucs). Требует установки: pip install demucs'
    )
    
    args = parser.parse_args()
    
    # Проверяем, что указан либо video, либо --audio
    if not args.audio and not args.video:
        print("Ошибка: необходимо указать либо MP4 файл, либо WAV файл через --audio", file=sys.stderr)
        sys.exit(1)
    
    # Проверяем существование входных файлов
    if args.audio:
        if not os.path.exists(args.audio):
            print(f"Ошибка: файл {args.audio} не найден", file=sys.stderr)
            sys.exit(1)
        audio_file = args.audio
        is_temp_audio = False  # Не удаляем переданный файл
    else:
        if not os.path.exists(args.video):
            print(f"Ошибка: файл {args.video} не найден", file=sys.stderr)
            sys.exit(1)
        # Временный файл для аудио
        audio_file = Path(args.video).stem + '_temp.wav'
        is_temp_audio = True
    
    if not os.path.exists(args.lyrics):
        print(f"Ошибка: файл {args.lyrics} не найден", file=sys.stderr)
        sys.exit(1)
    
    # Читаем оригинальный текст заранее (нужен для initial_prompt)
    original_text = read_lyrics(args.lyrics)
    
    try:
        # Шаг 1: Извлечение аудио (только если не указан --audio)
        vocals_audio_file = None
        is_temp_vocals = False
        original_audio_file = None  # Сохраняем путь к исходному файлу до извлечения вокала
        
        if not args.audio:
            if not extract_audio(args.video, audio_file):
                sys.exit(1)
        else:
            print(f"Используется WAV файл: {audio_file}")
        
        # Шаг 1.5: Извлечение вокала (если указан --extract-vocals)
        if args.extract_vocals:
            original_audio_file = audio_file  # Сохраняем исходный файл
            vocals_output = Path(audio_file).stem + '_vocals.wav'
            vocals_audio_file = extract_vocals(audio_file, vocals_output)
            
            if not vocals_audio_file:
                print("Ошибка: не удалось извлечь вокал. Продолжаем с исходным аудио...", file=sys.stderr)
                vocals_audio_file = None  # Не используем вокал
            else:
                # Используем вокал для дальнейшей обработки
                audio_file = vocals_audio_file
                is_temp_vocals = True  # Флаг для удаления временного файла с вокалом
        
        # Подготовка initial_prompt из первой строки текста
        initial_prompt = None
        if args.use_prompt:
            # Берем только первую строку текста
            prompt_lines = original_text.split('\n')[:1]  # Первая строка
            initial_prompt = ' '.join([line.strip() for line in prompt_lines if line.strip()])
            print(f"Подготовлен initial_prompt из первой строки текста ({len(initial_prompt)} символов)...")
        
        # Шаг 2: Распознавание речи с улучшенными параметрами
        segments = transcribe_audio(
            audio_file,
            language='ru',
            model_size=args.model,
            initial_prompt=initial_prompt,
            beam_size=args.beam_size,
            best_of=args.best_of,
            condition_on_previous_text=True,
            word_timestamps=True,
            no_speech_threshold=args.no_speech_threshold,
            device=args.device
        )
        
        # Сохраняем распознанный текст до постобработки (для отладки)
        if args.log:
            log_file_path = Path(args.output).with_suffix('.tmp')
            try:
                with open(log_file_path, 'w', encoding='utf-8') as log_fp:
                    log_fp.write("="*80 + "\n")
                    log_fp.write("РАСПОЗНАННЫЙ ТЕКСТ ДО ПОСТОБРАБОТКИ\n")
                    log_fp.write("="*80 + "\n\n")
                    
                    # Информация о промпте
                    log_fp.write("="*80 + "\n")
                    log_fp.write("ПРОМПТ ДЛЯ WHISPER (initial_prompt)\n")
                    log_fp.write("="*80 + "\n\n")
                    if initial_prompt:
                        log_fp.write(f"Используется промпт (длина: {len(initial_prompt)} символов):\n")
                        log_fp.write("-"*80 + "\n")
                        log_fp.write(f"{initial_prompt}\n")
                        log_fp.write("-"*80 + "\n\n")
                    else:
                        log_fp.write("Промпт НЕ используется (--use-prompt не указан)\n\n")
                    
                    log_fp.write("="*80 + "\n")
                    log_fp.write("РАСПОЗНАННЫЕ СЕГМЕНТЫ\n")
                    log_fp.write("="*80 + "\n\n")
                    log_fp.write(f"Всего распознано сегментов: {len(segments)}\n\n")
                    
                    for i, seg in enumerate(segments, 1):
                        log_fp.write(f"{'='*80}\n")
                        log_fp.write(f"СЕГМЕНТ #{i}/{len(segments)}\n")
                        log_fp.write(f"{'='*80}\n")
                        log_fp.write(f"Время: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
                        log_fp.write(f"Длительность: {seg['end'] - seg['start']:.3f} сек\n")
                        log_fp.write(f"Текст: {seg['text']}\n")
                        log_fp.write(f"\n")
                    
                    log_fp.write("="*80 + "\n")
                    log_fp.write("ПОЛНЫЙ ТЕКСТ (все сегменты объединены):\n")
                    log_fp.write("="*80 + "\n\n")
                    full_text = '\n'.join([seg['text'] for seg in segments])
                    log_fp.write(full_text)
                    log_fp.write("\n\n")
                    
                print(f"Распознанный текст сохранен в: {log_file_path}")
            except Exception as e:
                print(f"Предупреждение: не удалось сохранить лог в {log_file_path}: {e}", file=sys.stderr)
        
        # Шаг 2.5: Постобработка с использованием оригинального текста
        print("Постобработка с использованием оригинального текста...")
        log_file_path = None
        if args.log:
            log_file_path = Path(args.output).with_suffix('.tmp')
        # segments = post_process_with_original(segments, original_text, log_file=log_file_path)
        # segments = post_process_with_original2(segments, original_text, log_file=log_file_path)
        # segments = post_process_with_original3(segments, original_text, log_file=log_file_path)
        segments, seg_to_orig_map, used_original_indices = post_process_with_original4(segments, original_text, log_file=log_file_path)
        
        # Обработка плохо распознанных сегментов и пропусков
        segments = fix_unmatched_segments(segments, original_text, seg_to_orig_map, used_original_indices, log_file=log_file_path)
        improved_count = sum(1 for seg in segments if seg.get('improved') or seg.get('added_from_original'))
        if improved_count > 0:
            print(f"Улучшено {improved_count} сегментов на основе оригинального текста")
        
        # Шаг 2.5.5: Анализ перекрытий временных меток сегментов
        print("Анализ перекрытий временных меток сегментов...")
        error_file_path = Path(args.output).with_suffix('.err')
        analyze_segment_overlaps(segments, error_file_path)
        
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
        # Удаляем временные файлы
        # Удаляем файл с вокалом (если был создан)
        if is_temp_vocals and not args.keep_audio and vocals_audio_file and os.path.exists(vocals_audio_file):
            os.remove(vocals_audio_file)
            print(f"\nВременный файл с вокалом {vocals_audio_file} удален")
            
            # Также удаляем директорию separated, созданную Demucs
            separated_dir = Path(vocals_audio_file).parent / 'separated'
            if separated_dir.exists():
                try:
                    shutil.rmtree(separated_dir)
                    print(f"Директория {separated_dir} удалена")
                except Exception as e:
                    print(f"Предупреждение: не удалось удалить {separated_dir}: {e}", file=sys.stderr)
        
        # Удаляем исходный временный аудио файл (если он был создан из MP4)
        # Удаляем его только если был извлечен вокал (иначе вокал стал основным файлом)
        if is_temp_audio and not args.keep_audio and original_audio_file and os.path.exists(original_audio_file):
            # Удаляем исходный файл только если был создан вокал
            if is_temp_vocals:
                os.remove(original_audio_file)
                print(f"\nВременный файл {original_audio_file} удален")
        elif is_temp_audio and not args.keep_audio and not is_temp_vocals and os.path.exists(audio_file):
            # Если вокал не извлекался, удаляем обычный временный файл
            os.remove(audio_file)
            print(f"\nВременный файл {audio_file} удален")


if __name__ == '__main__':
    main()

