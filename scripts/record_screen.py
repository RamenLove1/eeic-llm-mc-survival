#!/usr/bin/python3 -I
"""Record the screen for hours with the desktop's own recorder (GNOME, the one behind Ctrl+Alt+Shift+R), unattended.

The recorder has no time limit, but it writes one file and does not start again if it fails. This starts it through
its D-Bus interface, begins a new file every --segment-min minutes, and starts it again when it stopped (its process
died, it reported an error, or the file no longer grows). It ends by itself when the disk is nearly full, so that the
game server can still save its world. Nothing is ever deleted.

  scripts/record_screen.py ~/Videos/dragon            whole screen, an hour a file, until Ctrl+C
  scripts/record_screen.py DIR --area 0,0,1280,720    a part of the screen (smaller files)
  scripts/record_screen.py --join DIR/<name>.mp4      make <name>_sound.mp4, the picture and the sound in one file

The desktop's recorder has no sound, so what the PC plays (every program, whatever the volume of the speaker) is
recorded next to it with ffmpeg, and put together with the picture only for the files that are wanted (--join).

In DIR: <date>_<time>.mp4 (named after the time it begins), <same name>_a<n>.ogg (its sound; more than one if the sound
had to be started again), segments.jsonl (begin, end, size, why it ended, and where the sound begins; to find a moment
by the clock time in the trial's logs), and record.log. Needs /usr/bin/python3 (python3-gi) and ffmpeg.
"""
import argparse
import json
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from gi.repository import Gio, GLib

NAME, OBJ = 'org.gnome.Shell.Screencast', '/org/gnome/Shell/Screencast'
STALL_S = 20     # the recorder writes at least once a second, also when nothing moves
RETRY_S = 5
STATUS_S = 600
# After a crash the recorder avoids the encoder it used, and falls back to VP8, whose files are several times larger.
# One crash after a long good run is no reason for that: forget it then, and keep it when the encoder fails at once.
AVOIDED = Path(GLib.get_user_runtime_dir()) / 'gnome-shell-screencast-pipeline-blocklist'
GOOD_RUN_S = 300
SOUND_LATE_S = 0.12  # how much later than the picture's first frame the sound begins, besides at_s (measured)


class Sound:
    """What the PC plays, during one segment. A failure never stops the picture: it is logged, and the sound starts again."""
    def __init__(self, source, video, log):
        self.source, self.video, self.log = source, video, log
        self.t0, self.pieces, self.proc = time.monotonic(), [], None
        self.next_try = 0.0
        self.check()

    def check(self):
        if not self.source or time.monotonic() < self.next_try or (self.proc and self.proc.poll() is None):
            return
        if self.proc:
            self.log(f'  the sound stopped (code {self.proc.returncode}), starting it again')
        self.next_try = time.monotonic() + RETRY_S
        path = self.video.with_name(f'{self.video.stem}_a{len(self.pieces) + 1}.ogg')
        self.pieces.append({'file': path.name, 'at_s': round(time.monotonic() - self.t0, 3)})
        # ogg stays readable when it is cut off; aresample fills holes, so that the sound does not drift from the picture
        self.proc = subprocess.Popen(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'pulse', '-i', self.source, '-af',
                                      'aresample=async=1000', '-c:a', 'libopus', '-b:a', '128k', '-flush_packets', '1', str(path)],
                                     stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def join(video):
    rows = [json.loads(l) for l in (video.parent / 'segments.jsonl').read_text().splitlines()]
    pieces = [p for r in rows if r['file'] == video.name for p in r.get('sound', [])
              if (video.parent / p['file']).exists() and (video.parent / p['file']).stat().st_size]
    if not pieces:
        sys.exit(f'no sound was recorded with {video.name}')
    out = video.with_name(f'{video.stem}_sound.mp4')
    delays = [max(0, round((p['at_s'] + SOUND_LATE_S) * 1000)) for p in pieces]
    parts = [f'[{i}]adelay={d}:all=1[s{i}]' for i, d in enumerate(delays, 1)]
    mix = ''.join(f'[s{i}]' for i in range(1, len(pieces) + 1)) + f'amix=inputs={len(pieces)}:normalize=0[a]'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(video),
                    *[x for p in pieces for x in ('-i', str(video.parent / p['file']))],
                    '-filter_complex', ';'.join([*parts, mix]), '-map', '0:v', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac',
                    '-b:a', '160k', '-movflags', '+faststart', str(out)], check=True)
    print(out)


def forget_crash(ran_s, avoided=AVOIDED):
    if ran_s >= GOOD_RUN_S:
        avoided.unlink(missing_ok=True)


