#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lite-v1 runner: GitHub Actions (ubuntu-latest) 안에서 43개 lite 팩을 공개 원본 URL에서 조립해
`lite-v1` prerelease 자산으로 업로드하고, 맨 마지막에 매니페스트 2개를 게시한다.

모드:
  --mode build              원본 내려받기 → 팩별 조립 → 로컬 검증 → 즉시 업로드 → zip 삭제 → run_report.json
  --mode publish-manifests  43개 zip 자산 100% 확인 후 매니페스트 2개 게시 (실제 zip 해시로 필요 시 갱신)
  --mode post-verify        릴리스 상태(45개 자산·prerelease·latest 불변) 재확인
  (로컬 연습용) --mode build --local-sources --skip-upload --only lite-core-15 ...
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = os.environ.get('LITE_REPO', 'hoojiwara4742-boop/Exvius-Ko-story-Pack')
TAG = 'lite-v1'
URL_BASE = 'https://github.com/hoojiwara4742-boop/Exvius-Ko-story-Pack/releases/download/lite-v1/'
EXPECTED_LATESTS = 'v143.15.2'
MIB = 1024 * 1024
HARD_ZIP_BYTES = 450 * MIB
APP_LIMIT = 2147483648
MAX_PACKS = 1000
MAX_MANIFEST_BYTES = 524288
CHUNK = 1 << 20
MANIFEST_NAMES = ['latest-lite.json', 'optional-movies.json']


def now_utc():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def log(msg):
    print(f'[{now_utc()}] {msg}', flush=True)


def sha256_file(p: Path):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(CHUNK), b''):
            h.update(b)
    return h.hexdigest()


def out_dir() -> Path:
    return Path(os.environ.get('LITE_OUT') or (Path.cwd() / 'lite-run'))


def report_dir() -> Path:
    return Path(os.environ.get('LITE_REPORT_DIR') or (Path.cwd() / 'lite-run-out'))


# ── GitHub API ────────────────────────────────────────────────────────────────
def gh_token():
    t = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if not t:
        raise RuntimeError('GH_TOKEN/GITHUB_TOKEN 없음')
    return t


def api_get(path: str):
    req = urllib.request.Request('https://api.github.com' + path, headers={
        'Authorization': f'Bearer {gh_token()}',
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'lite-v1-runner/1.0',
    })
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode('utf-8'))
        except Exception as e:  # noqa
            if attempt == 4:
                raise
            log(f'[api-retry] GET {path} attempt {attempt}: {type(e).__name__}: {e}')
            time.sleep(3 * attempt)


def get_release():
    rel = api_get(f'/repos/{REPO}/releases/tags/{TAG}')
    if rel.get('tag_name') != TAG:
        raise RuntimeError(f'릴리스 태그 불일치: {rel.get("tag_name")}')
    if not rel.get('prerelease') or rel.get('draft'):
        raise RuntimeError(f'lite-v1 상태가 prerelease=true·draft=false 가 아님: prerelease={rel.get("prerelease")} draft={rel.get("draft")}')
    return rel


def assets_map(rel):
    return {a['name']: a for a in rel.get('assets', [])}


def gh_upload(path: Path):
    cmd = ['gh', 'release', 'upload', TAG, str(path), '--repo', REPO, '--clobber']
    r = subprocess.run(cmd, env=os.environ.copy(), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'gh release upload 실패 rc={r.returncode} file={path.name}\nSTDOUT:{r.stdout[-1500:]}\nSTDERR:{r.stderr[-1500:]}')


