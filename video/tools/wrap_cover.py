"""把封面当成片头一帧，拼到成片最前面。

封面不该和视频分家——观众点进来第一眼看到的应该就是封面那张图。

做法：把封面图做成 1.2 秒的静帧（带静音音轨），再和成片拼接。
不改动原片的任何时间轴。

用法：
  python wrap_cover.py --video ../renders/ep0-正式.mp4
  python wrap_cover.py --video in.mp4 --cover ../assets/cover/cover_day0.png --hold 1.2
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        print((r.stderr or '')[-1500:])
        raise SystemExit('ffmpeg 失败')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--video', required=True)
    ap.add_argument('--cover', default=str(V / 'assets' / 'cover' / 'cover_day0.png'))
    ap.add_argument('--hold', type=float, default=1.2)
    ap.add_argument('--out', default='')
    a = ap.parse_args()

    video = Path(a.video).resolve()
    cover = Path(a.cover).resolve()
    for p in (video, cover):
        if not p.exists():
            raise SystemExit(f'找不到 {p}')

    out = Path(a.out) if a.out else video.with_name(video.stem + '_with_cover.mp4')

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        head = td / 'head.mp4'
        # 封面静帧：与原片同分辨率/同帧率/同样 yuv420p + 静音 AAC
        run(['ffmpeg', '-y', '-v', 'error',
             '-loop', '1', '-t', f'{a.hold}', '-i', str(cover),
             '-f', 'lavfi', '-t', f'{a.hold}', '-i', 'anullsrc=r=48000:cl=stereo',
             '-filter_complex',
             '[0:v]scale=1920:1080,boxblur=40:2,eq=brightness=-0.18[bg];'
             '[0:v]scale=-1:1080[fg];'
             '[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=yuv420p[v]',
             '-map', '[v]', '-map', '1:a',
             '-c:v', 'libx264', '-preset', 'medium', '-crf', '18',
             '-c:a', 'aac', '-b:a', '192k', '-shortest', str(head)])

        listing = td / 'list.txt'
        listing.write_text(
            f"file '{head.as_posix()}'\nfile '{video.as_posix()}'\n", encoding='utf-8')
        # 两段必须重新编码再拼：head 是新生成的，-c copy 常因参数微差丢音轨
        run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0',
             '-i', str(listing),
             '-c:v', 'libx264', '-preset', 'medium', '-crf', '18',
             '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', str(out)])

    print(f'拼好了 → {out}')


if __name__ == '__main__':
    main()
