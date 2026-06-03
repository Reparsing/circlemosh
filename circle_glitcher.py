#!/usr/bin/env python3
import os
import sys
import argparse
import subprocess
import wave
import random
import time
import requests
import numpy as np
import cv2
from dotenv import load_dotenv

# Reconfigure stdout and stderr to use UTF-8 to prevent encoding errors on Windows
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

# Load environment variables from .env file
load_dotenv()

BANNER = """
\033[95m ██████╗██╗██████╗  ██████╗██╗     ███████╗ █████╗ ██████╗ 
██╔════╝██║██╔══██╗██╔════╝██║     ██╔════╝██╔══██╗██╔══██╗
██║     ██║██████╔╝██║     ██║     █████╗  ███████║██║  ██║
██║     ██║██╔══██╗██║     ██║     ██╔══╝  ██╔══██║██║  ██║
╚██████╗██║██║  ██║╚██████╗███████╗███████╗██║  ██║██████╔╝
 ╚══════╝╚═╝╚═╝  ╚═╝ ╚══════╝╚══════╝╚══════╝╚═╝  ╚═╝╚══════╝\033[0m
          \033[96m★ TELEGRAM BOT DATAMOSH LISTENER ★\033[0m
"""

# Parse time intervals string
def parse_intervals(intervals_str):
    intervals = []
    if not intervals_str or intervals_str.strip() == "":
        return intervals
    parts = intervals_str.split(',')
    for part in parts:
        part = part.strip()
        if '-' in part:
            subparts = part.split('-')
            if len(subparts) == 2:
                try:
                    start = float(subparts[0].strip())
                    end = float(subparts[1].strip())
                    if start < end:
                        intervals.append((start, end))
                    else:
                        print(f"\033[93m⚠️ Внимание: Интервал {part} пропущен, так как начало >= конца.\033[0m")
                except ValueError:
                    print(f"\033[93m⚠️ Внимание: Не удалось распознать интервал {part}.\033[0m")
        else:
            try:
                val = float(part)
                # single number means 1-second glitch from that point
                intervals.append((val, val + 1.0))
            except ValueError:
                print(f"\033[93m⚠️ Внимание: Не удалось распознать интервал {part}.\033[0m")
    return intervals


# Check if time is in intervals
def is_in_intervals(t, intervals):
    for start, end in intervals:
        if start <= t <= end:
            return True
    return False