# ── 다운로드 (curl, 이어받기+재시도) ─────────────────────────────────────────
def download_source(s, dest: Path):
    sid = s['id']
    want_size = int(s['size'])
    want_sha = s['sha256']
    if dest.exists():
        if dest.stat().st_size == want_size and sha256_file(dest) == want_sha:
            return {'id': sid, 'size': want_size, 'seconds': 0.0, 'skipped': True, 'attempts': 0}
        dest.unlink()
    part = dest.with_name(dest.name + '.part')
    t0 = time.time()
    attempts = 0
    last_err = ''
    while attempts < 7:
        attempts += 1
        cmd = ['curl', '-sS', '-L', '--fail', '--connect-timeout', '30',
               '--speed-time', '120', '--speed-limit', '1024',
               '--retry', '3', '--retry-delay', '3', '-o', str(part)]
        if part.exists() and part.stat().st_size > 0:
            cmd += ['-C', '-']
        cmd.append(s['url'])
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and part.exists() and part.stat().st_size == want_size:
            sha = sha256_file(part)
            if sha == want_sha:
                part.replace(dest)
                secs = round(time.time() - t0, 1)
                return {'id': sid, 'size': want_size, 'seconds': secs, 'skipped': False, 'attempts': attempts,
                        'mbps': round(want_size / 1e6 / max(secs, 0.1), 1)}
            last_err = f'sha256 mismatch got={sha[:16]} want={want_sha[:16]}'
            part.unlink(missing_ok=True)
        else:
            last_err = f'curl rc={r.returncode} stderr={r.stderr.strip()[:200]}'
            if r.returncode not in (18, 28, 33, 56):  # 치명 오류면 part 삭제 후 재시도
                part.unlink(missing_ok=True)
        log(f'[dl-retry] {sid} attempt {attempts}: {last_err}')
        time.sleep(min(3 * attempts, 15))
    raise RuntimeError(f'원본 다운로드 실패 {sid}: {last_err}')


# ── zip 검증 ─────────────────────────────────────────────────────────────────
def verify_zip(tp, zp: Path, rep):
    errs = []
    if not zp.is_file():
        return ['zip 파일 없음']
    size = zp.stat().st_size
    if size != rep['zip_bytes']:
        errs.append(f'크기 불일치 file={size} rep={rep["zip_bytes"]}')
    if size > HARD_ZIP_BYTES:
        errs.append(f'450 MiB 초과 {size}')
    if size >= APP_LIMIT:
        errs.append('2 GiB 상한 위반')
    if not zipfile.is_zipfile(zp):
        return errs + ['is_zipfile False']
    with zipfile.ZipFile(zp) as z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        exp_names = [e['path'] for e in tp['entries']]
        if names != exp_names:
            errs.append(f'항목 이름/순서 불일치 {len(names)} vs {len(exp_names)}')
        if len(names) != len(set(names)):
            errs.append('중복 항목 이름')
        if any(i.is_dir() for i in infos):
            errs.append('디렉터리 항목 존재')
        if len(infos) != int(tp['n_entries']):
            errs.append(f'항목 수 불일치 {len(infos)} != {tp["n_entries"]}')
        usum = sum(i.file_size for i in infos)
        if usum != int(tp['unpackedSize']) or usum != rep.get('unpackedSize'):
            errs.append(f'unpackedSize 불일치 {usum} / recipe {tp["unpackedSize"]} / rep {rep.get("unpackedSize")}')
        bad_comp = []; bad_crc = []
        for i, e in zip(infos, tp['entries']):
            want = zipfile.ZIP_DEFLATED if e['compress'] == 'deflate' else zipfile.ZIP_STORED
            if i.compress_type != want:
                bad_comp.append(i.filename)
            if e.get('crc32') is not None and (i.CRC & 0xffffffff) != e['crc32']:
                bad_crc.append(i.filename)
        if bad_comp:
            errs.append(f'압축 방식 불일치 {bad_comp[:3]}')
        if bad_crc:
            errs.append(f'CRC 불일치 {bad_crc[:3]}')
        bad = z.testzip()
        if bad is not None:
            errs.append(f'testzip 실패 {bad}')
    return errs


