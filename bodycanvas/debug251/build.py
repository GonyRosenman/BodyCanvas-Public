"""Build a static, offline, past-only replay inspector from retained run files."""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timedelta
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parents[2]
ASSETS = Path(__file__).resolve().parent


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def rows(path):
    if path.exists():
        with path.open(encoding='utf-8') as f:
            for i, line in enumerate(f, 1):
                if line.strip():
                    try:
                        yield json.loads(line)
                    except ValueError as exc:
                        raise ValueError(f'{path}:{i}: invalid JSON') from exc


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def sampled(records, hz, time_key, transition=None):
    """First row per clock bin plus every declared semantic transition, causal."""
    output = []
    previous_bin = previous_transition = object()
    for row in sorted(records, key=lambda r: r[time_key]):
        bucket = math.floor(row[time_key] * hz)
        key = transition(row) if transition else None
        if bucket != previous_bin or key != previous_transition:
            output.append(row)
        previous_bin, previous_transition = bucket, key
    return output


def media_ref(path, output, embed):
    if not path or not path.exists():
        return None
    if embed:
        mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        return 'data:' + mime + ';base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
    return quote(os.path.relpath(path, output), safe='/')


def local_path(value):
    if not value:
        return None
    # Evidence sometimes originates in Windows; resolve only known drive paths.
    value = str(value).replace('\\', '/')
    if len(value) > 2 and value[1:3] == ':/':
        value = '/mnt/' + value[0].lower() + value[2:]
    p = Path(value)
    return p if p.is_absolute() else ROOT / p


def request_id(record):
    return record.get('requestId') or record.get('payload', {}).get('requestId')