def get_video_metadata(path):
    """
    Retrieves the exact duration and frame rate of the video using ffprobe,
    falling back to OpenCV if ffprobe fails.
    """
    duration = None
    fps = None
    
    try:
        # Try to get duration using ffprobe
        cmd_dur = [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', path
        ]
        res_dur = subprocess.run(cmd_dur, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res_dur.returncode == 0:
            duration = float(res_dur.stdout.strip())
            
        # Try to get FPS using ffprobe
        cmd_fps = [
            'ffprobe', '-v', 'error', '-select_streams', 'v:0',
            '-show_entries', 'stream=r_frame_rate',
            '-of', 'default=noprint_wrappers=1:nokey=1', path
        ]
        res_fps = subprocess.run(cmd_fps, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res_fps.returncode == 0:
            val = res_fps.stdout.strip()
            if '/' in val:
                num, den = val.split('/')
                if float(den) > 0:
                    fps = float(num) / float(den)
            else:
                fps = float(val)
    except Exception:
        pass
        
    # Fallback to OpenCV
    if duration is None or fps is None:
        try:
            cap = cv2.VideoCapture(path)
            if cap.isOpened():
                if fps is None:
                    fps = cap.get(cv2.CAP_PROP_FPS)
                if duration is None:
                    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                    duration = frame_count / fps if fps > 0 else 0.0
                cap.release()
        except Exception:
            pass
            
    # Default fallbacks
    if fps is None or fps <= 0 or fps > 100 or np.isnan(fps):
        fps = 30.0
    if duration is None or duration <= 0 or np.isnan(duration):
        duration = 0.0
        
    return duration, fps


# Audio Glitching Logic
def glitch_audio(input_wav, output_wav, intervals, intensity):
    """
    Applies audio glitch effects (stuttering, bitcrushing, white noise, silent drops) in target intervals.
    """
    print("\033[94m⚙️ Обработка звуковой дорожки...\033[0m")
    try:
        w = wave.open(input_wav, 'rb')
    except Exception as e:
        print(f"\033[91m❌ Ошибка чтения аудио файла: {e}\033[0m")
        return False
        
    params = w.getparams()
    n_channels, sampwidth, framerate, n_frames = params[:4]
    raw_bytes = w.readframes(n_frames)
    w.close()
    
    # Read samples based on sample width
    if sampwidth == 2:
        audio_data = np.frombuffer(raw_bytes, dtype=np.int16).copy()
    elif sampwidth == 1:
        audio_data = np.frombuffer(raw_bytes, dtype=np.uint8).copy()
    else:
        # Default fallback
        audio_data = np.frombuffer(raw_bytes, dtype=np.int16).copy()
        
    audio_data = audio_data.reshape(-1, n_channels)
    total_samples = audio_data.shape[0]
    
    # Process each glitch interval
    for start_s, end_s in intervals:
        start_idx = int(start_s * framerate)
        end_idx = int(end_s * framerate)
        
        # Clamp bounds
        start_idx = max(0, min(start_idx, total_samples))
        end_idx = max(0, min(end_idx, total_samples))
        
        if start_idx >= end_idx:
            continue
            
        segment = audio_data[start_idx:end_idx]
        seg_len = end_idx - start_idx
        glitched_segment = segment.copy()
        
        # 1. Audio Stutter (Robotic repeat of short buffer)
        if random.random() < 0.75:
            # Chunk size: 30ms to 120ms (higher intensity = faster stuttering)
            chunk_sec = random.uniform(0.02, 0.12 - (intensity * 0.005))
            chunk_len = max(5, int(framerate * chunk_sec))
            
            i = 0
            while i < seg_len:
                if i >= chunk_len and random.random() < (0.3 + intensity * 0.05):
                    # Overwrite with previous chunk
                    rep_len = min(chunk_len, seg_len - i)
                    glitched_segment[i:i+rep_len] = glitched_segment[i-chunk_len:i-chunk_len+rep_len]
                    i += rep_len
                else:
                    i += chunk_len
                    
        # 2. Bitcrush (Sample Quantization)
        if random.random() < 0.65:
            # Quantization factor grows with intensity
            quant_factor = int(2 ** (intensity + 1))
            glitched_segment = (glitched_segment // quant_factor) * quant_factor
            
        # 3. Static/White noise blending
        if random.random() < 0.5:
            noise_blend = 0.03 * intensity  # up to 30% noise blend
            if sampwidth == 2:
                noise = np.random.randint(-15000, 15000, size=glitched_segment.shape, dtype=np.int16)
                glitched_segment = (glitched_segment * (1.0 - noise_blend) + noise * noise_blend).astype(np.int16)
            else:
                noise = np.random.randint(0, 256, size=glitched_segment.shape, dtype=np.uint8)
                glitched_segment = (glitched_segment * (1.0 - noise_blend) + noise * noise_blend).astype(np.uint8)
                
        # 4. Silent drops
        if random.random() < 0.4:
            num_drops = random.randint(1, int(intensity / 2) + 1)
            for _ in range(num_drops):
                drop_len = int(framerate * random.uniform(0.01, 0.04))
                if drop_len < seg_len:
                    drop_start = random.randint(0, seg_len - drop_len)
                    glitched_segment[drop_start:drop_start+drop_len] = 0
                    
        # Write back
        audio_data[start_idx:end_idx] = glitched_segment
        
    # Write back to WAV
    w_out = wave.open(output_wav, 'wb')
    w_out.setparams(params)
    w_out.writeframes(audio_data.tobytes())
    w_out.close()
    return True


# Video processing and Pymosh Datamoshing pipeline
def process_video(input_path, output_path, intervals, intensity):
    temp_audio_raw = "temp_audio_raw.wav"
    temp_audio_glitched = "temp_audio_glitched.wav"
    temp_avi_input = "temp_input.avi"
    temp_avi_output = "temp_output.avi"
    
    # Clean old temp files if they exist
    for f in (temp_audio_raw, temp_audio_glitched, temp_avi_input, temp_avi_output):
        if os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass
                
    print(f"\033[95m🚀 Запуск обработки файла {input_path}...\033[0m")
    print(f"⌛ Интервалы помех: {intervals}")
    print(f"⚡ Интенсивность: {intensity}/10")
    
    # 1. Get duration and fps using robust metadata utility
    duration, fps = get_video_metadata(input_path)
    print(f"🎬 Исходная частота кадров: {fps:.2f} FPS, длительность: {duration:.2f} сек.")
    
    if duration > 60.0:
        print(f"\033[93m⚠️ Внимание: Длительность видео {duration:.2f} сек. превышает лимит Телеграма для кружков (60 сек)!\033[0m")
        
    # 2. Extract Audio
    audio_extracted = False
    try:
        cmd = [
            'ffmpeg', '-y', '-i', input_path, 
            '-vn', '-acodec', 'pcm_s16le', '-ar', '44100', temp_audio_raw
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode == 0 and os.path.exists(temp_audio_raw) and os.path.getsize(temp_audio_raw) > 1000:
            audio_extracted = True
    except Exception:
        pass
        
    if not audio_extracted:
        print("\033[93m⚠️ Звуковая дорожка не обнаружена или произошла ошибка извлечения. Создаем тишину...\033[0m")
        cmd = [
            'ffmpeg', '-y', '-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=44100',
            '-t', str(duration), '-acodec', 'pcm_s16le', temp_audio_raw
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        
    # 3. Apply Audio Glitches
    glitch_audio(temp_audio_raw, temp_audio_glitched, intervals, intensity)
    
    # 4. Convert Input Video to MPEG-4 AVI with high quality and dynamic keyframe interval
    # High intensity = smaller GOP (keyframe interval) = more frequent keyframe melts
    gop_size = max(4, 20 - int(intensity * 1.5))
    print(f"\033[94m🎬 Подготовка видеофайла для Datamosh (AVI/MPEG4, интервал ключевых кадров: {gop_size})...\033[0m")
    avi_cmd = [
        'ffmpeg', '-y', '-i', input_path,
        '-c:v', 'mpeg4', '-qscale:v', '2', '-g', str(gop_size),
        '-bf', '0',
        '-an', # We don't need audio in the AVI because we will merge our glitched audio later
        temp_avi_input
    ]
    subprocess.run(avi_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    if not os.path.exists(temp_avi_input):
        print("\033[91m❌ Ошибка: Не удалось создать временный AVI файл.\033[0m")
        return False
        
    # 5. Run Pymosh Datamosh on the AVI
    print("\033[94m⚙️ Применение бинарного Datamosh (удаление I-кадров через Pymosh)...\033[0m")
    try:
        import pymosh
        f = pymosh.Index(temp_avi_input)
        video = list(f.video)[0]
        
        # Calculate actual average frame rate based on parsed video chunks
        total_frames = len(video.chunks)
        if duration > 0 and total_frames > 0:
            avi_fps = total_frames / duration
        else:
            avi_fps = fps
            
        new_chunks = []
        last_pframe = None
        
        # Probability of repeating previous P-frame to smear/stretch motion vectors (grows with intensity)
        repeat_prob = (intensity - 1) * 0.08  # up to 72% chance at intensity 10
        
        # Datamoshing loop
        for idx, chunk in enumerate(video.chunks):
            t = idx / avi_fps
            
            # Skip the first frame (idx 0) so the video starts properly
            if is_in_intervals(t, intervals) and idx > 0:
                if pymosh.mpeg4.is_iframe(chunk):
                    # Replace I-frame with previous P-frame to melt the pixels!
                    if last_pframe is not None:
                        new_chunks.append(last_pframe)
                    else:
                        new_chunks.append(chunk)
                else:
                    # Occasional P-frame repetition causes motion vectors to stretch/streak dramatically!
                    if last_pframe is not None and random.random() < repeat_prob:
                        new_chunks.append(last_pframe)
                    else:
                        new_chunks.append(chunk)
                        last_pframe = chunk
            else:
                # Outside glitch interval, keep original frame
                new_chunks.append(chunk)
                if not pymosh.mpeg4.is_iframe(chunk):
                    last_pframe = chunk
                    
        video.replace(new_chunks)
        f.rebuild()
        f.write(temp_avi_output)
    except Exception as e:
        print(f"\033[91m❌ Ошибка в Pymosh: {e}\033[0m")
        import traceback
        traceback.print_exc()
        return False
        
    if not os.path.exists(temp_avi_output):
        print("\033[91m❌ Ошибка: Не удалось создать обработанный AVI файл.\033[0m")
        return False
        
    # 6. Re-combine glitched AVI and glitched Audio into perfect square MP4
    print("\033[94m🎬 Сборка финального видео (конвертация в 1:1 H.264/AAC)...\033[0m")
    
    ffmpeg_cmd = [
        'ffmpeg', '-y',
        '-i', temp_avi_output,
        '-i', temp_audio_glitched,
        '-c:v', 'libx264',
        '-profile:v', 'baseline',
        '-level', '3.0',
        '-pix_fmt', 'yuv420p',
        '-vf', 'scale=480:480:force_original_aspect_ratio=decrease,pad=480:480:(ow-iw)/2:(oh-ih)/2:black,setsar=1',
        '-c:a', 'aac',
        '-b:a', '128k',
        '-ar', '44100',
        '-movflags', '+faststart',
        output_path
    ]
    
    res = subprocess.run(ffmpeg_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    # Cleanup temp files
    for f in (temp_audio_raw, temp_audio_glitched, temp_avi_input, temp_avi_output):
        if os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass
                
    if res.returncode == 0 and os.path.exists(output_path):
        print(f"\033[92m🎉 Финальный файл успешно создан: {output_path}\033[0m")
        return True
    else:
        print("\033[91m❌ Ошибка при сборке финального видео с помощью FFmpeg:\033[0m")
        print(res.stderr.decode('utf-8', errors='ignore'))
        return False


# Telegram Helpers
def download_telegram_file(bot_token, file_id, dest_filename):
    try:
        url = f"https://api.telegram.org/bot{bot_token}/getFile"
        res = requests.get(url, params={'file_id': file_id})
        if res.status_code != 200:
            return None
        file_path = res.json().get('result', {}).get('file_path')
        if not file_path:
            return None
            
        download_url = f"https://api.telegram.org/file/bot{bot_token}/{file_path}"
        file_res = requests.get(download_url, stream=True)
        if file_res.status_code == 200:
            with open(dest_filename, 'wb') as f:
                for chunk in file_res.iter_content(chunk_size=8192):
                    f.write(chunk)
            return dest_filename
    except Exception as e:
        print(f"Ошибка при скачивании файла: {e}")
    return None


def send_message(bot_token, chat_id, text, reply_to_message_id=None):
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        'chat_id': chat_id,
        'text': text
    }
    if reply_to_message_id:
        payload['reply_to_message_id'] = reply_to_message_id
    try:
        requests.post(url, json=payload)
    except Exception as e:
        print(f"Ошибка sendMessage: {e}")


def send_video_note_with_reply(bot_token, chat_id, file_path, reply_to_message_id=None):
    url = f"https://api.telegram.org/bot{bot_token}/sendVideoNote"
    try:
        with open(file_path, 'rb') as f:
            files = {'video_note': f}
            data = {'chat_id': chat_id}
            if reply_to_message_id:
                data['reply_to_message_id'] = reply_to_message_id
            requests.post(url, data=data, files=files)
    except Exception as e:
        print(f"Ошибка отправки кружка: {e}")


def handle_video_note_message(message, bot_token, chat_id, intensity, intervals_str=None):
    video_note = message['video_note']
    file_id = video_note['file_id']
    duration = video_note.get('duration', 0)
    msg_id = message['message_id']
    
    send_message(bot_token, chat_id, "📥 Скачиваю кружок...", reply_to_message_id=msg_id)
    
    input_path = f"input_{file_id}.mp4"
    if not download_telegram_file(bot_token, file_id, input_path):
        send_message(bot_token, chat_id, "❌ Не удалось скачать кружок.", reply_to_message_id=msg_id)
        return
        
    output_path = f"glitched_{file_id}.mp4"
    
    # Parse or generate intervals
    if intervals_str:
        intervals = parse_intervals(intervals_str)
    else:
        # Default random intervals
        if duration > 4:
            i1_start = round(random.uniform(0.5, duration / 2 - 1), 1)
            i1_end = round(i1_start + random.uniform(1.0, 2.0), 1)
            i2_start = round(random.uniform(duration / 2 + 0.5, duration - 1.5), 1)
            i2_end = round(i2_start + random.uniform(1.0, 2.0), 1)
            intervals = [(i1_start, i1_end), (i2_start, i2_end)]
        else:
            intervals = [(0.5, max(1.0, duration - 0.5))]
            
    send_message(bot_token, chat_id, f"⚙️ Запускаю Datamosh с интервалами: {intervals}...", reply_to_message_id=msg_id)
    
    success = process_video(input_path, output_path, intervals, intensity)
    
    if success:
        send_video_note_with_reply(bot_token, chat_id, output_path, reply_to_message_id=msg_id)
    else:
        send_message(bot_token, chat_id, "❌ Произошла ошибка при обработке видео.", reply_to_message_id=msg_id)
        
    # Clean up temp files
    for f in (input_path, output_path):
        if os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass


# Main Bot Long-polling Loop
def listen_bot(bot_token, chat_id, intensity):
    print(BANNER)
    print(f"\033[92m🤖 Бот успешно запущен!\033[0m")
    print(f"\033[96m💬 Чат для работы (ID): {chat_id}\033[0m")
    print(f"\033[96m⚡ Интенсивность по умолчанию: {intensity}/10\033[0m")
    print(f"\033[93m👉 Отправьте кружок в этот чат или ответьте текстом (например, '1.5-3, 5-6') на существующий кружок.\033[0m")
    print("\033[90mДля остановки нажмите Ctrl+C\033[0m\n")
    
    offset = None
    
    while True:
        try:
            url = f"https://api.telegram.org/bot{bot_token}/getUpdates"
            params = {'timeout': 30}
            if offset:
                params['offset'] = offset
                
            response = requests.get(url, params=params, timeout=35)
            if response.status_code != 200:
                print(f"Ошибка getUpdates (код {response.status_code}): {response.text}")
                time.sleep(5)
                continue
                
            updates = response.json().get('result', [])
            for update in updates:
                offset = update['update_id'] + 1
                message = update.get('message')
                if not message:
                    continue
                    
                msg_chat_id = str(message['chat']['id'])
                if msg_chat_id != str(chat_id):
                    # Ignore messages from other chats
                    continue
                    
                # Case 1: Directly received a video note
                if 'video_note' in message:
                    print(f"📥 Получен кружок в сообщении #{message['message_id']}")
                    handle_video_note_message(message, bot_token, chat_id, intensity, intervals_str=None)
                    
                # Case 2: Reply to a video note
                elif 'text' in message and 'reply_to_message' in message:
                    reply_to = message['reply_to_message']
                    if 'video_note' in reply_to:
                        intervals_str = message['text'].strip()
                        print(f"📥 Получен запрос с интервалами '{intervals_str}' в ответ на кружок #{reply_to['message_id']}")
                        handle_video_note_message(reply_to, bot_token, chat_id, intensity, intervals_str)
                        
        except KeyboardInterrupt:
            print("\033[93m🛑 Бот остановлен.\033[0m")
            break
        except Exception as e:
            print(f"Ошибка в цикле long-polling: {e}")
            time.sleep(5)


def main():
    parser = argparse.ArgumentParser(
        description="Применяет помехи (глич-эффекты) к видео и отправляет его в Телеграм как видео-сообщение (кружок)."
    )
    parser.add_argument("-i", "--input", help="Путь к исходному MP4 видео (для ручного CLI режима)")
    parser.add_argument("-o", "--output", default="glitched_circle.mp4", help="Путь к выходному файлу (для ручного CLI режима)")
    parser.add_argument("--intervals", help="Интервалы для помех в секундах, например: '1-3, 5.5-7'")
    parser.add_argument("--intensity", type=int, default=5, choices=range(1, 11), help="Интенсивность помех от 1 до 10 (по умолчанию: 5)")
    parser.add_argument("--bot-token", help="Токен бота Телеграм")
    parser.add_argument("--chat-id", help="Chat ID получателя в Телеграм")
    
    args = parser.parse_args()
    
    bot_token = args.bot_token or os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = args.chat_id or os.getenv("TELEGRAM_CHAT_ID")
    
    if not bot_token or not chat_id:
        print("\033[91m❌ Ошибка: В файле .env или параметрах CLI не найдены TELEGRAM_BOT_TOKEN или TELEGRAM_CHAT_ID.\033[0m")
        print("Пожалуйста, заполните файл .env перед запуском бота.")
        sys.exit(1)
        
    if args.input:
        # Standard local file CLI mode
        intervals = parse_intervals(args.intervals) if args.intervals else []
        success = process_video(args.input, args.output, intervals, args.intensity)
        if success:
            send_video_note_with_reply(bot_token, chat_id, args.output)
    else:
        # Long-polling bot listener mode (default)
        listen_bot(bot_token, chat_id, args.intensity)


if __name__ == "__main__":
    main()