# ── 매니페스트 검증 (verify_450.py 규칙 축약) ────────────────────────────────
def validate_manifest(m: dict, label: str):
    errs = []
    if m.get('schema') != 1: errs.append('schema!=1')
    if not isinstance(m.get('revision'), int) or isinstance(m.get('revision'), bool) or m['revision'] < 1: errs.append('revision')
    if not isinstance(m.get('minAppVersionCode'), int) or m['minAppVersionCode'] < 1: errs.append('minAppVersionCode')
    packs = m.get('packs')
    if not isinstance(packs, list) or not (1 <= len(packs) <= MAX_PACKS):
        return errs + ['packs count']
    ids = set()
    for i, p in enumerate(packs):
        pid = str(p.get('id', ''))
        if not pid or pid in ids: errs.append(f'packs[{i}].id')
        ids.add(pid)
        if p.get('url') != URL_BASE + pid + '.zip': errs.append(f'packs[{i}].url')
        if p.get('file') != pid + '.zip': errs.append(f'packs[{i}].file')
        sh = str(p.get('sha256', ''))
        if not (len(sh) == 64 and all(c in '0123456789abcdef' for c in sh)): errs.append(f'packs[{i}].sha256')
        s = p.get('size'); u = p.get('unpackedSize')
        if not (isinstance(s, int) and 1 <= s < APP_LIMIT): errs.append(f'packs[{i}].size')
        if not (isinstance(u, int) and u >= 1): errs.append(f'packs[{i}].unpackedSize')
    return errs


