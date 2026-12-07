"""duck-voice 麦克风降噪：arecord 立体声 → GStreamer webrtcdsp → 单声道 PCM，对齐 duck-echo。

风扇/环境噪声会淹没原始麦克风信号，致云端 VAD 识别不出（嘶嘶风噪）。duck-echo 离线靠
webrtcdsp 降噪所以能用；duck-voice 云端此前送原始音频，风噪下不响应。本模块给采集链路
加同款降噪（noise-suppression＋high-pass＋gain-control），输出云端需要的单声道 PCM16。
"""
import subprocess

# 与 duck-echo continuous_audio.DENOISE_LEVELS 一致（very-high 在 duck-echo 走 rnnoise，
# 这里统一用 webrtcdsp 的 very-high 档，避免再引一套 native 管线）。
DENOISE_LEVELS = ('low', 'moderate', 'high', 'very-high')


def denoise_available():
    """系统是否有 GStreamer webrtcdsp 元件；没有则采集回退原始音频。"""
    try:
        return subprocess.run(['gst-inspect-1.0', 'webrtcdsp'],
                              capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def denoise_command(channel=1, rate=16000, level='high'):
    """构造降噪管线命令：fdsrc(arecord 立体声) → 取 channel → webrtcdsp → 单声道 rate → fdsink。

    输出单声道 PCM16（云端格式），采集端直接读、无需再抽声道。channel=1 取右声道（板载 Mic3R/外接）。
    """
    if channel not in (0, 1) or level not in DENOISE_LEVELS:
        raise ValueError('invalid denoise channel or level')
    pcm = 'audio/x-raw,format=S16LE,rate=%d,channels=1' % rate
    blocksize = round(rate * 0.02) * 4  # 20ms 立体声 S16LE 帧字节
    return ('gst-launch-1.0 -q fdsrc fd=0 blocksize=%d '
            '! rawaudioparse use-sink-caps=false format=pcm pcm-format=s16le sample-rate=%d num-channels=2 '
            '! deinterleave name=d d.src_%d '
            '! audioconvert ! webrtcdsp echo-cancel=false high-pass-filter=true noise-suppression=true '
            'noise-suppression-level=%s gain-control=true compression-gain-db=15 target-level-dbfs=3 limiter=true '
            '! audioconvert ! %s ! fdsink fd=1 sync=false'
            % (blocksize, rate, channel, level, pcm)).split()
