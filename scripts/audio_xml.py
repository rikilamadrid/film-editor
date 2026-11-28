#!/usr/bin/env python3
"""Write an audio-only (or audio part of a) FCP7 XML sequence in the structure Premiere Pro itself exports.

Written during a real production and promoted into the skill unchanged in behaviour. Verified by import
into Premiere Pro 26.3 (2026-11-27): clip
positions exact, Audio Levels keyframes at exact times and values (linear 1.0 = 0 dB), a Constant Power
transitionitem imported, and a 24 fps source placed at its exact in-point because pproTicksIn/Out are
written (frame-only in-points from 24 fps sources land at x0.8). See references/sound-mixing.md.
Usage: audio_xml.py PLAN.json OUT.xml

The mix is delivered as one editable Premiere sequence per film, with
tracks organised by function (dialogue, location, ambience, SFX, music). Each
stereo track is written as two exploded mono tracks (L/R), exactly as Premiere
exports them, and each clip carries an Audio Levels filter with keyframes.

All times in the plan are SECONDS (record = sequence time; src = source time).
Source in/out are written as pproTicks as well as frames, so sources with
24 fps or odd rates import at the right point (verify after import anyway).

Plan format (JSON):
{
  "name": "TRIP YT sound v01",
  "fps": 30, "duration": 295.5667,
  "tracks": [
    {"name": "DIA 1", "clips": [
       {"path": "/abs/file.wav", "src_in": 1.2, "rec_in": 10.0, "rec_out": 14.5,
        "gain_db": -3.0,
        "keyframes": [[10.0, -60], [10.4, -3], [14.0, -3], [14.5, -60]],
        "label": "why this clip is here"}
    ]}
  ],
  "crossfades": [{"track": "DIA 1", "at": 14.5, "dur": 0.5}]   # optional, same-track butt joins
}
Keyframe dB values are absolute clip levels (0 dB = unity). Without keyframes,
gain_db is a static level. Fades should normally be written as keyframes.
"""
import json, math, subprocess, sys, urllib.parse, uuid
from xml.sax.saxutils import escape

TICKS = 254016000000


def probe(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                          'stream=channels,sample_rate:format=duration', '-of', 'json', path],
                         capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    st = j['streams'][0]
    return float(j['format']['duration']), int(st.get('channels', 2)), int(st.get('sample_rate', 48000))


def lin(db):
    return 0.0 if db <= -96 else round(10 ** (db / 20.0), 6)