# ── build ────────────────────────────────────────────────────────────────────
def load_expected():
    exp = {}
    for line in (HERE / 'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        sha, fn = line.split(None, 1)
        fn = os.path.basename(fn.strip().lstrip('*'))
        if fn.endswith('.zip'):
            exp[fn] = sha
    return exp


def run_build(args):
    sys.path.insert(0, str(HERE))
    import build_pack as bp  # noqa

    recipe = json.loads((HERE / 'build_plan_b_recipe.json').read_text(encoding='utf-8'))
    tps = recipe['targetPacks']
    plan = json.loads((HERE / 'source_plan.json').read_text(encoding='utf-8'))['sources']
    exp_sums = load_expected()
    orig_lite = {p['id']: p for p in json.loads((HERE / 'latest-lite.json').read_text(encoding='utf-8'))['packs']}
    orig_opt = {p['id']: p for p in json.loads((HERE / 'optional-movies.json').read_text(encoding='utf-8'))['packs']}
    orig_pack = {**orig_lite, **orig_opt}

    out = out_dir()
    src_dir = out / 'sources'
    build_dir = out / 'build'
    rdir = report_dir()
    for d in (src_dir, build_dir, rdir):
        d.mkdir(parents=True, exist_ok=True)

    # 로컬 테스트면 원래 source_plan 경로(단일 파일) 사용, 아니면 전부 URL 다운로드 파일 경로로 치환
    plan_sources = {}
    for sid, s in plan.items():
        s2 = dict(s)
        if args.local_sources:
            s2['mode'] = 'single'
            # 원래 path(단일) 그대로. parts/remote 는 로컬 테스트 미지원
        else:
            s2['mode'] = 'single'
            s2['path'] = str(src_dir / (sid + '.zip'))
        plan_sources[sid] = s2

    only = set(args.only.split(',')) if args.only else None
    if only:
        tps = [t for t in tps if t['id'] in only]

    # 릴리스 상태 확인 (업로드 안 할 때는 생략 가능)
    rel = None
    assets = {}
    if not args.skip_upload:
        rel = get_release()
        assets = assets_map(rel)
        log(f'release {TAG} id={rel["id"]} prerelease={rel["prerelease"]} draft={rel["draft"]} assets={len(assets)}')

    # 소스별 마지막 사용 팩 인덱스
    last_use = {}
    for i, t in enumerate(tps):
        for sid in t['source_packs']:
            last_use[sid] = i
    first_use = {}
    for i, t in enumerate(tps):
        for sid in t['source_packs']:
            first_use.setdefault(sid, i)

    verified_sources = set()
    if args.local_sources:
        for sid, s in plan_sources.items():
            pp = s.get('path')
            if pp and Path(pp).exists() and Path(pp).stat().st_size == int(s['size']):
                verified_sources.add(sid)

    dl_log = []
    total_dl_bytes = 0
    packs_report = []
    t_start = time.time()

    def ensure_downloads(tp):
        nonlocal total_dl_bytes
        todo = []
        for sid in tp['source_packs']:
            if sid in verified_sources:
                continue
            s = plan_sources[sid]
            p = Path(s['path'])
            if p.exists() and p.stat().st_size == int(s['size']) and (args.local_sources or sha256_file(p) == s['sha256']):
                verified_sources.add(sid)
                continue
            todo.append(s)
        if not todo:
            return
        if args.local_sources:
            missing = [s['id'] for s in todo if not Path(s['path']).exists()]
            raise RuntimeError(f'로컬 소스 없음: {missing}')
        # 병렬 다운로드 (최대 4)
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(download_source, s, Path(s['path'])): s for s in todo}
            for fut in as_completed(futs):
                s = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:
                    for f2 in futs:
                        f2.cancel()
                    raise
                verified_sources.add(s['id'])
                dl_log.append(r)
                total_dl_bytes += r['size']
                log(f"[dl] {r['id']:24s} {r['size']/1e6:8.1f} MB in {r['seconds']:6.1f}s"
                    + (f" ({r.get('mbps')} MB/s)" if not r['skipped'] else ' (cached)')
                    + (f" attempts={r['attempts']}" if r.get('attempts', 1) > 1 else ''))

    for i, tp in enumerate(tps):
        pid = tp['id']
        t0 = time.time()
        log(f'=== [{i+1}/{len(tps)}] {pid} ({tp["channel"]}/{tp["category"]}) sources={len(tp["source_packs"])} entries={tp["n_entries"]}')
        ensure_downloads(tp)

        t_build = time.time()
        rep = bp.build_one(tp, recipe, plan_sources, {}, build_dir, force=True)
        build_secs = round(time.time() - t_build, 1)
        zp = build_dir / (pid + '.zip')

        verr = verify_zip(tp, zp, rep)
        if verr:
            raise RuntimeError(f'{pid} zip 검증 실패: {verr}')

        exp_sha = exp_sums.get(pid + '.zip')
        exp_size = orig_pack[pid]['size']
        exp_orig_sha = orig_pack[pid]['sha256']
        match_sums = (rep['sha256'] == exp_sha)
        match_manifest = (rep['sha256'] == exp_orig_sha and rep['zip_bytes'] == exp_size)
        log(f"[built+verified] {pid} {rep['zip_bytes']:,} B sha={rep['sha256'][:16]} "
            f"match_SHA256SUMS={match_sums} match_manifest={match_manifest} build={build_secs}s")

        # 업로드
        upload_action = 'skip_upload(local)'
        upload_secs = 0.0
        if not args.skip_upload:
            a = assets.get(pid + '.zip')
            digest = 'sha256:' + rep['sha256']
            if a and a.get('size') == rep['zip_bytes'] and a.get('digest') == digest and (a.get('state', 'uploaded') == 'uploaded'):
                upload_action = 'skipped_existing(asset digest identical)'
            else:
                tu = time.time()
                gh_upload(zp)
                upload_secs = round(time.time() - tu, 1)
                upload_action = 'uploaded' if not a else 'uploaded(clobber replaced)'
                assets[pid + '.zip'] = {'name': pid + '.zip', 'size': rep['zip_bytes'], 'digest': digest, 'state': 'uploaded'}
            log(f'[upload] {pid} -> {upload_action} {upload_secs}s')

        # 출력 zip 삭제 (디스크 절약)
        try:
            zp.unlink()
        except FileNotFoundError:
            pass
        bp_json = build_dir / (pid + '.build.json')
        if bp_json.exists():
            bp_json.unlink()

        # 마지막 사용 원본 삭제 (로컬 테스트 모드에서는 로컬 파일을 건드리지 않음)
        freed = []
        if not args.local_sources:
            for sid in tp['source_packs']:
                if last_use.get(sid) == i and sid in verified_sources:
                    p = Path(plan_sources[sid]['path'])
                    try:
                        p.unlink()
                    except FileNotFoundError:
                        pass
                    verified_sources.discard(sid)
                    freed.append(sid)
        if freed:
            log(f'[cleanup] sources removed (last use): {", ".join(freed)}')

        packs_report.append(collections.OrderedDict([
            ('id', pid), ('channel', tp['channel']), ('category', tp['category']),
            ('n_entries', int(tp['n_entries'])), ('unpackedSize', int(rep['unpackedSize'])),
            ('zip_bytes', int(rep['zip_bytes'])), ('sha256', rep['sha256']),
            ('deflate_entries', int(rep.get('deflate_entries', 0))), ('stored_entries', int(rep.get('stored_entries', 0))),
            ('expected_sha256', exp_orig_sha), ('expected_size', int(exp_size)),
            ('match_SHA256SUMS', bool(match_sums)), ('match_manifest', bool(match_manifest)),
            ('zip_verify_ok', True), ('upload_action', upload_action),
            ('build_seconds', build_secs), ('upload_seconds', upload_secs),
            ('total_seconds', round(time.time() - t0, 1)),
        ]))
        # 중간 저장 (실패 대비)
        write_report(packs_report, t_start, total_dl_bytes, dl_log, rel, complete=False)

    report = write_report(packs_report, t_start, total_dl_bytes, dl_log, rel, complete=True)
    matched = sum(1 for p in packs_report if p['match_manifest'])
    log(f'BUILD SUMMARY packs={len(packs_report)} match_manifest={matched}/{len(packs_report)} '
        f'zip_bytes={sum(p["zip_bytes"] for p in packs_report):,} dl_bytes={total_dl_bytes:,} '
        f'elapsed={round(time.time()-t_start,1)}s')
    return 0