def build_case(case, output, *, video=None, video_offset=None, embed=False, hz=10, phone_preview=False):
    case = Path(case).resolve()
    result = read_json(case / 'result.json')
    if not result or 'piece' not in result:
        raise ValueError(f'{case}: expected a retained livecoding case/result.json')
    duration = result['piece']['duration']
    sr = result.get('sampleRate', 48000)
    source = result.get('source', {})
    warnings = []
    manifest = []
    def evidence(name):
        p = case / name
        if p.exists():
            actual = digest(p)
            expected = result.get('sha256', {}).get(name)
            if expected and actual != expected:
                raise ValueError(f'{p}: retained result hash mismatch')
            manifest.append(dict(file=name, sha256=actual, bytes=p.stat().st_size))
        else:
            warnings.append(f'{name}: not retained')
        return list(rows(p))
    snapshots = evidence('snapshots.jsonl')
    responses = evidence('responses.jsonl')
    deliberation = evidence('deliberation.jsonl')
    admissions = evidence('receipts.jsonl')
    failures = evidence('failures.jsonl')
    updates = evidence('source-updates.jsonl')
    all_controls = evidence('controls.jsonl')
    all_states = evidence('state.jsonl')
    browser = evidence('browser-receipts.jsonl')
    notes = evidence('notes.jsonl')
    gestures = evidence('gesture-events.jsonl')
    features_log = evidence('features.jsonl') if (case / 'features.jsonl').exists() else []
    arrival_by_frame = {r['frame']: r['audioAt'] for r in updates if 'frame' in r and finite(r.get('audioAt'))}
    if snapshots:
        initial = snapshots[0].get('body', {}).get('current', {})
        if initial.get('lastFrame') is not None and snapshots[0].get('cutoffSample') == 0:
            arrival_by_frame.setdefault(initial['lastFrame'], 0)
    features = []
    if features_log:
        for r in features_log:
            if finite(r.get('audioAt')) and isinstance(r.get('view'), dict):
                features.append(dict(at=r['audioAt'], sourceAt=r.get('sourceAt'), frame=r.get('frame'), view=r['view']))
        feature_basis = 'Retained features.jsonl: exact view passed to browser update, after arrived observations.'
    else:
        by_frame = {}
        for s in snapshots:
            for r in s.get('body', {}).get('recent', []):
                if r.get('frame') in arrival_by_frame:
                    at = arrival_by_frame[r['frame']]
                else:
                    # No retained delivery witness: use request cutoff, never an invented earlier arrival.
                    at = s['cutoffSample'] / sr
                view = dict(time=at, lastObservationTime=r.get('time'), lastFrame=r.get('frame'),
                            fresh=True, values=r.get('values', {}), gates=r.get('gates', {}), motion=r.get('motion', {}))
                by_frame.setdefault(r.get('frame'), dict(at=at, sourceAt=r.get('time'), frame=r.get('frame'), view=view))
        features = list(by_frame.values())
        feature_basis = 'Sparse retained request body.recent records; delivery joined by source-updates frame. No continuous feature reconstruction.'
        warnings.append('Sparse historical features: values expire after220ms; gaps are unknown. Raw mesh coverage does not fill feature gaps.')
    features.sort(key=lambda r: r['at'])
    features = sampled(features, hz, 'at', lambda r: (r['view'].get('fresh'), tuple(sorted(r['view'].get('values', {})))))
    tracking = []
    prepared = local_path(source.get('prepared'))
    if prepared and prepared.exists():
        expected = source.get('preparedSha256')
        if expected and digest(prepared) != expected:
            raise ValueError(f'{prepared}: source hash mismatch')
        for r in rows(prepared):
            if r.get('frame') not in arrival_by_frame:
                continue  # Never show raw observations without retained delivery evidence.
            counts = {}
            for family in ('pose', 'pose_world', 'hands', 'face'):
                groups = r.get(family) or []
                if groups and isinstance(groups[0], dict):
                    groups = [groups]
                counts[family] = [len(g) for g in groups if isinstance(g, list)]
            tracking.append(dict(at=arrival_by_frame[r['frame']], frame=r['frame'], sourceAt=r['t_perf']-source.get('origin', 0),
                                 counts=counts, quality=r.get('mp_quality', {}), personPresent=r.get('person_present')))
        manifest.append(dict(file=str(prepared), sha256=digest(prepared), bytes=prepared.stat().st_size,
                             meaning='Streamed at build; only mesh counts/quality embedded.'))
    else:
        warnings.append('Original prepared rows unavailable: full tracking coverage unknown.')
    tracking.sort(key=lambda r: r['at'])
    controls = sampled(all_controls, hz, 'at', lambda r: (r.get('fresh'), r.get('revision'), json.dumps(r.get('trajectory'), sort_keys=True)))
    # Keep bounded snapshots; do not duplicate their complete rolling execution histories.
    states = []
    for r in all_states:
        st = r.get('state', {})
        states.append(dict(at=r['at'], state={k: st[k] for k in ('revision','program','pendingScore','trajectories','eventPhrases','instruments','pad','coupling','effects','errors') if k in st}))
    request_map = {}
    def req(rid):
        return request_map.setdefault(rid, dict(id=rid, snapshot=None, dispatchedAt=None, arrivalAt=None, settledAt=None,
                                                admission=None, response=None, transport=None, lifecycle=[], execution=[]))
    for s in snapshots:
        rid = s.get('requestId')
        if not rid:
            continue
        r = req(rid)
        r['snapshot'] = s
        r['cutoffAt'] = s['cutoffSample'] / sr
        model_file = case.parent / 'director' / rid / 'model-input.json'
        stdin_file = case.parent / 'director' / rid / 'stdin.txt'
        model_input = read_json(model_file)
        model_origin = str(model_file)
        if model_input is None and stdin_file.exists():
            raw = stdin_file.read_text(encoding='utf-8').partition('\n')[2]
            try:
                model_input = json.loads(raw)
                model_origin = str(stdin_file)
            except ValueError:
                pass
        if model_input is not None:
            if isinstance(model_input, dict) and model_input.get('format') == 'bodycanvas.livecoding-context/1':
                from ..livecoding.context import decode_projection
                model_input = decode_projection(model_input)
            r['modelInput'] = dict(retainedFile=model_origin, decoded=model_input,
                                   meaning='Decoded retained model JSON; instruction prefix and output schema are separate artifacts.')
        else:
            r['modelInput'] = None
        r['feedbackSelection'] = read_json(case.parent / 'director' / rid / 'feedback-view.json')
        r['initialization'] = s.get('music', {}).get('program', {}).get('score') is None and s['cutoffSample'] == 0
        tp = case.parent / 'director' / rid / 'transport-result.json'
        tr = read_json(tp)
        if tr:
            # No raw event item text/reasoning; only declared final decision from arrival log below.
            r['transport'] = {k: tr.get(k) for k in ('startedAt','elapsedSeconds','firstEventSeconds','exitCode','issues','usage','ownedProcessSettled','requestSha256','modelInputSha256','responseSha256')}
            if tr.get('startedAt') and finite(tr.get('elapsedSeconds')):
                r['transport']['completedAt'] = (datetime.fromisoformat(tr['startedAt']) + timedelta(seconds=tr['elapsedSeconds'])).isoformat()
            manifest.append(dict(file=str(tp.relative_to(case.parent)), sha256=digest(tp), bytes=tp.stat().st_size))
    for record in deliberation:
        rid = request_id(record)
        if not rid:
            continue
        r = req(rid)
        r['lifecycle'].append(record)
        if record.get('kind') == 'dispatched':
            r['dispatchedAt'] = record.get('at')
        if record.get('kind') == 'settled':
            r['settledAt'] = record.get('at')
    for record in responses:
        rid = request_id(record.get('decision', {}))
        if not rid:
            continue
        r = req(rid)
        r['arrivalAt'] = record.get('arrivalSeconds')
        r['response'] = record.get('decision')
        r['admission'] = record.get('admission')
        if r['transport'] is None:
            r['transport'] = record.get('transportReceipt')
    for record in admissions:
        if request_id(record):
            req(request_id(record))['admission'] = record
    for record in failures:
        if request_id(record):
            req(request_id(record))['lifecycle'].append(record)
    # Execution witnesses require an explicit request/revision identity, never inferred from temporal proximity.
    for record in browser:
        rid = record.get('requestId') or record.get('scoreRevision') or record.get('revision')
        if rid in request_map:
            req(rid)['execution'].append(record)
    requests = list(request_map.values())
    for r in requests:
        r.setdefault('cutoffAt', r['dispatchedAt'])
        r.setdefault('initialization', False)
        if not r['initialization'] and r['dispatchedAt'] is None:
            warnings.append(f"{r['id']}: no retained dispatch receipt; cutoff is input time, not dispatch time.")
    audio = case / 'mix.wav'
    if audio.exists():
        actual = digest(audio)
        expected = result.get('sha256', {}).get('mix.wav')
        if expected and actual != expected:
            raise ValueError(f'{audio}: mix hash mismatch')
        manifest.append(dict(file='mix.wav', sha256=actual, bytes=audio.stat().st_size))
    else:
        warnings.append('mix.wav unavailable; timeline-only replay.')
    camera = local_path(video) if video else local_path(source.get('video'))
    if camera and camera.exists() and video is None and source.get('videoRecordedSha256') and digest(camera) != source['videoRecordedSha256']:
        raise ValueError(f'{camera}: camera hash mismatch')
    if camera and camera.exists():
        manifest.append(dict(file=str(camera), sha256=digest(camera), bytes=camera.stat().st_size))
    else:
        warnings.append('Camera unavailable. Choose a local file with the camera picker.')
    preview_receipt = None
    if phone_preview:
        if not video or not camera or not camera.exists():
            raise ValueError('Phone preview requires a provided validated review MP4.')
        preview_receipt = read_json(camera.parent / 'receipt.json')
        if not preview_receipt:
            raise ValueError('Phone preview requires export receipt.json beside the MP4.')
        original_case = local_path(preview_receipt.get('sourceCase'))
        if (not original_case or original_case.resolve() != case or
            preview_receipt.get('sourceMixSha256') != digest(audio) or
            preview_receipt.get('outputSha256') != digest(camera) or
            preview_receipt.get('comparison') is not None or
            preview_receipt.get('sourceStart') != 0 or
            preview_receipt.get('sourceDuration') != duration or
            preview_receipt.get('outputDuration') != duration):
            raise ValueError('Phone preview receipt does not match this exact full-case WAV/video/window.')
        if video_offset not in (None, 0):
            raise ValueError('Phone preview is time-zero; video offset must be0.')
    if video_offset is None:
        video_offset = source.get('videoOffset', 0) if video is None else 0
    return dict(id=case.parent.name + '/' + case.name, title=result['piece'].get('title', case.name), duration=duration,
                source=source, featureBasis=feature_basis, sampleHz=hz, warnings=warnings, manifest=manifest,
                media=dict(audio=media_ref(None if phone_preview else audio, output, embed), video=media_ref(camera, output, embed),
                           master='video' if phone_preview else 'audio', phonePreview=phone_preview, previewReceipt=preview_receipt,
                           videoOffset=video_offset, embedded=embed,
                           audioMeaning=(f'AAC phone preview, fixed export gain{preview_receipt.get("gainDb")}dB. MP4 is the single audio/video master. Exact WAV retained in original run: {audio}.' if phone_preview else 'Exact retained mix.wav, unchanged. Camera is muted; WAV is master clock.'),
                           videoMeaning='Original camera PTS join is approximate. Explicit video override assumes a time-zero review export; use --video-offset otherwise.'),
                requests=requests, conditionMeanings=(snapshots[0].get('capabilities',{}).get('conditionMeanings',{}) if snapshots else {}), features=features, tracking=tracking, controls=controls, states=states,
                notes=sorted(notes, key=lambda r:r['at']), gestures=sorted(gestures,key=lambda r:r.get('receivedAt',r.get('time',0))),
                browser=sorted(browser,key=lambda r:r.get('at',0)), story=result['piece'].get('narrative', []))


