"""
generate_feedback_sounds.py
Tạo 6 file phản hồi giọng nói tiếng Việt chuẩn 16-bit PCM WAV bằng edge-tts (giọng vi-VN-HoaiMyNeural, rate +10%).
Các file được chuẩn hóa âm lượng (RMS) và cắt tỉa khoảng lặng (silence trimming + fade mượt).
LƯU Ý: Tuyệt đối KHÔNG tạo hay ghi đè file âm thanh wake word 'da.wav' gốc của người dùng!
"""

import os
import io
import wave
import asyncio
import numpy as np
import av
import edge_tts

TARGET_RATE = 24000  # 24kHz chuẩn của HoaiMyNeural
VOICE = "vi-VN-HoaiMyNeural"
SPEED = "+10%"
TARGET_RMS = 0.16  # Chuẩn hóa âm lượng RMS đều nhau giữa các file
MAX_PEAK = 0.88    # Giới hạn biên độ đỉnh tránh méo tiếng / vỡ tiếng

# Chỉ sinh 6 file phản hồi kết quả (không đụng vào da.wav gốc)
SOUND_DEFINITIONS = {
    "fb_open.wav": "Đã mở rồi ạ",
    "fb_close.wav": "Đã đóng rồi ạ",
    "fb_search.wav": "Đang tìm ạ",
    "fb_system.wav": "Xong rồi ạ",
    "fb_error.wav": "Chưa làm được ạ",
    "fb_unknown.wav": "Em chưa nghe rõ ạ",
}

async def synthesize_speech(text: str, tmp_path: str = "_tmp_tts.mp3") -> bytes:
    """Gọi edge-tts và lưu file tạm qua comm.save với retry loop."""
    for attempt in range(4):
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            comm = edge_tts.Communicate(text, VOICE, rate=SPEED)
            await comm.save(tmp_path)
            with open(tmp_path, "rb") as f:
                data = f.read()
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            if len(data) > 0:
                return data
        except Exception as e:
            print(f"   [Lần {attempt+1}/4] Lỗi TTS: {e}, thử lại sau {1.0 + attempt * 0.5:.1f}s...")
            await asyncio.sleep(1.0 + attempt * 0.5)
    raise RuntimeError(f"Không thể tạo âm thanh cho '{text}' sau 4 lần thử.")

def decode_and_resample(audio_bytes: bytes) -> np.ndarray:
    """Giải mã MP3 sang mảng numpy int16 mono 24000Hz bằng PyAV."""
    container = av.open(io.BytesIO(audio_bytes))
    resampler = av.AudioResampler(format="s16", layout="mono", rate=TARGET_RATE)
    all_frames = []
    for frame in container.decode(audio=0):
        for resampled in resampler.resample(frame):
            all_frames.append(resampled.to_ndarray())
    if not all_frames:
        raise ValueError("Không thể giải mã audio frames")
    pcm = np.concatenate(all_frames, axis=1).squeeze()
    return pcm

def trim_and_normalize(pcm: np.ndarray) -> np.ndarray:
    """Cắt khoảng lặng đầu/đuôi và chuẩn hóa RMS + fade-in/fade-out."""
    audio = pcm.astype(np.float32) / 32768.0
    
    # Phát hiện khoảng lặng (energy threshold 3% peak)
    peak = np.max(np.abs(audio))
    if peak > 0:
        thresh = peak * 0.03
        active = np.where(np.abs(audio) > thresh)[0]
        if len(active) > 0:
            pad = int(TARGET_RATE * 0.04)  # 40ms đệm tự nhiên
            start = max(0, active[0] - pad)
            end = min(len(audio), active[-1] + pad)
            audio = audio[start:end]

    # Fade-in và fade-out 8ms mượt mà tránh tiếng click
    fade_len = int(TARGET_RATE * 0.008)
    if len(audio) > fade_len * 2:
        fade_in = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
        fade_out = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)
        audio[:fade_len] *= fade_in
        audio[-fade_len:] *= fade_out

    # Chuẩn hóa RMS
    rms = np.sqrt(np.mean(audio ** 2))
    if rms > 1e-5:
        scale = TARGET_RMS / rms
        audio = audio * scale
        
        # Bảo vệ trần peak không vượt quá MAX_PEAK
        current_peak = np.max(np.abs(audio))
        if current_peak > MAX_PEAK:
            audio = audio * (MAX_PEAK / current_peak)

    pcm_out = np.clip(audio * 32767.0, -32768.0, 32767.0).astype(np.int16)
    return pcm_out

def save_wav(filename: str, pcm: np.ndarray) -> None:
    """Ghi dữ liệu PCM ra file WAV 16-bit mono 24kHz."""
    with wave.open(filename, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(TARGET_RATE)
        wf.writeframes(pcm.tobytes())

async def main():
    print(f"=== BẮT ĐẦU SINH 6 FILE PHẢN HỒI KẾT QUẢ ({VOICE}, {SPEED}) ===")
    print("ℹ️ File 'da.wav' gốc được giữ nguyên hoàn toàn.")

    for filename, text in SOUND_DEFINITIONS.items():
        print(f"-> Đang tạo {filename} (\"{text}\")...")
        mp3_data = await synthesize_speech(text)
        pcm_raw = decode_and_resample(mp3_data)
        pcm_processed = trim_and_normalize(pcm_raw)
        save_wav(filename, pcm_processed)
        duration = len(pcm_processed) / TARGET_RATE
        rms = np.sqrt(np.mean((pcm_processed.astype(np.float32) / 32768.0) ** 2))
        print(f"   ✓ {filename}: {duration:.2f}s | RMS: {rms:.3f} | Kích thước: {len(pcm_processed)*2} bytes")
        await asyncio.sleep(0.3)  # Nghỉ ngắn giữa các request

    print("\nKiểm chứng lại 6 file bằng wave.open()...")
    for filename in SOUND_DEFINITIONS.keys():
        with wave.open(filename, "rb") as wf:
            assert wf.getnchannels() == 1, f"{filename} không phải mono"
            assert wf.getsampwidth() == 2, f"{filename} không phải 16-bit"
            assert wf.getframerate() == TARGET_RATE, f"{filename} không đúng sample rate"
            frames = wf.getnframes()
            assert frames > 0, f"{filename} bị rỗng"
            dur = frames / wf.getframerate()
            print(f"   ✓ {filename}: HỢP LỆ (frames={frames}, duration={dur:.2f}s)")

    print("\n🎉 HOÀN THÀNH TẤT CẢ 6 FILE PHẢN HỒI GIỌNG NÓI TIẾNG VIỆT!")

if __name__ == "__main__":
    asyncio.run(main())