def write_report(packs_report, t_start, total_dl_bytes, dl_log, rel, complete):
    rep = collections.OrderedDict([
        ('schema', 'ffbe-lite-v1-runner-report/1'),
        ('generatedAt', now_utc()),
        ('complete', bool(complete)),
        ('repo', REPO), ('tag', TAG),
        ('releaseId', rel.get('id') if rel else None),
        ('runId', os.environ.get('GITHUB_RUN_ID')),
        ('runUrl', (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID')}"
                    if os.environ.get('GITHUB_RUN_ID') else None)),
        ('python', sys.version),
        ('zlib', {'compiled': getattr(__import__('zlib'), 'ZLIB_VERSION', None), 'runtime': getattr(__import__('zlib'), 'ZLIB_RUNTIME_VERSION', None)}),
        ('sourceDownloads', dl_log),
        ('sourceDownloadBytes', total_dl_bytes),
        ('packs', packs_report),
        ('totals', {
            'packs': len(packs_report),
            'zip_bytes': sum(p['zip_bytes'] for p in packs_report),
            'unpacked_bytes': sum(p['unpackedSize'] for p in packs_report),
            'match_SHA256SUMS': sum(1 for p in packs_report if p['match_SHA256SUMS']),
            'match_manifest': sum(1 for p in packs_report if p['match_manifest']),
        }),
        ('elapsedSeconds', round(time.time() - t_start, 1)),
    ])
    rdir = report_dir(); rdir.mkdir(parents=True, exist_ok=True)
    tmp = rdir / 'run_report.json.tmp'
    tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, rdir / 'run_report.json')
    return rep


# ── publish-manifests ────────────────────────────────────────────────────────
def build_manifests(packs, rdir: Path):
    """실제 zip 해시·크기로 매니페스트 2개를 만든다. 변경이 없으면 원본 바이트 그대로(해시 동일)."""
    rdir.mkdir(parents=True, exist_ok=True)
    report_manifests = {}
    changed_total = []
    for mname in MANIFEST_NAMES:
        orig_bytes = (HERE / mname).read_bytes()
        man = json.loads(orig_bytes.decode('utf-8'))
        changed = []
        for p in man['packs']:
            r = packs[p['id']]
            if r is None:
                raise RuntimeError(f'{mname}:{p["id"]} 리포트 없음')
            if p['unpackedSize'] != r['unpackedSize']:
                raise RuntimeError(f'{mname}:{p["id"]} unpackedSize 불일치')
            if p['size'] != r['zip_bytes'] or p['sha256'] != r['sha256']:
                changed.append({'manifest': mname, 'id': p['id'], 'old_size': p['size'], 'old_sha256': p['sha256'],
                                'new_size': r['zip_bytes'], 'new_sha256': r['sha256']})
                p['size'] = r['zip_bytes']; p['sha256'] = r['sha256']
        man['downloadBytes'] = sum(p['size'] for p in man['packs'])
        man['installedBytes'] = sum(p['unpackedSize'] for p in man['packs'])
        if mname == 'optional-movies.json':
            for c in man.get('categories', []):
                c['downloadBytes'] = sum(packs[q]['zip_bytes'] for q in c['packs'])
                c['installedBytes'] = sum(packs[q]['unpackedSize'] for q in c['packs'])
                c['entries'] = sum(packs[q]['n_entries'] for q in c['packs'])
        if mname == 'latest-lite.json':
            assert man['revision'] == 5000 and man['channel'] == 'lite' and len(man['packs']) == 30
        else:
            assert man['revision'] == 5001 and man['channel'] == 'lite-optional-movies' and len(man['packs']) == 13
        new_bytes = json.dumps(man, ensure_ascii=False, indent=1).encode('utf-8') if changed else orig_bytes
        verrs = validate_manifest(man, mname)
        if verrs:
            raise RuntimeError(f'{mname} 검증 실패: {verrs[:10]}')
        if len(new_bytes) > MAX_MANIFEST_BYTES:
            raise RuntimeError(f'{mname} 크기 초과 {len(new_bytes)}')
        (rdir / mname).write_bytes(new_bytes)
        report_manifests[mname] = {'size': len(new_bytes), 'sha256': hashlib.sha256(new_bytes).hexdigest(),
                                   'changedPacks': len(changed), 'orig_sha256': hashlib.sha256(orig_bytes).hexdigest()}
        changed_total.extend(changed)
    return report_manifests, changed_total