def write_review(cases, out, *, embed=False, hz=10, bundle=False, phone_preview=False):
    out = Path(out).resolve()
    if out.exists():
        raise FileExistsError(f'Fresh output required: {out}')
    if not out.is_relative_to(ROOT / 'outputs'):
        raise ValueError('Output must be a fresh directory below project outputs/')
    if not finite(hz) or not 1 <= hz <= 30:
        raise ValueError('Feature/control sample rate must be1..30Hz')
    # Validate all inputs before making an output folder.
    built = [build_case(Path(c['path']), out, video=c.get('video'), video_offset=c.get('videoOffset'), embed=embed, hz=hz, phone_preview=c.get('phonePreview', phone_preview)) for c in cases]
    for item,config in zip(built,cases):
        if config.get('label'):
            item['originalTitle']=item['title'];item['title']=str(config['label'])[:120]
    if not built:
        raise ValueError('At least one case required')
    if embed and bundle:
        raise ValueError('Choose embedded HTML or relative media bundle, not both.')
    out.mkdir(parents=True)
    bundled = []
    if bundle:
        import shutil
        (out/'media').mkdir()
        for index, c in enumerate(built):
            for kind in ('audio', 'video'):
                url = c['media'].get(kind)
                if not url:
                    continue
                src = (out/unquote(url)).resolve()
                dest = out/'media'/f'{index:02d}-{kind}{src.suffix}'
                shutil.copyfile(src, dest)
                c['media'][kind] = 'media/' + dest.name
                bundled.append(dict(file=str(dest.relative_to(out)), bytes=dest.stat().st_size, sha256=digest(dest)))
    payload = json.dumps(dict(schema='bodycanvas.debug251/1', cases=built), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    payload = payload.replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029','\\u2029')
    html = (ASSETS / 'template.html').read_text().replace('/* STYLE */', (ASSETS/'style.css').read_text())
    html = html.replace('/* CORE */', (ASSETS/'replay.js').read_text()).replace('/* UI */',(ASSETS/'ui.js').read_text()).replace('"DATA_PLACEHOLDER"',payload)
    (out/'index.html').write_text(html,encoding='utf-8')
    report = dict(schema='bodycanvas.debug251-build/1', output=str(out/'index.html'), bytes=(out/'index.html').stat().st_size,
                  htmlSha256=digest(out/'index.html'), embeddedMedia=embed, bundledMedia=bundled, sampleHz=hz,
                  cases=[dict(id=c['id'], duration=c['duration'], requests=len(c['requests']), features=len(c['features']),
                              tracking=len(c['tracking']), controls=len(c['controls']), notes=len(c['notes']), warnings=c['warnings'], manifest=c['manifest']) for c in built])
    (out/'BUILD.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', action='append', default=[], help='Repeat retained case folder paths.')
    p.add_argument('--cases', action='append', default=[], help='JSON array literal or file; strings or {path,video,videoOffset} entries.')
    p.add_argument('--video',help='Camera/review file override for one --case; muted, exact WAV remains master.')
    p.add_argument('--video-offset',type=float,help='Camera currentTime = WAV time + offset; review exports usually0.')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--embed-media',action='store_true',help='Single portable HTML, including exact WAV and selected video (can be large).')
    p.add_argument('--bundle-media',action='store_true',help='Copy selected media beside index.html for an offline ZIP package.')
    p.add_argument('--phone-preview',action='store_true',help='Use provided receipt-validated full phone MP4 as one unmuted AAC audio/video master.')
    p.add_argument('--sample-hz',type=float,default=10)
    a=p.parse_args(argv)
    cases=[dict(path=s)for s in a.case]
    for spec in a.cases:
        spec=spec.strip()
        entries=json.loads(spec if spec.startswith('[') else Path(spec).read_text())
        if not isinstance(entries,list):p.error('--cases must contain a JSON array')
        cases.extend(dict(path=x)if isinstance(x,str)else x for x in entries)
    if a.video or a.video_offset is not None:
        if len(cases)!=1:p.error('--video/--video-offset require exactly one case; use JSON entries for multiple cases')
        cases[0].update(video=a.video,videoOffset=a.video_offset)
    try:
        print(json.dumps(write_review(cases,a.out,embed=a.embed_media,hz=a.sample_hz,bundle=a.bundle_media,phone_preview=a.phone_preview),indent=2))
    except (ValueError,FileNotFoundError,FileExistsError)as exc:
        p.error(str(exc))
    return 0