def build(plan):
    fps = plan.get('fps', 30)
    f = lambda s: int(round(s * fps))
    seq_dur = f(plan['duration'])
    files, out_tracks, cid = {}, [], [0]

    def file_el(path):
        if path in files:
            fid, _, _ = files[path]
            return f'<file id="{fid}"/>'
        dur, ch, sr = probe(path)
        fid = f'file-{len(files)+1}'
        files[path] = (fid, dur, ch)
        url = 'file://localhost' + urllib.parse.quote(path)
        return (f'<file id="{fid}"><name>{escape(path.rsplit("/",1)[-1])}</name><pathurl>{url}</pathurl>'
                f'<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate><duration>{f(dur)}</duration>'
                f'<media><audio><samplecharacteristics><depth>16</depth><samplerate>{sr}</samplerate>'
                f'</samplecharacteristics><channelcount>{ch}</channelcount></audio></media></file>')

    xf = {}
    for c in plan.get('crossfades', []):
        xf.setdefault(c['track'], []).append(c)

    for t_i, tr in enumerate(plan['tracks']):
        clips = sorted(tr['clips'], key=lambda c: c['rec_in'])
        ids = []
        for c in clips:
            cid[0] += 2
            ids.append((f'ci-{cid[0]-1}', f'ci-{cid[0]}'))
        for side in (0, 1):
            items = []
            for k, c in enumerate(clips):
                a, b = ids[k]
                me = (a, b)[side]
                rin, rout = f(c['rec_in']), f(c['rec_out'])
                sin = c.get('src_in', 0.0)
                sout = sin + (c['rec_out'] - c['rec_in'])
                kfs = c.get('keyframes') or []
                if kfs:
                    kx = ''.join(f'<keyframe><when>{f(tt - c["rec_in"]) + f(sin)}</when><value>{lin(db)}</value></keyframe>'
                                 for tt, db in kfs)
                    val = lin(kfs[0][1])
                else:
                    kx, val = '', lin(c.get('gain_db', 0.0))
                fe = file_el(c['path'])
                _, _, ch = files[c['path']]
                srctrack = 1 if ch == 1 else side + 1
                links = ''.join(f'<link><linkclipref>{x}</linkclipref><mediatype>audio</mediatype>'
                                f'<trackindex>{2*t_i+j+1}</trackindex><clipindex>{k+1}</clipindex>'
                                f'<groupindex>1</groupindex></link>' for j, x in enumerate((a, b)))
                items.append(
                    f'<clipitem id="{me}" premiereChannelType="stereo"><name>{escape(c.get("name", c["path"].rsplit("/",1)[-1]))}</name>'
                    f'<enabled>TRUE</enabled><duration>{f(files[c["path"]][1])}</duration>'
                    f'<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>'
                    f'<start>{rin}</start><end>{rout}</end><in>{f(sin)}</in><out>{f(sin)+rout-rin}</out>'
                    f'<pproTicksIn>{int(round(sin*TICKS))}</pproTicksIn><pproTicksOut>{int(round(sout*TICKS))}</pproTicksOut>'
                    f'{fe}<sourcetrack><mediatype>audio</mediatype><trackindex>{srctrack}</trackindex></sourcetrack>'
                    f'<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid>'
                    f'<effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype>'
                    f'<mediatype>audio</mediatype><parameter authoringApp="PremierePro"><parameterid>level</parameterid>'
                    f'<name>Level</name><valuemin>0</valuemin><valuemax>3.98109</valuemax><value>{val}</value>{kx}'
                    f'</parameter></effect></filter>{links}'
                    f'<comments><mastercomment1>{escape(c.get("label", ""))}</mastercomment1></comments></clipitem>')
            for x in xf.get(tr['name'], []):
                s, e = f(x['at'] - x['dur'] / 2), f(x['at'] + x['dur'] / 2)
                items.append(f'<transitionitem><start>{s}</start><end>{e}</end><alignment>center</alignment>'
                             f'<cutPointTicks>{int((f(x["at"])-s)/fps*TICKS)}</cutPointTicks>'
                             f'<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>'
                             f'<effect><name>Constant Power</name><effectid>KGAudioTransCrossFade3dB</effectid>'
                             f'<effectcategory>audiotransition</effectcategory><effecttype>transition</effecttype>'
                             f'<mediatype>audio</mediatype></effect></transitionitem>')
            out_tracks.append(
                f'<track PannerCurrentValue="{0.5}" PannerName="Balance" currentExplodedTrackIndex="{side}" '
                f'totalExplodedTrackCount="2" premiereTrackType="Stereo">{"".join(items)}'
                f'<enabled>TRUE</enabled><locked>FALSE</locked><outputchannelindex>{side+1}</outputchannelindex></track>')

    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4">'
            f'<sequence id="seq-1" explodedTracks="true"><uuid>{uuid.uuid4()}</uuid><duration>{seq_dur}</duration>'
            f'<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate><name>{escape(plan["name"])}</name><media>'
            f'<video><format><samplecharacteristics><rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>'
            f'<width>{plan.get("width",1920)}</width><height>{plan.get("height",1080)}</height>'
            f'<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format><track><enabled>TRUE</enabled></track></video>'
            '<audio><numOutputChannels>2</numOutputChannels><format><samplecharacteristics><depth>16</depth>'
            '<samplerate>48000</samplerate></samplecharacteristics></format>'
            '<outputs><group><index>1</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>1</index></channel></group>'
            '<group><index>2</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>2</index></channel></group></outputs>'
            f'{"".join(out_tracks)}</audio></media>'
            '<timecode><rate><timebase>30</timebase><ntsc>FALSE</ntsc></rate><string>00:00:00:00</string><frame>0</frame>'
            '<displayformat>NDF</displayformat></timecode></sequence></xmeml>\n')


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] in ('-h', '--help'):
        print(__doc__)
        sys.exit(0 if sys.argv[1:2] in (['-h'], ['--help']) else 2)
    plan = json.load(open(sys.argv[1]))
    open(sys.argv[2], 'w').write(build(plan))
    print('wrote', sys.argv[2])