def run_publish(args):
    rdir = report_dir()
    rep = json.loads((rdir / 'run_report.json').read_text(encoding='utf-8'))
    if not rep.get('complete'):
        raise RuntimeError('run_report.json 이 complete=false (빌드 단계 미완료) → 매니페스트 게시 중단')
    packs = {p['id']: p for p in rep['packs']}
    if len(packs) != 43 or len(rep['packs']) != 43:
        raise RuntimeError(f'예상 43팩 아님: {len(rep["packs"])}')

    rel = get_release()
    assets = assets_map(rel)
    # 43개 zip 자산 100% 확인
    errs = []
    for pid, p in packs.items():
        a = assets.get(pid + '.zip')
        if not a:
            errs.append(f'{pid}.zip 없음'); continue
        if a.get('size') != p['zip_bytes']:
            errs.append(f'{pid}.zip size {a.get("size")} != {p["zip_bytes"]}')
        if a.get('digest') and a.get('digest') != 'sha256:' + p['sha256']:
            errs.append(f'{pid}.zip digest 불일치')
        if a.get('state', 'uploaded') != 'uploaded':
            errs.append(f'{pid}.zip state={a.get("state")}')
    extra = sorted(set(assets) - {pid + '.zip' for pid in packs} - set(MANIFEST_NAMES))
    if extra:
        errs.append(f'예상 외 자산 존재: {extra}')
    if errs:
        raise RuntimeError('43개 zip 자산 확인 실패 → 매니페스트 게시 중단: ' + ' | '.join(errs[:10]))
    log(f'43/43 zip assets confirmed in release (size+digest match), assets={len(assets)}')

    report_manifests, changed_total = build_manifests(packs, rdir)
    for mname in MANIFEST_NAMES:
        m = report_manifests[mname]
        log(f'MANIFEST {mname}: size={m["size"]} sha256={m["sha256"]} changedPacks={m["changedPacks"]}'
            + (' (원본 바이트 그대로)' if m['changedPacks'] == 0 else ''))
    for c in changed_total:
        log(f'  changed {c["manifest"]} {c["id"]}: size {c["old_size"]}->{c["new_size"]} sha {c["old_sha256"][:12]}->{c["new_sha256"][:12]}')

    if not args.skip_upload:
        # 매니페스트 2개 맨 마지막 업로드
        for mname in MANIFEST_NAMES:
            gh_upload(rdir / mname)
            log(f'[upload] {mname} uploaded')
        # 사후 API 확인 (자산 크기·digest)
        rel2 = api_get(f'/repos/{REPO}/releases/tags/{TAG}')
        a2 = assets_map(rel2)
        for mname in MANIFEST_NAMES:
            a = a2.get(mname)
            m = report_manifests[mname]
            if not a or a.get('size') != m['size']:
                raise RuntimeError(f'게시 후 {mname} 자산 확인 실패: {a}')
            if a.get('digest') and a.get('digest') != 'sha256:' + m['sha256']:
                raise RuntimeError(f'게시 후 {mname} digest 불일치: {a.get("digest")} != {m["sha256"]}')
        log('PUBLISH_MANIFESTS OK (2/2 uploaded & digest verified)')
    else:
        log('PUBLISH_MANIFESTS dry OK (skip_upload)')

    # publish report artifact
    (rdir / 'publish_report.json').write_text(json.dumps({
        'generatedAt': now_utc(), 'releaseId': rel.get('id'), 'manifests': report_manifests,
        'changedPacks': changed_total, 'totalChanged': len(changed_total),
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    return 0


# ── post-verify ──────────────────────────────────────────────────────────────
def run_post_verify(args):
    rdir = report_dir()
    rel = get_release()
    assets = assets_map(rel)
    errs = []
    if rel.get('prerelease') is not True or rel.get('draft') is not False:
        errs.append(f'prerelease/draft: {rel.get("prerelease")}/{rel.get("draft")}')
    lite = json.loads((rdir / 'latest-lite.json').read_text(encoding='utf-8'))
    opt = json.loads((rdir / 'optional-movies.json').read_text(encoding='utf-8'))
    allp = lite['packs'] + opt['packs']
    expected_names = {p['id'] + '.zip' for p in allp} | set(MANIFEST_NAMES)
    if len(assets) != 45:
        errs.append(f'자산 수 {len(assets)} != 45')
    if set(assets) != expected_names:
        errs.append(f'자산 이름 집합 불일치: missing={sorted(expected_names-set(assets))[:5]} extra={sorted(set(assets)-expected_names)[:5]}')
    if any(n.lower().endswith('.apk') for n in assets):
        errs.append('APK 자산 존재')
    for p in allp:
        a = assets.get(p['id'] + '.zip')
        if not a: continue
        if a.get('size') != p['size']: errs.append(f'{p["id"]}.zip size {a.get("size")} != {p["size"]}')
        if a.get('digest') and a.get('digest') != 'sha256:' + p['sha256']: errs.append(f'{p["id"]}.zip digest mismatch')
        if a.get('state', 'uploaded') != 'uploaded': errs.append(f'{p["id"]}.zip state {a.get("state")}')
    for mname in MANIFEST_NAMES:
        b = (rdir / mname).read_bytes()
        a = assets.get(mname)
        if not a: continue
        if a.get('size') != len(b): errs.append(f'{mname} size {a.get("size")} != {len(b)}')
        if a.get('digest') and a.get('digest') != 'sha256:' + hashlib.sha256(b).hexdigest():
            errs.append(f'{mname} digest mismatch')
    latest = api_get(f'/repos/{REPO}/releases/latest')
    if latest.get('tag_name') != EXPECTED_LATESTS:
        errs.append(f'releases/latest = {latest.get("tag_name")} != {EXPECTED_LATESTS}')
    for e in errs:
        log('POST_VERIFY FAIL ' + e)
    log(f'POST_VERIFY release id={rel.get("id")} tag={rel.get("tag_name")} prerelease={rel.get("prerelease")} '
        f'draft={rel.get("draft")} assets={len(assets)} latest={latest.get("tag_name")} errors={len(errs)}')
    if errs:
        return 1
    log('POST_VERIFY OK 45/45')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', required=True, choices=['build', 'publish-manifests', 'post-verify'])
    ap.add_argument('--only', default=None, help='(로컬 테스트용) 쉼표로 구분한 팩 id')
    ap.add_argument('--skip-upload', action='store_true', help='(로컬 테스트용) 업로드 생략')
    ap.add_argument('--local-sources', action='store_true', help='(로컬 테스트용) source_plan 원래 로컬 경로 사용')
    args = ap.parse_args()
    try:
        if args.mode == 'build':
            return run_build(args)
        if args.mode == 'publish-manifests':
            return run_publish(args)
        return run_post_verify(args)
    except Exception:
        traceback.print_exc()
        log('MODE FAILED: ' + args.mode)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
