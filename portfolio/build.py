"""Build an independent static copy from the verified public portfolio.
Run python3 portfolio/build.py on Linux with curl, ffmpeg and Python 3.10+.
An optional first argument can point to a local copy of the original assets.
"""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse

ORIGIN = 'https://wang-peiyan.satinystarfish128.chatgpt.site/'
MANIFEST = json.loads(Path(__file__).with_name('snapshot.json').read_text())
UNIT = 5242880
# Width and target video bitrate (kb/s). Maintain all four full-length films.
MEDIA = {'JIAN.mp4': (1280, 2020), 'human-imprint.mp4': (960, 645),
         'film.mp4': (1280, 898), 'demonstration.mp4': (960, 522)}
OUTPUT = Path('dist')


def verified(path, key):
    size, hashes = MANIFEST[key]
    if path.stat().st_size != size:
        return False
    with path.open('rb') as stream:
        return all(hashlib.sha256(stream.read(UNIT)).hexdigest() == h for h in hashes)


def download(key, path):
    url = ORIGIN + urllib.parse.quote(key)
    for attempt in range(4):
        result = subprocess.run(['curl', '-fsS', '--connect-timeout', '20',
                                 '--max-time', '240', '-o', str(path), url])
        if result.returncode == 0:
            if key == 'index.html':
                # Exclude ephemeral scripts injected by the origin's CDN.
                data = re.sub(rb'<script>\(function\(\)\{function c\(\)\{var b=a.contentDocument.*?</script></body>',
                              b'</body>', path.read_bytes(), flags=re.S)
                path.write_bytes(data)
            if verified(path, key):
                return
        time.sleep(2 ** attempt)
    raise RuntimeError(f'Unable to verify {key}. Check origin and snapshot before publishing.')


def render_html(html):
    # Large GLBs are stored as the same 5 MiB units that the viewer already checks.
    changes = [
        ("const path='human-imprint/meshes/'+key+'.glb?v='+hashes[0].slice(0,12);",
         "const file='human-imprint/meshes/'+key+'.glb',split=hashes.length>1;"),
        ("const res=await fetch(path+(round?'&retry='+round:''),{",
         "const path=file+(split?'.'+i+'.bin':'')+'?v='+hashes[i].slice(0,12);\n"
         "          const res=await fetch(path+(round?'&retry='+round:''),{"),
        ("headers:hashes.length>1?{Range:'bytes='+a+'-'+b}:{},", ""),
        ("const entire=res.status===200;", "const entire=!split && res.status===200;"),
        ("if(!entire&&res.headers.get('Content-Range')", "if(res.status!==200&&res.headers.get('Content-Range')"),
        ("4 分 10 秒 · 1080p", "4 分 10 秒 · 540p"),
        ("5 分 05 秒 · 1080p", "5 分 05 秒 · 540p")]
    for old, new in changes:
        if html.count(old) != 1:
            raise ValueError(f'Unexpected source version at {old}')
        html = html.replace(old, new)
    return html


def export(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix == '.mp4':
        width, rate = MEDIA[src.name]
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(src),
                        '-map', '0:v:0', '-map', '0:a:0', '-map_metadata:g', '-1', '-map_chapters', '0',
                        '-vf', f'fps=30,scale={width}:-2', '-c:v', 'libx264',
                        '-threads', '6', '-preset', 'veryfast', '-b:v', f'{rate}k',
                        '-maxrate', f'{2*rate}k', '-bufsize', f'{3*rate}k',
                        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '80k',
                        '-movflags', '+faststart', str(dest)], check=True)
    elif src.name == 'index.html':
        dest.write_text(render_html(src.read_text()))
    elif src.suffix == '.glb' and src.stat().st_size > UNIT:
        with src.open('rb') as f:
            i = 0
            while block := f.read(UNIT):
                Path(f'{dest}.{i}.bin').write_bytes(block)
                i += 1
    else:
        dest.write_bytes(src.read_bytes())


def main():
    OUTPUT.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        local = len(sys.argv) == 2
        root = Path(sys.argv[1] if local else tmp)

        def acquire(key):
            if Path(key).is_absolute() or '..' in Path(key).parts:
                raise ValueError(key)
            src = root / key
            if local:
                if not verified(src, key):
                    raise ValueError(key)
            else:
                src.parent.mkdir(parents=True, exist_ok=True)
                download(key, src)
            if src.suffix != '.mp4':
                export(src, OUTPUT / key)

        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            list(pool.map(acquire, MANIFEST))
        for key in MANIFEST:
            if key.endswith('.mp4'):
                print('Transcoding', key, flush=True)
                export(root / key, OUTPUT / key)
    size = sum(f.stat().st_size for f in OUTPUT.rglob('*') if f.is_file())
    if size > 1_000_000_000:
        raise RuntimeError('Site exceeds GitHub Pages size limit')
    print('Built', size, 'bytes')


if __name__ == '__main__':
    main()