class Recorder:
    def __init__(self, folder, area, framerate):
        self.folder, self.area = folder, area
        self.options = {'framerate': GLib.Variant('i', framerate), 'draw-cursor': GLib.Variant('b', False)}
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.failed = None
        self.recording = False
        self.bus.signal_subscribe(NAME, NAME, 'Error', OBJ, None, 0, lambda *a: self._fail(f'recorder error: {a[5].unpack()}'))
        self.bus.signal_subscribe('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged', '/org/freedesktop/DBus',
                                  NAME, 0, lambda *a: self._fail('the recorder process ended') if not a[5].unpack()[2] else None)

    def _fail(self, why):
        if self.recording and not self.failed:
            self.failed = why

    def _call(self, method, args, timeout_s):
        return self.bus.call_sync(NAME, OBJ, NAME, method, args, None, 0, timeout_s * 1000, None).unpack()

    def pump(self):
        while GLib.MainContext.default().iteration(False):
            pass

    def start(self):
        self.pump()  # what the last recording still had to say is not about this one
        self.failed = None
        stem = str(self.folder / datetime.now().strftime('%Y-%m-%d_%H-%M-%S'))
        if self.area:
            args, method = GLib.Variant('(iiiisa{sv})', (*self.area, stem, self.options)), 'ScreencastArea'
        else:
            args, method = GLib.Variant('(sa{sv})', (stem, self.options)), 'Screencast'
        ok, path = self._call(method, args, 30)
        if not ok:
            raise RuntimeError('the recorder did not start')
        self.recording = True
        return Path(path)

    def stop(self):
        self.recording = False
        self._call('StopScreencast', None, 60)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', type=lambda p: Path(p).expanduser().resolve())
    ap.add_argument('--segment-min', type=float, default=60)
    ap.add_argument('--total-min', type=float, help='stop after this long (default: until Ctrl+C)')
    ap.add_argument('--area', type=lambda s: tuple(int(v) for v in s.split(',')), metavar='X,Y,W,H')
    ap.add_argument('--framerate', type=int, default=30)
    ap.add_argument('--min-free-gb', type=float, default=15, help='end when less than this is free on the disk')
    ap.add_argument('--sound', default='@DEFAULT_MONITOR@', help="what to record the sound of (PulseAudio source; default: what the PC plays; '' for none)")
    ap.add_argument('--join', type=lambda p: Path(p).expanduser().resolve(), metavar='VIDEO', help='put a recorded file and its sound together')
    a = ap.parse_args()
    if a.join:
        return join(a.join)
    if not a.folder:
        ap.error('folder is missing')
    if a.area and len(a.area) != 4:
        ap.error('--area needs X,Y,W,H')
    a.folder.mkdir(parents=True, exist_ok=True)

    def log(msg):
        line = f'{datetime.now():%F %T} {msg}'
        print(line, flush=True)
        with open(a.folder / 'record.log', 'a') as f:
            f.write(line + '\n')

    stopping = []
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: stopping.append('asked to stop'))
    rec = Recorder(a.folder, a.area, a.framerate)
    began, total_bytes, total_s = time.monotonic(), 0, 0.0
    free_gb = lambda: shutil.disk_usage(a.folder).free / 1e9

    while not stopping:
        if free_gb() < a.min_free_gb:
            stopping.append(f'only {free_gb():.1f} GB free')
            break
        try:
            path = rec.start()
        except (GLib.Error, RuntimeError) as e:
            log(f'could not start: {e}; again in {RETRY_S} s')
            time.sleep(RETRY_S)
            continue
        begin, t0 = datetime.now().astimezone(), time.monotonic()
        sound = Sound(a.sound, path, log)
        log(f'recording {path.name}')
        size, grew, status, why = 0, t0, t0, None
        while not why:
            time.sleep(0.5)
            rec.pump()
            sound.check()
            now = time.monotonic()
            new = path.stat().st_size if path.exists() else 0
            if new > size:
                size, grew = new, now
            if stopping:
                why = stopping[0]
            elif rec.failed:
                why = rec.failed
            elif now - grew > STALL_S:
                why = f'the file has not grown for {STALL_S} s'
            elif a.total_min and now - began >= a.total_min * 60:
                stopping.append('time is up'); why = 'time is up'
            elif free_gb() < a.min_free_gb:
                stopping.append(f'only {free_gb():.1f} GB free'); why = stopping[0]
            elif now - t0 >= a.segment_min * 60:
                why = 'next segment'
            elif now - status >= STATUS_S:
                status = now
                rate = (total_bytes + size) / (total_s + now - t0)
                log(f'  {size / 1e9:.2f} GB so far; {rate * 8 / 1e6:.1f} Mbps on average; {free_gb():.0f} GB free, enough for '
                    f'{max(0, free_gb() - a.min_free_gb) * 1e9 / rate / 3600:.0f} more hours')
        if not rec.failed:
            try:
                rec.stop()
            except GLib.Error as e:
                log(f'  stopping failed: {e}')
        rec.recording = False
        sound.stop()
        secs = time.monotonic() - t0
        if rec.failed:
            forget_crash(secs)
        size = path.stat().st_size if path.exists() else 0
        total_bytes, total_s = total_bytes + size, total_s + secs
        with open(a.folder / 'segments.jsonl', 'a') as f:
            f.write(json.dumps({'file': path.name, 'begin': begin.isoformat(timespec='milliseconds'), 'end': datetime.now().astimezone().isoformat(timespec='milliseconds'),
                                'bytes': size, 'mbps': round(size * 8 / 1e6 / secs, 2), 'ended': why, 'sound': sound.pieces}) + '\n')
        log(f'ended {path.name}: {why}; {secs:.0f} s, {size / 1e6:.1f} MB')
    log(f'done: {stopping[0]}')
    return 0 if stopping[0] in ('asked to stop', 'time is up') else 3


if __name__ == '__main__':
    sys.exit(main())
