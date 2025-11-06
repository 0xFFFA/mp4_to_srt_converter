#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Great Equalizer - Коррекция временных меток SRT файла на основе эталонных сегментов.

Скрипт исправляет перекрытия временных меток в SRT файле, используя эталонные сегменты
из .err файла. Коррекция выполняется слева направо между эталонными сегментами.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import List, Dict, Tuple, Optional


def format_timestamp(seconds: float) -> str:
    """Форматирует время в формат SRT (HH:MM:SS,mmm)."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds % 1) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def parse_timestamp(timestamp_str: str) -> float:
    """Парсит время из формата SRT (HH:MM:SS,mmm) в секунды."""
    # Формат: HH:MM:SS,mmm
    parts = timestamp_str.strip().replace(',', ':').split(':')
    if len(parts) == 4:
        hours, minutes, seconds, millis = map(int, parts)
        return hours * 3600 + minutes * 60 + seconds + millis / 1000.0
    return 0.0


def parse_srt_file(srt_path: Path) -> List[Dict]:
    """
    Парсит SRT файл и возвращает список сегментов.
    
    Returns:
        List[Dict] с ключами: 'number', 'start', 'end', 'text'
    """
    segments = []
    
    with open(srt_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Разделяем на блоки по пустым строкам
    blocks = re.split(r'\n\s*\n', content.strip())
    
    for block in blocks:
        lines = block.strip().split('\n')
        if len(lines) < 3:
            continue
        
        # Первая строка - номер сегмента
        try:
            seg_num = int(lines[0].strip())
        except ValueError:
            continue
        
        # Вторая строка - временные метки
        time_line = lines[1].strip()
        time_match = re.match(r'(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})', time_line)
        if not time_match:
            continue
        
        start_time = parse_timestamp(time_match.group(1))
        end_time = parse_timestamp(time_match.group(2))
        
        # Остальные строки - текст
        text = '\n'.join(lines[2:]).strip()
        
        segments.append({
            'number': seg_num,
            'start': start_time,
            'end': end_time,
            'text': text
        })
    
    return segments


def parse_reference_segments(err_path: Path) -> List[Dict]:
    """
    Парсит .err файл и извлекает эталонные сегменты.
    
    Формат в файле:
    Сегмент #N:
      Время: HH:MM:SS,mmm --> HH:MM:SS,mmm
      Текст: ...
      Оценка совпадения: X.XXX (100.0%)
    
    Returns:
        List[Dict] с ключами: 'number', 'start', 'end', 'text', 'is_reference'
    """
    reference_segments = []
    
    if not err_path.exists():
        return reference_segments
    
    with open(err_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Ищем раздел "ЭТАЛОННЫЕ СЕГМЕНТЫ"
    # Ищем начало раздела и захватываем все до следующего раздела (====) или конца файла
    ref_match = re.search(r'ЭТАЛОННЫЕ СЕГМЕНТЫ[^\n]*\n-+\n\n(.*?)(?=\n=+\n|$)', content, re.DOTALL)
    if not ref_match:
        return reference_segments
    
    ref_section = ref_match.group(1)
    
    # Парсим каждый сегмент (формат может быть с двоеточием или без: "Сегмент #1:" или "Сегмент #1")
    # Паттерн ищет: Сегмент #N или Сегмент #N:, затем Время: и Текст:
    # Текст может быть на нескольких строках, заканчивается перед следующей строкой "Сегмент" или "Оценка"
    seg_pattern = r'Сегмент #(\d+):?\s*\n\s*Время:\s*(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})\s*\n\s*Текст:\s*(.*?)(?=\s*\n\s*(?:Сегмент|Оценка|Всего|$))'
    
    for match in re.finditer(seg_pattern, ref_section, re.MULTILINE | re.DOTALL):
        seg_num = int(match.group(1))
        start_time = parse_timestamp(match.group(2))
        end_time = parse_timestamp(match.group(3))
        text = match.group(4).strip()
        
        # Убираем лишние пробелы и переносы строк из текста
        text = ' '.join(text.split())
        
        reference_segments.append({
            'number': seg_num,
            'start': start_time,
            'end': end_time,
            'text': text,
            'is_reference': True
        })
    
    return reference_segments


def find_overlaps(segments: List[Dict]) -> List[Tuple[int, int]]:
    """
    Находит перекрытия между соседними сегментами.
    
    Returns:
        List[Tuple[int, int]] - пары индексов сегментов с перекрытиями
    """
    overlaps = []
    
    for i in range(len(segments) - 1):
        current_seg = segments[i]
        next_seg = segments[i + 1]
        
        # Перекрытие: end > start следующего ИЛИ start >= start следующего
        if (current_seg['end'] > next_seg['start']) or (current_seg['start'] >= next_seg['start']):
            overlaps.append((i, i + 1))
    
    return overlaps


def correct_segments_between_references(
    segments: List[Dict],
    start_ref_idx: Optional[int],
    end_ref_idx: Optional[int],
    error_log: List[str]
) -> bool:
    """
    Корректирует сегменты между двумя эталонными сегментами.
    
    Args:
        segments: Список всех сегментов
        start_ref_idx: Индекс начала диапазона (None если начало текста)
        end_ref_idx: Индекс конца диапазона (None если конец текста)
        error_log: Список для записи ошибок
        
    Returns:
        True если коррекция успешна, False если есть ошибки
    """
    # Определяем диапазон для коррекции
    if start_ref_idx is None:
        start_idx = 0
        start_ref_end = 0.0  # Начало текста
    else:
        start_idx = start_ref_idx + 1
        start_ref_end = segments[start_ref_idx]['end']
    
    if end_ref_idx is None:
        end_idx = len(segments) - 1
        end_ref_start = float('inf')  # Конец текста
    else:
        end_idx = end_ref_idx - 1
        end_ref_start = segments[end_ref_idx]['start']
    
    # Проверяем, что диапазон валиден
    if start_idx > end_idx:
        return True  # Нет сегментов для коррекции
    
    # Сохраняем исходные длительности для всех сегментов в диапазоне
    original_durations = []
    for i in range(start_idx, end_idx + 1):
        original_durations.append(segments[i]['end'] - segments[i]['start'])
    
    # Корректируем слева направо
    for i in range(start_idx, end_idx + 1):
        current_seg = segments[i]
        duration_idx = i - start_idx
        original_duration = original_durations[duration_idx]
        
        # Определяем время начала текущего сегмента
        if i == start_idx:
            # Первый сегмент в диапазоне - начинается после предыдущего эталона
            new_start = start_ref_end
        else:
            # Начинается после окончания предыдущего сегмента
            prev_seg = segments[i - 1]
            new_start = prev_seg['end']
        
        # Определяем время окончания
        if i == end_idx:
            # Последний сегмент в диапазоне
            if end_ref_idx is None:
                # Конец текста - используем исходное время окончания, если оно больше new_start
                new_end = max(current_seg['end'], new_start + original_duration)
            else:
                # Должен заканчиваться до следующего эталона
                new_end = min(end_ref_start, new_start + original_duration)
                
                # Проверяем, что помещается
                if new_end < new_start + original_duration:
                    # Не помещается - ошибка
                    error_log.append(
                        f"ОШИБКА: Сегмент #{current_seg['number']} не помещается между эталонами. "
                        f"Требуемая длительность: {original_duration:.3f} сек, "
                        f"Доступно: {new_end - new_start:.3f} сек (от {format_timestamp(new_start)} до {format_timestamp(end_ref_start)})"
                    )
                    return False
        else:
            # Не последний сегмент - сначала проверяем перекрытие со следующим
            next_seg = segments[i + 1]
            new_end = min(next_seg['start'], new_start + original_duration)
            
            # Проверяем, что не перекрывает следующий эталон
            if new_end > end_ref_start:
                error_log.append(
                    f"ОШИБКА: Сегмент #{current_seg['number']} после коррекции перекрывает следующий эталонный сегмент. "
                    f"End сегмента: {format_timestamp(new_end)}, "
                    f"Start эталона: {format_timestamp(end_ref_start)}"
                )
                return False
        
        # Применяем коррекцию
        current_seg['start'] = new_start
        current_seg['end'] = new_end
    
    return True


def main():
    parser = argparse.ArgumentParser(
        description='Great Equalizer - Коррекция временных меток SRT файла на основе эталонных сегментов'
    )
    parser.add_argument('srt_file', help='Путь к входному SRT файлу')
    parser.add_argument('err_file', help='Путь к .err файлу с эталонными сегментами')
    parser.add_argument('-o', '--output', help='Путь к выходному SRT файлу (по умолчанию: исходный_файл_corrected.srt)')
    
    args = parser.parse_args()
    
    srt_path = Path(args.srt_file)
    err_path = Path(args.err_file)
    
    if not srt_path.exists():
        print(f"Ошибка: SRT файл не найден: {srt_path}", file=sys.stderr)
        sys.exit(1)
    
    if not err_path.exists():
        print(f"Ошибка: .err файл не найден: {err_path}", file=sys.stderr)
        sys.exit(1)
    
    # Определяем выходной файл
    if args.output:
        output_path = Path(args.output)
    else:
        output_path = srt_path.parent / f"{srt_path.stem}_corrected{srt_path.suffix}"
    
    # Парсим SRT файл
    print(f"Чтение SRT файла: {srt_path}")
    segments = parse_srt_file(srt_path)
    print(f"Загружено сегментов: {len(segments)}")
    
    # Парсим эталонные сегменты
    print(f"Чтение эталонных сегментов: {err_path}")
    reference_segments = parse_reference_segments(err_path)
    print(f"Найдено эталонных сегментов: {len(reference_segments)}")
    
    if not reference_segments:
        print("Предупреждение: эталонные сегменты не найдены. Коррекция не будет выполнена.", file=sys.stderr)
        sys.exit(1)
    
    # Выводим найденные эталонные сегменты для отладки
    print("Эталонные сегменты:")
    for ref in reference_segments:
        print(f"  Сегмент #{ref['number']}: {format_timestamp(ref['start'])} --> {format_timestamp(ref['end'])}")
    
    # Создаем словарь эталонных сегментов по номеру
    ref_by_number = {ref['number']: ref for ref in reference_segments}
    
    # Создаем список индексов эталонных сегментов в исходном списке
    ref_indices = []
    for i, seg in enumerate(segments):
        if seg['number'] in ref_by_number:
            # Обновляем временные метки из эталонного сегмента
            ref = ref_by_number[seg['number']]
            print(f"Обновление сегмента #{seg['number']}: {format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])} -> {format_timestamp(ref['start'])} --> {format_timestamp(ref['end'])}")
            seg['start'] = ref['start']
            seg['end'] = ref['end']
            ref_indices.append(i)
    
    ref_indices.sort()
    
    # Файл для ошибок
    error_file_path = Path('great_equalizer.err')
    error_log = []
    
    # Корректируем сегменты между эталонными
    print("Выполнение коррекции...")
    
    # Специальный случай: начало текста (если сегмент #1 указан в эталонах)
    has_segment_1 = False
    if ref_indices and segments[ref_indices[0]]['number'] == 1:
        has_segment_1 = True
        # Сегмент #1 уже скорректирован из эталона, коррекция от #1 до следующего эталона
        if len(ref_indices) > 1:
            # Корректируем от сегмента #1 до следующего эталона
            start_ref_idx = ref_indices[0]
            end_ref_idx = ref_indices[1]
            success = correct_segments_between_references(segments, start_ref_idx, end_ref_idx, error_log)
            if not success:
                print(f"Ошибка при коррекции от сегмента #1 до эталона #{segments[end_ref_idx]['number']}", file=sys.stderr)
    
    # Корректируем между остальными эталонными сегментами
    start_idx = 1 if has_segment_1 else 0
    for i in range(start_idx, len(ref_indices) - 1):
        start_ref_idx = ref_indices[i]
        end_ref_idx = ref_indices[i + 1]
        
        success = correct_segments_between_references(segments, start_ref_idx, end_ref_idx, error_log)
        if not success:
            print(f"Ошибка при коррекции между эталонами #{segments[start_ref_idx]['number']} и #{segments[end_ref_idx]['number']}", file=sys.stderr)
    
    # Специальный случай: после последнего эталона
    if ref_indices:
        last_ref_idx = ref_indices[-1]
        success = correct_segments_between_references(segments, last_ref_idx, None, error_log)
        if not success:
            print(f"Ошибка при коррекции после последнего эталона #{segments[last_ref_idx]['number']}", file=sys.stderr)
    
    # Сохраняем ошибки в файл
    if error_log:
        with open(error_file_path, 'w', encoding='utf-8') as f:
            f.write("ОШИБКИ GREAT EQUALIZER\n")
            f.write("="*80 + "\n\n")
            for error in error_log:
                f.write(error + "\n\n")
        print(f"Обнаружены ошибки. См. файл: {error_file_path}", file=sys.stderr)
    else:
        # Удаляем файл ошибок, если он существовал
        if error_file_path.exists():
            error_file_path.unlink()
    
    # Сохраняем исправленный SRT файл
    print(f"Сохранение исправленного SRT файла: {output_path}")
    with open(output_path, 'w', encoding='utf-8') as f:
        for seg in segments:
            f.write(f"{seg['number']}\n")
            f.write(f"{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}\n")
            f.write(f"{seg['text']}\n\n")
    
    print("Готово!")


if __name__ == '__main__':
    main()

