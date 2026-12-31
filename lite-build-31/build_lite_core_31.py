#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lite-v1 부팅 수리 덧붙임 팩 `lite-core-31` 빌더 · 검증 · 게시 스크립트.

100% 표준 라이브러리(Python 3.8+) — GitHub Actions `ubuntu-latest` 와 로컬 테스트 공용.

하는 일
  1) `lite-movie-story-01.zip`(290,254,280 B) · `lite-movie-story-02.zip`(166,054,480 B) 만
     lite-v1 공개 릴리스에서 받아(또는 `--story-dir` 로 로컬 파일) 크기·sha256 을 optional-movies.json
     기준값으로 검증한다.
  2) 그 안에서 부팅 필수 tuto/PRE_TUTO 영화 CPK **3개만** 꺼내 `lite-core-31.zip` 으로 묶는다.
     기존 lite-core-01..30 과 같은 규칙(고정 날짜 2026-12-28 00:00:00 · STORE · 스트리밍 data descriptor ·
     항목 순서 레시피 그대로 · force_zip64=False) → 같은 입력이면 바이트까지 동일.
     항목마다 크기 · CRC32 · SHA-256 을 레시피 핀과 대조한다.
  3) `latest-lite.json` rev 6000 (기존 lite-core-01..30 객체는 바이트 그대로 + lite-core-31 append,
     합계 재계산) · `optional-movies.json` rev 6001 (13팩·분류·합계 그대로, revision / optionalOf.liteRevision
     만 6000 으로) 을 만든다. 실제 LiteManifestClient 검증 규칙(validateLite/validateOptional/crossCheck)을
     그대로 옮긴 검사로 매니페스트를 검증한다.
  4) `--mode all` 이 업로드를 포함할 때:
       - lite-core-31.zip 먼저 `gh release upload lite-v1 --clobber` → API 로 자산 size·digest 확인
       - 그 다음 맨 마지막에 latest-lite.json · optional-movies.json 을 `--clobber` 로 교체
       - 사후 API 검증: 릴리스 prerelease=true·draft=false·tag lite-v1 유지, 자산 46개(기존 43 zip 불변 +
         lite-core-31.zip + JSON 2), releases/latest 는 v143.15.2 그대로, 일반 latest.json·다른 릴리스 무수정.
     `--skip-upload` 이면 1)~3) + 로컬 검증까지만 하고 GitHub 를 건드리지 않는다.

  ※ 이 스크립트는 일반 latest.json · releases/latest · v143.15.2 · 기존 43개 zip 자산을 절대 건드리지 않는다.
    대상은 prerelease `lite-v1` 의 자산 3개(lite-core-31.zip 추가, 최신 매니페스트 2개 교체)뿐이다.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
import traceback
import urllib.request
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent

REPO = os.environ.get('LITE_REPO', 'hoojiwara4742-boop/Exvius-Ko-story-Pack')
TAG = 'lite-v1'
URL_BASE = 'https://github.com/hoojiwara4742-boop/Exvius-Ko-story-Pack/releases/download/lite-v1/'
LITE_URL = URL_BASE + 'latest-lite.json'
OPTIONAL_URL = URL_BASE + 'optional-movies.json'
LITE_ASSET_PREFIX = URL_BASE
GENERAL_ASSET_PREFIXES = (
    'https://github.com/hoojiwara4742-boop/Exvius-Ko-story-Pack/',
    'https://github.com/Elvlin/exvius-offline/',
)
EXPECTED_LATEST_TAG = 'v143.15.2'
EXPECTED_LATEST_ID = 500380481
EXPECTED_ASSET_COUNT_AFTER = 46  # 44 zip (43 + lite-core-31) + 2 JSON

MIB = 1024 * 1024
HARD_ZIP_BYTES = 450 * MIB           # 471,859,200
APP_LIMIT = 2147483648               # 2 GiB
MAX_MANIFEST_BYTES = 524288          # 512 KiB
MAX_PACKS = 1000
CHUNK = 1 << 20
CATEGORY_IDS = ['lb', 'beast-cg', 'story', 'od']
LITE_REV_MIN = 5000
LITE_REV_MAX = 49999
LITE_REV_STEP = 1000
SHA_RE = re.compile(r'^[a-f0-9]{64}$')
PACK_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,80}$')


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


def write_json_atomic(path: Path, obj):
    data = json.dumps(obj, ensure_ascii=False, indent=1).encode('utf-8')
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return data


def out_dir_of(args):
    return Path(args.out_dir or os.environ.get('LITE_OUT') or (Path.cwd() / 'lite-run'))


def report_dir_of(args):
    return Path(args.report_dir or os.environ.get('LITE_REPORT_DIR') or (Path.cwd() / 'lite-run-out'))


# ── GitHub API (읽기 GET 전용 · 업로드는 gh CLI) ───────────────────────────────────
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
        'User-Agent': 'lite-core-31-runner/1.0',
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
        raise RuntimeError(f'lite-v1 이 prerelease=true·draft=false 가 아님: prerelease={rel.get("prerelease")} draft={rel.get("draft")}')
    return rel


def assets_map(rel):
    return {a['name']: a for a in rel.get('assets', [])}


def gh_upload(path: Path):
    cmd = ['gh', 'release', 'upload', TAG, str(path), '--repo', REPO, '--clobber']
    r = subprocess.run(cmd, env=os.environ.copy(), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'gh release upload 실패 rc={r.returncode} file={path.name}\nSTDOUT:{r.stdout[-1500:]}\nSTDERR:{r.stderr[-1500:]}')


# ── 원본 다운로드 (run_on_runner.py 와 같은 curl · 이어받기 · 재시도) ───────────────
def download_source(url: str, dest: Path, want_size: int, want_sha: str, label: str):
    if dest.exists():
        if dest.stat().st_size == want_size and sha256_file(dest) == want_sha:
            log(f'[src] {label} 이미 있음·검증 일치 ({want_size:,} B)')
            return {'label': label, 'size': want_size, 'seconds': 0.0, 'skipped': True, 'attempts': 0}
        dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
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
        cmd.append(url)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and part.exists() and part.stat().st_size == want_size:
            sha = sha256_file(part)
            if sha == want_sha:
                part.replace(dest)
                secs = round(time.time() - t0, 1)
                log(f'[src] {label} 다운로드 완료 {want_size:,} B in {secs}s (attempts={attempts})')
                return {'label': label, 'size': want_size, 'seconds': secs, 'skipped': False,
                        'attempts': attempts, 'mbps': round(want_size / 1e6 / max(secs, 0.1), 1)}
            last_err = f'sha256 mismatch got={sha[:16]} want={want_sha[:16]}'
            part.unlink(missing_ok=True)
        else:
            last_err = f'curl rc={r.returncode} stderr={r.stderr.strip()[:200]}'
            if r.returncode not in (18, 28, 33, 56):
                part.unlink(missing_ok=True)
        log(f'[src-retry] {label} attempt {attempts}: {last_err}')
        time.sleep(min(3 * attempts, 15))
    raise RuntimeError(f'원본 다운로드 실패 {label}: {last_err}')


# ── 검증 헬퍼 (LiteManifestClient.java 규칙 그대로) ────────────────────────────────
def is_sha256_hex(s):
    return isinstance(s, str) and bool(SHA_RE.match(s))


def is_valid_pack_id(s):
    return isinstance(s, str) and bool(PACK_ID_RE.match(s))


def validate_packs(packs):
    if not isinstance(packs, list):
        return 'packs'
    if not (1 <= len(packs) <= MAX_PACKS):
        return f'packs.count={len(packs)}'
    ids = set()
    for i, p in enumerate(packs):
        if not isinstance(p, dict):
            return f'packs[{i}]'
        pid = p.get('id', '')
        if not is_valid_pack_id(pid):
            return f'packs[{i}].id'
        if pid in ids:
            return f'packs[{i}].dup={pid}'
        ids.add(pid)
        url = p.get('url', '')
        if not (isinstance(url, str) and url.startswith(LITE_ASSET_PREFIX)):
            return f'packs[{i}].url'
        if url != LITE_ASSET_PREFIX + pid + '.zip':
            return f'packs[{i}].url.file'
        if p.get('file') != pid + '.zip':
            return f'packs[{i}].file'
        if not is_sha256_hex(p.get('sha256', '')):
            return f'packs[{i}].sha256'
        size = p.get('size', -1)
        if not isinstance(size, int) or isinstance(size, bool) or size < 1 or size >= APP_LIMIT:
            return f'packs[{i}].size={size}'
        unpacked = p.get('unpackedSize', -1)
        if not isinstance(unpacked, int) or isinstance(unpacked, bool) or unpacked < 1:
            return f'packs[{i}].unpackedSize={unpacked}'
    return None


def validate_app(app):
    if app is None:
        return None
    url = app.get('url', '')
    if not any(isinstance(url, str) and url.startswith(p) for p in GENERAL_ASSET_PREFIXES):
        return 'url'
    if not is_sha256_hex(app.get('sha256', '')):
        return 'sha256'
    if not isinstance(app.get('versionCode', 0), int) or app.get('versionCode', 0) < 1:
        return 'versionCode'
    if not isinstance(app.get('size', 0), int) or app.get('size', 0) < 1:
        return 'size'
    return None


def validate_lite(obj) -> str:
    """LiteManifestClient.validateLite 를 그대로 옮긴 검사(파이썬). 문제없으면 None."""
    if not isinstance(obj, dict):
        return 'parse'
    if obj.get('schema') != 1:
        return f'schema={obj.get("schema")}'
    rev = obj.get('revision', -1)
    if not isinstance(rev, int) or isinstance(rev, bool) or not (LITE_REV_MIN <= rev < LITE_REV_MAX):
        return f'revision={rev}'
    if rev % LITE_REV_STEP != 0:
        return f'revision.step={rev}'
    if obj.get('channel') != 'lite':
        return f'channel={obj.get("channel")}'
    if not isinstance(obj.get('minAppVersionCode', 0), int) or obj.get('minAppVersionCode', 0) < 1:
        return 'minAppVersionCode'
    app_err = validate_app(obj.get('app'))
    if app_err is not None:
        return 'app.' + app_err
    packs = obj.get('packs')
    perr = validate_packs(packs)
    if perr is not None:
        return perr
    if obj.get('downloadBytes', -1) != sum(p['size'] for p in packs):
        return 'downloadBytes'
    if obj.get('installedBytes', -1) != sum(p['unpackedSize'] for p in packs):
        return 'installedBytes'
    if obj.get('files', -1) < len(packs):
        return f'files={obj.get("files")}'
    lc = obj.get('liteChannel')
    if isinstance(lc, dict):
        om = lc.get('optionalManifest')
        if isinstance(om, dict):
            if om.get('url') != OPTIONAL_URL:
                return 'liteChannel.optionalManifest.url'
            if om.get('revision', -1) != rev + 1:
                return 'liteChannel.optionalManifest.revision'
            cats = om.get('categories')
            if cats is not None and cats != CATEGORY_IDS:
                return 'liteChannel.optionalManifest.categories'
    return None


def validate_optional(obj) -> str:
    """LiteManifestClient.validateOptional 를 그대로 옮긴 검사(파이썬). 문제없으면 None."""
    if not isinstance(obj, dict):
        return 'parse'
    if obj.get('schema') != 1:
        return f'schema={obj.get("schema")}'
    rev = obj.get('revision', -1)
    if not isinstance(rev, int) or isinstance(rev, bool) or not (LITE_REV_MIN <= rev < LITE_REV_MAX):
        return f'revision={rev}'
    if rev % LITE_REV_STEP != 1:
        return f'revision.step={rev}'
    if obj.get('channel') != 'lite-optional-movies':
        return f'channel={obj.get("channel")}'
    if not isinstance(obj.get('minAppVersionCode', 0), int) or obj.get('minAppVersionCode', 0) < 1:
        return 'minAppVersionCode'
    packs = obj.get('packs')
    perr = validate_packs(packs)
    if perr is not None:
        return perr
    if obj.get('downloadBytes', -1) != sum(p['size'] for p in packs):
        return 'downloadBytes'
    if obj.get('installedBytes', -1) != sum(p['unpackedSize'] for p in packs):
        return 'installedBytes'
    by_id = {p['id']: p for p in packs}
    cats = obj.get('categories')
    if not isinstance(cats, list) or not (1 <= len(cats) <= len(CATEGORY_IDS)):
        return 'categories'
    seen, used, entries_sum = set(), set(), 0
    for i, c in enumerate(cats):
        if not isinstance(c, dict):
            return f'categories[{i}]'
        cid = c.get('id', '')
        if cid not in CATEGORY_IDS:
            return f'categories[{i}].id={cid}'
        if cid in seen:
            return f'categories[{i}].dup={cid}'
        seen.add(cid)
        cp = c.get('packs')
        if not isinstance(cp, list) or len(cp) < 1:
            return f'categories[{i}].packs'
        dl = ins = 0
        for k, pid in enumerate(cp):
            p = by_id.get(pid)
            if p is None:
                return f'categories[{i}].packs.missing={pid}'
            if pid in used:
                return f'categories[{i}].packs.dup={pid}'
            used.add(pid)
            dl += p['size']
            ins += p['unpackedSize']
        if c.get('downloadBytes', -1) != dl:
            return f'categories[{i}].downloadBytes'
        if c.get('installedBytes', -1) != ins:
            return f'categories[{i}].installedBytes'
        e = c.get('entries', -1)
        if e < len(cp):
            return f'categories[{i}].entries={e}'
        entries_sum += e
    if obj.get('files', -1) != entries_sum:
        return f'files={obj.get("files")} entries={entries_sum}'
    oo = obj.get('optionalOf')
    if isinstance(oo, dict):
        if oo.get('liteManifestUrl') != LITE_URL:
            return 'optionalOf.liteManifestUrl'
        lr = oo.get('liteRevision', -1)
        if lr < LITE_REV_MIN:
            return 'optionalOf.liteRevision'
        if lr >= rev:
            return 'optionalOf.liteRevision>=revision'
    return None


def cross_check(lite: dict, opt: dict) -> str:
    if opt['revision'] != lite['revision'] + 1:
        return f'revision.pair={lite["revision"]}/{opt["revision"]}'
    if opt['revision'] - lite['revision'] >= LITE_REV_STEP:
        return 'revision.gap'
    oo = opt.get('optionalOf')
    if isinstance(oo, dict) and oo.get('liteRevision', -1) != lite['revision']:
        return 'optionalOf.liteRevision'
    lc = lite.get('liteChannel')
    if isinstance(lc, dict):
        om = lc.get('optionalManifest')
        if isinstance(om, dict) and om.get('revision', -1) != opt['revision']:
            return 'liteChannel.optionalManifest.revision'
    lite_ids = {p['id'] for p in lite['packs']}
    for p in opt['packs']:
        if p['id'] in lite_ids:
            return 'pack.id.overlap=' + p['id']
    return None


# ── zip 만들기 (build_pack.py 와 같은 스트리밍 방식) ──────────────────────────────
class HashingWriter:
    """write 를 받아 해시·바이트 수를 누적하고 상한을 강제하는 파일 래퍼 (비-seekable → data descriptor)."""

    def __init__(self, f, limit):
        self.f = f
        self.limit = limit
        self.count = 0
        self.h = hashlib.sha256()

    def write(self, data):
        if self.count + len(data) > self.limit:
            raise RuntimeError(f'zip 이 상한 {self.limit:,} B 를 넘음 ({self.count + len(data):,})')
        n = self.f.write(data)
        self.h.update(data)
        self.count += len(data)
        return n

    def flush(self):
        self.f.flush()

    def close(self):
        self.f.close()

    def seekable(self):
        return False

    def readable(self):
        return False

    def writable(self):
        return True


def zip_destination_ok(path: str) -> bool:
    """DataPack.destination 허용 규칙: 상대경로 · '..' 없음 · 백슬래시 없음 · 절대경로 아님."""
    if not path or path.startswith('/') or '\\' in path or '\x00' in path:
        return False
    parts = path.split('/')
    if any(p in ('', '.', '..') for p in parts):
        return False
    return True


def build_pack_zip(recipe: dict, source_paths: dict, out_zip: Path):
    """레시피 항목 순서대로 STORE 스트리밍 zip 을 만든다. 반환: build report dict."""
    pack_id = recipe['packId']
    entries = recipe['entries']
    dt = tuple(recipe['zip']['dateTime'])
    part = out_zip.with_name(out_zip.name + '.part')
    if part.exists():
        part.unlink()
    t0 = time.time()
    written = []
    entry_reports = []
    unpacked_sum = 0
    cur_pack = None
    zf = None
    fh = None
    try:
        with open(part, 'wb') as raw:
            hw = HashingWriter(raw, HARD_ZIP_BYTES)
            with zipfile.ZipFile(hw, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as tw:
                for e in entries:
                    path = e['path']
                    if not zip_destination_ok(path):
                        raise RuntimeError(f'허용되지 않는 경로: {path}')
                    if e['sourcePack'] != cur_pack:
                        if zf is not None:
                            zf.close()
                            fh.close()
                        fh = open(source_paths[e['sourcePack']], 'rb')
                        zf = zipfile.ZipFile(fh)
                        cur_pack = e['sourcePack']
                    try:
                        info = zf.getinfo(path)
                    except KeyError:
                        raise RuntimeError(f'원본 팩 {cur_pack} 에 항목 없음: {path}')
                    if info.is_dir():
                        raise RuntimeError(f'디렉터리 항목: {path}')
                    if info.compress_type != zipfile.ZIP_STORED:
                        raise RuntimeError(f'원본이 STORE 가 아님: {path} type={info.compress_type}')
                    if info.file_size != e['unpackedSize']:
                        raise RuntimeError(f'항목 크기 불일치: {path} 원본 {info.file_size} != 레시피 {e["unpackedSize"]}')
                    want_crc = int(e['crc32'], 16)
                    if (info.CRC & 0xffffffff) != want_crc:
                        raise RuntimeError(f'원본 CRC 불일치: {path} {info.CRC & 0xffffffff:08x} != {want_crc:08x}')
                    zi = zipfile.ZipInfo(path, date_time=dt)
                    zi.compress_type = zipfile.ZIP_STORED
                    crc = 0
                    n = 0
                    fh256 = hashlib.sha256()
                    with zf.open(info) as fi, tw.open(zi, 'w', force_zip64=False) as fo:
                        while True:
                            chunk = fi.read(CHUNK)
                            if not chunk:
                                break
                            fo.write(chunk)
                            crc = zlib.crc32(chunk, crc)
                            fh256.update(chunk)
                            n += len(chunk)
                    crc &= 0xffffffff
                    if n != e['unpackedSize']:
                        raise RuntimeError(f'읽은 크기 불일치: {path} {n} != {e["unpackedSize"]}')
                    if crc != want_crc:
                        raise RuntimeError(f'CRC 불일치: {path} {crc:08x} != {want_crc:08x}')
                    if fh256.hexdigest() != e['sha256']:
                        raise RuntimeError(f'SHA-256 불일치: {path} {fh256.hexdigest()[:16]} != {e["sha256"][:16]}')
                    written.append(path)
                    unpacked_sum += n
                    entry_reports.append(collections.OrderedDict([
                        ('path', path), ('sourcePack', e['sourcePack']), ('size', n),
                        ('crc32', f'{crc:08x}'), ('sha256', fh256.hexdigest()),
                    ]))
                if zf is not None:
                    zf.close()
                    fh.close()
            hw.flush()
            zip_bytes = hw.count
            zip_sha = hw.h.hexdigest()
        if len(written) != len(entries) or len(set(written)) != len(written):
            raise RuntimeError('항목 목록 불일치/중복')
        if unpacked_sum != recipe['unpackedSize']:
            raise RuntimeError(f'unpackedSize 불일치 {unpacked_sum} != {recipe["unpackedSize"]}')
        if zip_bytes >= APP_LIMIT:
            raise RuntimeError('앱 2GiB 상한 위반')
        exp = recipe.get('expectedZip') or {}
        if exp.get('size') is not None and zip_bytes != exp['size']:
            raise RuntimeError(f'expectedZip.size 불일치: 만든 zip {zip_bytes} != 핀 {exp["size"]}')
        if exp.get('sha256') is not None and zip_sha != exp['sha256']:
            raise RuntimeError(f'expectedZip.sha256 불일치: 만든 zip {zip_sha} != 핀 {exp["sha256"]}')
        os.replace(part, out_zip)
    except Exception:
        if part.exists():
            part.unlink()
        if zf is not None:
            try:
                zf.close()
            except Exception:
                pass
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
        raise
    rep = collections.OrderedDict([
        ('id', pack_id), ('n_entries', len(written)), ('unpackedSize', unpacked_sum),
        ('zip_bytes', zip_bytes), ('sha256', zip_sha), ('entries', entry_reports),
        ('pinned_expected', dict(recipe.get('expectedZip') or {})),
        ('under_450mib', zip_bytes <= HARD_ZIP_BYTES),
        ('dateTime', list(dt)), ('compress', 'store'),
        ('seconds', round(time.time() - t0, 2)), ('ok', True),
    ])
    return rep


def verify_pack_zip(zip_path: Path, recipe: dict, rep: dict):
    """완성된 zip 을 다시 열어 항목 이름/순서 · 압축 방식 · CRC · 크기 · testzip · sha256 을 검증."""
    errs = []
    if not zip_path.is_file():
        return ['zip 파일 없음']
    size = zip_path.stat().st_size
    if size != rep['zip_bytes']:
        errs.append(f'크기 불일치 file={size} rep={rep["zip_bytes"]}')
    if size > HARD_ZIP_BYTES:
        errs.append(f'450 MiB 초과 {size}')
    if size >= APP_LIMIT:
        errs.append('2 GiB 상한 위반')
    if not zipfile.is_zipfile(zip_path):
        return errs + ['is_zipfile False']
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        exp_names = [e['path'] for e in recipe['entries']]
        if names != exp_names:
            errs.append(f'항목 이름/순서 불일치 {names} vs {exp_names}')
        if len(names) != len(set(names)):
            errs.append('중복 항목 이름')
        if any(i.is_dir() for i in infos):
            errs.append('디렉터리 항목 존재')
        if len(infos) != len(recipe['entries']):
            errs.append(f'항목 수 불일치 {len(infos)} != {len(recipe["entries"])}')
        for i, e in zip(infos, recipe['entries']):
            if i.compress_type != zipfile.ZIP_STORED:
                errs.append(f'압축 방식 불일치 {i.filename}')
            if i.file_size != e['unpackedSize']:
                errs.append(f'항목 크기 불일치 {i.filename} {i.file_size} != {e["unpackedSize"]}')
            if (i.CRC & 0xffffffff) != int(e['crc32'], 16):
                errs.append(f'CRC 불일치 {i.filename}')
            if tuple(i.date_time) != tuple(recipe['zip']['dateTime']):
                errs.append(f'날짜 불일치 {i.filename} {i.date_time}')
            if not zip_destination_ok(i.filename):
                errs.append(f'경로 규칙 위반 {i.filename}')
        usum = sum(i.file_size for i in infos)
        if usum != recipe['unpackedSize'] or usum != rep['unpackedSize']:
            errs.append(f'unpackedSize 불일치 {usum} / recipe {recipe["unpackedSize"]} / rep {rep["unpackedSize"]}')
        bad = z.testzip()
        if bad is not None:
            errs.append(f'testzip 실패 {bad}')
    if sha256_file(zip_path) != rep['sha256']:
        errs.append('zip sha256 불일치')
    return errs


# 스트리밍 data descriptor 크기 기대값(참고): 각 항목 local(30+len) + descriptor(16: 시그니처 포함) + central(46+len)
def expected_stream_zip_size(recipe: dict) -> int:
    total = 22  # EOCD
    for e in recipe['entries']:
        n = len(e['path'].encode('utf-8'))
        total += (30 + n) + 16 + (46 + n)
    return recipe['unpackedSize'] + total


# ── 매니페스트 만들기 ────────────────────────────────────────────────────────────
def build_manifests(recipe: dict, base_lite: dict, base_opt: dict, zip_bytes: int, zip_sha: str):
    tgt = recipe['target']
    pack_id = recipe['packId']
    url_base = tgt['urlBase']
    lite = json.loads(json.dumps(base_lite))          # 순서 유지 복사
    opt = json.loads(json.dumps(base_opt))

    new_pack = collections.OrderedDict([
        ('id', pack_id), ('size', zip_bytes), ('unpackedSize', recipe['unpackedSize']),
        ('sha256', zip_sha), ('url', url_base + pack_id + '.zip'), ('file', pack_id + '.zip'),
    ])
    packs = list(lite['packs']) + [new_pack]
    lite['revision'] = tgt['liteRevision']
    lite['version'] = tgt['version']
    lite['downloadBytes'] = sum(p['size'] for p in packs)
    lite['installedBytes'] = sum(p['unpackedSize'] for p in packs)
    lite['files'] = base_lite['files'] + len(recipe['entries'])
    lite['packs'] = packs
    lc = lite['liteChannel']
    lc['baseRevision'] = tgt['liteRevision']
    lc['corePackCount'] = len(packs)
    lc['optionalManifest']['revision'] = tgt['optionalRevision']
    # 기존 notes 안내 문구를 새 대역에 맞게 다듬고, 이번 덧붙임 메모를 추가한다.
    notes = list(lc.get('notes', []))
    for i, n in enumerate(notes):
        if '5000번대' in n:
            notes[i] = n.replace('5000번대', '1000 단위 · 5000 → 6000 → 7000 …')
    notes.append(
        f'rev {tgt["liteRevision"]}(영상 {tgt["optionalRevision"]}): 부팅 필수 tuto/PRE_TUTO 영화 3개'
        f'(movie1_common_pretutorial · movie3_common · movie_sg_common, {recipe["unpackedSize"]:,} B)를 '
        f'본편 덧붙임 팩 {pack_id}.zip 으로 맨 뒤에 붙였다. 기존 lite-core-01..30 과 영상 13팩은 id·sha256 이 '
        f'그대로라 이미 받은 사용자는 {pack_id}.zip 1개만 새로 받는다.'
    )
    lc['notes'] = notes
    lc['excluded']['movies']['note'] = (
        '선택 영상 217개(13팩) 통계는 그대로다. 이 중 부팅 필수 3개(tuto/PRE_TUTO: Ver5_movie1_common_pretutorial.cpk, '
        'Ver5_movie3_common.cpk, Ver5_movie_sg_common.cpk · 합 200,937,192 B)는 lite-core-31 로 본편에도 함께 '
        '들어간다(영상 팩 lite-movie-story-01/02 는 재압축하지 않아 같은 바이트가 두 곳에 있을 뿐이며, 설치 시 같은 '
        '경로에 같은 바이트로 덮어쓰기된다).'
    )
    lc['delta'] = collections.OrderedDict([
        ('appendedPack', pack_id),
        ('fromRevision', base_lite['revision']),
        ('entries', [e['path'] for e in recipe['entries']]),
        ('unpackedBytes', recipe['unpackedSize']),
        ('reason', '부팅 필수 tuto/PRE_TUTO 영화 3개가 lite-core-01..30 에서 빠져 선택 영상으로 갔던 것을 본편으로 복귀(F_RESOURCE_MST ids 121001 PRE_TUTO · 121004 tuto · 9000530 tuto)'),
    ])

    opt['revision'] = tgt['optionalRevision']
    opt['version'] = tgt['optionalVersion']
    oo = opt['optionalOf']
    oo['liteRevision'] = tgt['liteRevision']
    oo['note'] = (
        '부팅 필수 3개(Ver5_movie1_common_pretutorial.cpk · Ver5_movie3_common.cpk · Ver5_movie_sg_common.cpk, '
        '200,937,192 B)는 lite-core-31 로 본편에도 들어간다. 영상 팩 13개는 한 글자도 바꾸지 않았다'
        '(id·sha256·크기 그대로 → 이미 받은 사용자 재다운로드 없음).'
    )
    return lite, opt


def validate_outputs(lite, opt, base_lite, base_opt, recipe, zip_bytes, zip_sha, errs):
    """LiteManifestClient 검증 + 이번 갱신의 불변식(기존 30팩/13팩 0 diff · 합계 · 중복 0)을 확인."""
    def check(cond, msg):
        if not cond:
            errs.append(msg)

    e = validate_lite(lite)
    check(e is None, f'validateLite: {e}')
    e = validate_optional(opt)
    check(e is None, f'validateOptional: {e}')
    if e is None and validate_lite(lite) is None:
        e = cross_check(lite, opt)
        check(e is None, f'crossCheck: {e}')

    check(len(lite['packs']) == 31, f'lite packs {len(lite["packs"])} != 31')
    check(len(opt['packs']) == 13, f'optional packs {len(opt["packs"])} != 13')
    check(len({p['id'] for p in lite['packs'] + opt['packs']}) == 44, 'pack id 중복(44개 고유 아님)')
    if len(lite['packs']) == 31:
        check(lite['packs'][:30] == base_lite['packs'], '기존 lite-core-01..30 팩 객체가 바뀜')
        check(lite['packs'][30]['id'] == recipe['packId'], 'append 팩 id 불일치')
        check(lite['packs'][30]['size'] == zip_bytes, 'append 팩 size 불일치')
        check(lite['packs'][30]['sha256'] == zip_sha, 'append 팩 sha256 불일치')
        check(lite['packs'][30]['unpackedSize'] == recipe['unpackedSize'], 'append 팩 unpackedSize 불일치')
    check(opt['packs'] == base_opt['packs'], 'optional 13팩 객체가 바뀜')
    check(opt['categories'] == base_opt['categories'], 'optional categories 가 바뀜')
    check(opt['downloadBytes'] == base_opt['downloadBytes'], 'optional downloadBytes 변경됨')
    check(opt['installedBytes'] == base_opt['installedBytes'], 'optional installedBytes 변경됨')
    check(opt['files'] == base_opt['files'], 'optional files 변경됨')
    check(lite['revision'] == 6000 and opt['revision'] == 6001, 'revision 6000/6001 아님')
    check(lite['downloadBytes'] == base_lite['downloadBytes'] + zip_bytes, 'lite downloadBytes 증분 불일치')
    check(lite['installedBytes'] == base_lite['installedBytes'] + recipe['unpackedSize'], 'lite installedBytes 증분 불일치')
    check(lite['files'] == base_lite['files'] + len(recipe['entries']), 'lite files 증분 불일치')
    check(lite['liteChannel']['corePackCount'] == 31, 'corePackCount != 31')
    check(lite['liteChannel']['baseRevision'] == 6000, 'baseRevision != 6000')
    check(lite['liteChannel']['optionalManifest']['revision'] == 6001, 'optionalManifest.revision != 6001')
    check(opt['optionalOf']['liteRevision'] == 6000, 'optionalOf.liteRevision != 6000')
    check(lite['liteChannel']['excluded']['movies'].get('note') is not None, 'excluded.movies.note 없음')
    check('3' in str(opt['optionalOf'].get('note', '')) and 'lite-core-31' in str(opt['optionalOf'].get('note', '')),
          'optionalOf.note 없음')
    # 직렬화 크기 상한
    lb = len(json.dumps(lite, ensure_ascii=False, indent=1).encode('utf-8'))
    ob = len(json.dumps(opt, ensure_ascii=False, indent=1).encode('utf-8'))
    check(lb <= MAX_MANIFEST_BYTES, f'latest-lite.json 크기 {lb} > {MAX_MANIFEST_BYTES}')
    check(ob <= MAX_MANIFEST_BYTES, f'optional-movies.json 크기 {ob} > {MAX_MANIFEST_BYTES}')
    return errs


# ── 메인 흐름 ───────────────────────────────────────────────────────────────────
def load_inputs(args):
    recipe_path = Path(args.recipe) if args.recipe else (HERE / 'lite-core-31-recipe.json')
    recipe = json.loads(recipe_path.read_text(encoding='utf-8'))
    base_dir = recipe_path.parent
    bl = recipe['base']['latestLite']
    bo = recipe['base']['optionalMovies']
    lite_path = Path(args.base_lite) if args.base_lite else (base_dir / bl['file'])
    opt_path = Path(args.base_optional) if args.base_optional else (base_dir / bo['file'])
    lite_bytes = lite_path.read_bytes()
    opt_bytes = opt_path.read_bytes()
    if len(lite_bytes) != bl['size'] or hashlib.sha256(lite_bytes).hexdigest() != bl['sha256']:
        raise RuntimeError(f'base latest-lite.json 핀 불일치: {lite_path}')
    if len(opt_bytes) != bo['size'] or hashlib.sha256(opt_bytes).hexdigest() != bo['sha256']:
        raise RuntimeError(f'base optional-movies.json 핀 불일치: {opt_path}')
    base_lite = json.loads(lite_bytes.decode('utf-8'))
    base_opt = json.loads(opt_bytes.decode('utf-8'))
    if base_lite['revision'] != 5000 or base_opt['revision'] != 5001:
        raise RuntimeError('base revision 이 5000/5001 이 아님')
    return recipe, base_lite, base_opt, base_opt


def ensure_sources(recipe, base_opt, out_dir: Path, story_dir):
    """원본 2팩 확보: --story-dir 가 있으면 그 로컬 파일을 검증해 읽기 전용으로 쓰고, 없으면 다운로드."""
    opt_packs = {p['id']: p for p in base_opt['packs']}
    src_dir = out_dir / 'sources'
    source_paths = {}
    reports = []
    for sp in recipe['sourcePacks']:
        pid = sp['id']
        op = opt_packs.get(pid)
        if op is None:
            raise RuntimeError(f'optional-movies.json 에 {pid} 없음')
        if op['size'] != sp['size'] or op['sha256'] != sp['sha256'] or op['unpackedSize'] != sp['unpackedSize']:
            raise RuntimeError(f'{pid} 핀이 optional-movies.json 현재값과 다름')
        if story_dir:
            local = Path(story_dir) / (pid + '.zip')
            if not local.is_file():
                raise RuntimeError(f'--story-dir 에 {pid}.zip 없음: {local}')
            size = local.stat().st_size
            if size != sp['size']:
                raise RuntimeError(f'{pid} 크기 불일치 {size} != {sp["size"]}')
            sha = sha256_file(local)
            if sha != sp['sha256']:
                raise RuntimeError(f'{pid} sha256 불일치 {sha} != {sp["sha256"]}')
            source_paths[pid] = local
            reports.append({'label': pid, 'path': str(local), 'size': size, 'sha256': sha, 'skipped': True, 'local': True})
            log(f'[src] {pid} 로컬 파일 검증 일치 ({size:,} B) → {local}')
        else:
            dest = src_dir / (pid + '.zip')
            r = download_source(op['url'], dest, sp['size'], sp['sha256'], pid)
            r['path'] = str(dest)
            r['sha256'] = sp['sha256']
            reports.append(r)
            source_paths[pid] = dest
    return source_paths, reports


def run_all(args):
    started = time.time()
    out_dir = out_dir_of(args)
    rdir = report_dir_of(args)
    out_dir.mkdir(parents=True, exist_ok=True)
    rdir.mkdir(parents=True, exist_ok=True)
    recipe, base_lite, base_opt, _ = load_inputs(args)
    log(f'recipe={recipe["packId"]} target rev {recipe["target"]["liteRevision"]}/{recipe["target"]["optionalRevision"]} '
        f'skip_upload={args.skip_upload} out={out_dir} reports={rdir}')

    # 0) 릴리스 현재 상태 스냅샷(업로드 없을 때는 생략)
    rel_before = None
    assets_before = {}
    latest_before = None
    if not args.skip_upload:
        rel_before = get_release()
        assets_before = assets_map(rel_before)
        latest_before = api_get(f'/repos/{REPO}/releases/latest')
        write_json_atomic(rdir / 'latest_before.json', {'id': latest_before.get('id'), 'tag_name': latest_before.get('tag_name'),
                                                         'published_at': latest_before.get('published_at')})
        write_json_atomic(rdir / 'release_before.json', rel_before)
        log(f'release {TAG} id={rel_before["id"]} prerelease={rel_before["prerelease"]} draft={rel_before["draft"]} '
            f'assets={len(assets_before)} · releases/latest={latest_before.get("tag_name")} (id {latest_before.get("id")})')
        if latest_before.get('tag_name') == TAG or latest_before.get('prerelease'):
            raise RuntimeError(f'releases/latest 가 prerelease 를 가리킴: {latest_before.get("tag_name")} → 중단')
        # 기존 자산 무결성: base 매니페스트가 가리키는 30+13 zip 들이 그대로인지
        for p in base_lite['packs'] + base_opt['packs']:
            a = assets_before.get(p['id'] + '.zip')
            if not a or a.get('size') != p['size'] or (a.get('digest') and a.get('digest') != 'sha256:' + p['sha256']):
                raise RuntimeError(f'기존 자산 {p["id"]}.zip 이 base 매니페스트와 다름 → 중단: {a}')
        # 매니페스트 자산이 base 와 같은지(=이미 갱신 안 됨) 확인. 이미 이번 산출물과 같으면 재실행(idempotent) 허용.
        for name, pin in (('latest-lite.json', recipe['base']['latestLite']), ('optional-movies.json', recipe['base']['optionalMovies'])):
            a = assets_before.get(name)
            if not a:
                raise RuntimeError(f'릴리스에 {name} 자산 없음 → 중단')
            if not (a.get('size') == pin['size'] and a.get('digest') == 'sha256:' + pin['sha256']):
                log(f'[warn] 현재 {name} 자산이 base 와 다름 (size={a.get("size")} digest={a.get("digest")}) — 부분 실행 재개로 간주')
        if 'lite-core-31.zip' in assets_before:
            a = assets_before['lite-core-31.zip']
            log(f'[warn] lite-core-31.zip 자산이 이미 있음 size={a.get("size")} digest={a.get("digest")} — 같은 바이트인지 빌드 후 대조')

    # 1) 원본 확보·검증
    source_paths, src_reports = ensure_sources(recipe, base_opt, out_dir, args.story_dir)

    # 2) lite-core-31.zip 빌드
    pack_id = recipe['packId']
    out_zip = out_dir / (pack_id + '.zip')
    log(f'building {pack_id}.zip from {len(recipe["entries"])} entries ...')
    rep = build_pack_zip(recipe, source_paths, out_zip)
    log(f'[built] {pack_id}.zip {rep["zip_bytes"]:,} B ({rep["zip_bytes"]/MIB:.2f} MiB) sha256={rep["sha256"]} '
        f'unpacked={rep["unpackedSize"]:,} in {rep["seconds"]}s')
    log(f'[ref] 스트리밍 data descriptor 기대 크기 = {expected_stream_zip_size(recipe):,} B')
    zerrs = verify_pack_zip(out_zip, recipe, rep)
    if zerrs:
        raise RuntimeError('zip 검증 실패: ' + ' | '.join(zerrs))
    log('[zip-verify] OK — 이름/순서·STORE·CRC·크기·testzip·sha256 통과')
    write_json_atomic(out_dir / (pack_id + '.build.json'), rep)
    write_json_atomic(rdir / (pack_id + '.build.json'), rep)

    # 3) 매니페스트 2개 생성 + 검증
    lite, opt = build_manifests(recipe, base_lite, base_opt, rep['zip_bytes'], rep['sha256'])
    errs = validate_outputs(lite, opt, base_lite, base_opt, recipe, rep['zip_bytes'], rep['sha256'], [])
    if errs:
        raise RuntimeError('매니페스트 검증 실패: ' + ' | '.join(errs))
    lite_bytes = write_json_atomic(out_dir / 'latest-lite.json', lite)
    opt_bytes = write_json_atomic(out_dir / 'optional-movies.json', opt)
    write_json_atomic(rdir / 'latest-lite.json', lite)
    write_json_atomic(rdir / 'optional-movies.json', opt)
    log(f'[manifests] latest-lite.json {len(lite_bytes):,} B sha256={hashlib.sha256(lite_bytes).hexdigest()} '
        f'(rev {lite["revision"]}, {len(lite["packs"])} packs, dl {lite["downloadBytes"]:,}, inst {lite["installedBytes"]:,}, files {lite["files"]})')
    log(f'[manifests] optional-movies.json {len(opt_bytes):,} B sha256={hashlib.sha256(opt_bytes).hexdigest()} '
        f'(rev {opt["revision"]}, {len(opt["packs"])} packs, dl {opt["downloadBytes"]:,}, inst {opt["installedBytes"]:,}, files {opt["files"]})')
    log('[manifest-validate] OK — validateLite/validateOptional/crossCheck + 기존 30팩·13팩 0 diff + 중복 0')

    manifest_report = collections.OrderedDict([
        ('latest-lite.json', {'size': len(lite_bytes), 'sha256': hashlib.sha256(lite_bytes).hexdigest(),
                               'revision': lite['revision'], 'packs': len(lite['packs']),
                               'downloadBytes': lite['downloadBytes'], 'installedBytes': lite['installedBytes'],
                               'files': lite['files']}),
        ('optional-movies.json', {'size': len(opt_bytes), 'sha256': hashlib.sha256(opt_bytes).hexdigest(),
                                   'revision': opt['revision'], 'packs': len(opt['packs']),
                                   'downloadBytes': opt['downloadBytes'], 'installedBytes': opt['installedBytes'],
                                   'files': opt['files']}),
    ])

    upload_report = collections.OrderedDict()
    if args.skip_upload:
        upload_report['skipped'] = True
        log('SKIP_UPLOAD — GitHub 쓰기 0회 (로컬 테스트 모드)')
    else:
        # 4) zip 먼저 업로드 → API 로 자산 확인
        a31 = assets_before.get(pack_id + '.zip')
        if a31 and a31.get('size') == rep['zip_bytes'] and a31.get('digest') == 'sha256:' + rep['sha256']:
            upload_report['zip'] = 'skipped_existing(identical)'
            log('[upload] lite-core-31.zip 이미 동일 digest → 건너뜀')
        else:
            if a31 and a31.get('digest') and a31.get('digest') != 'sha256:' + rep['sha256']:
                raise RuntimeError(f'이미 있는 lite-core-31.zip 자산 digest 가 다름: {a31.get("digest")} != sha256:{rep["sha256"]}')
            tu = time.time()
            gh_upload(out_zip)
            upload_report['zip'] = 'uploaded'
            upload_report['zip_upload_seconds'] = round(time.time() - tu, 1)
            log(f'[upload] {pack_id}.zip uploaded in {upload_report["zip_upload_seconds"]}s')
        rel2 = api_get(f'/repos/{REPO}/releases/tags/{TAG}')
        a2 = assets_map(rel2)
        a31 = a2.get(pack_id + '.zip')
        if not a31 or a31.get('size') != rep['zip_bytes'] or (a31.get('digest') and a31.get('digest') != 'sha256:' + rep['sha256']) or a31.get('state', 'uploaded') != 'uploaded':
            raise RuntimeError(f'업로드 후 lite-core-31.zip 자산 확인 실패: {_a_summary(a31)}')
        log(f'[verify] asset {pack_id}.zip OK size={a31["size"]:,} digest={a31.get("digest")}')

        # 5) 매니페스트 2개를 맨 마지막에 교체
        for name in ('latest-lite.json', 'optional-movies.json'):
            m = manifest_report[name]
            a = a2.get(name)
            if a and a.get('size') == m['size'] and a.get('digest') == 'sha256:' + m['sha256']:
                upload_report[name] = 'skipped_existing(identical)'
                log(f'[upload] {name} 이미 동일 digest → 건너뜀')
                continue
            gh_upload(rdir / name)
            upload_report[name] = 'uploaded'
            log(f'[upload] {name} uploaded')
        rel3 = api_get(f'/repos/{REPO}/releases/tags/{TAG}')
        a3 = assets_map(rel3)
        for name in ('latest-lite.json', 'optional-movies.json'):
            m = manifest_report[name]
            a = a3.get(name)
            if not a or a.get('size') != m['size'] or (a.get('digest') and a.get('digest') != 'sha256:' + m['sha256']):
                raise RuntimeError(f'게시 후 {name} 자산 확인 실패: {_a_summary(a)}')
        log('PUBLISH OK — lite-core-31.zip + latest-lite.json + optional-movies.json (자산 size/digest 확인)')

        # 6) 사후 검증 (releases/latest 는 게시 전 스냅샷과 같아야 한다 — v143.16.0 이 먼저 나갔어도 그대로 통과)
        post_errs = post_verify_api(recipe, rep, manifest_report, latest_path=(rdir / 'latest_before.json'))
        upload_report['post_verify_errors'] = post_errs
        if post_errs:
            raise RuntimeError('POST_VERIFY FAIL: ' + ' | '.join(post_errs))
        log(f'POST_VERIFY OK — assets {EXPECTED_ASSET_COUNT_AFTER} · prerelease 유지 · releases/latest 불변')

    run_report = collections.OrderedDict([
        ('schema', 'ffbe-lite-core-31-run-report/1'),
        ('generatedAt', now_utc()),
        ('complete', True),
        ('repo', REPO), ('tag', TAG),
        ('skipUpload', bool(args.skip_upload)),
        ('runId', os.environ.get('GITHUB_RUN_ID')),
        ('python', sys.version),
        ('recipe', recipe),
        ('sources', src_reports),
        ('pack', {k: rep[k] for k in ('id', 'n_entries', 'unpackedSize', 'zip_bytes', 'sha256', 'seconds', 'ok')}),
        ('pack_entries', rep['entries']),
        ('manifests', manifest_report),
        ('upload', upload_report),
        ('elapsedSeconds', round(time.time() - started, 1)),
    ])
    write_json_atomic(rdir / 'run_report.json', run_report)
    log(f'RUN REPORT WRITTEN {rdir / "run_report.json"} (elapsed {run_report["elapsedSeconds"]}s)')
    return 0


def _a_summary(a):
    if not a:
        return None
    return {'name': a.get('name'), 'size': a.get('size'), 'digest': a.get('digest'), 'state': a.get('state')}


def post_verify_api(recipe, rep, manifest_report, latest_path=None):
    """업로드 후 릴리스 상태를 API 로 재확인. 문제 목록 반환(빈 목록 = PASS)."""
    errs = []
    rel = api_get(f'/repos/{REPO}/releases/tags/{TAG}')
    if rel.get('tag_name') != TAG:
        errs.append(f'tag_name={rel.get("tag_name")}')
    if rel.get('prerelease') is not True or rel.get('draft') is not False:
        errs.append(f'prerelease/draft={rel.get("prerelease")}/{rel.get("draft")}')
    if rel.get('id') != 500646977:
        errs.append(f'release id={rel.get("id")} != 500646977')
    assets = assets_map(rel)
    if len(assets) != EXPECTED_ASSET_COUNT_AFTER:
        errs.append(f'asset count {len(assets)} != {EXPECTED_ASSET_COUNT_AFTER}')
    base_lite = json.loads((HERE / recipe['base']['latestLite']['file']).read_text(encoding='utf-8'))
    base_opt = json.loads((HERE / recipe['base']['optionalMovies']['file']).read_text(encoding='utf-8'))
    expected_names = {p['id'] + '.zip' for p in base_lite['packs'] + base_opt['packs']} | {recipe['packId'] + '.zip', 'latest-lite.json', 'optional-movies.json'}
    if set(assets) != expected_names:
        errs.append(f'asset name set mismatch missing={sorted(expected_names - set(assets))[:5]} extra={sorted(set(assets) - expected_names)[:5]}')
    if any(n.lower().endswith('.apk') for n in assets):
        errs.append('APK asset present')
    # 기존 43 zip 불변
    for p in base_lite['packs'] + base_opt['packs']:
        a = assets.get(p['id'] + '.zip')
        if not a or a.get('size') != p['size'] or (a.get('digest') and a.get('digest') != 'sha256:' + p['sha256']) or a.get('state', 'uploaded') != 'uploaded':
            errs.append(f'기존 자산 변경됨 {p["id"]}.zip: {_a_summary(a)}')
    # 새 zip + 매니페스트
    a = assets.get(recipe['packId'] + '.zip')
    if not a or a.get('size') != rep['zip_bytes'] or (a.get('digest') and a.get('digest') != 'sha256:' + rep['sha256']) or a.get('state', 'uploaded') != 'uploaded':
        errs.append(f'{recipe["packId"]}.zip 자산 확인 실패: {_a_summary(a)}')
    for name in ('latest-lite.json', 'optional-movies.json'):
        m = manifest_report[name]
        a = assets.get(name)
        if not a or a.get('size') != m['size'] or (a.get('digest') and a.get('digest') != 'sha256:' + m['sha256']):
            errs.append(f'{name} 자산 확인 실패: {_a_summary(a)}')
    latest = api_get(f'/repos/{REPO}/releases/latest')
    lp = Path(latest_path) if latest_path else None
    if lp is not None and lp.is_file():
        before = json.loads(lp.read_text(encoding='utf-8'))
        if latest.get('tag_name') != before.get('tag_name') or latest.get('id') != before.get('id'):
            errs.append(f'releases/latest 변경됨: {latest.get("tag_name")} id={latest.get("id")} != 게시 전 {before.get("tag_name")} id={before.get("id")}')
    elif latest.get('tag_name') == TAG or latest.get('prerelease'):
        errs.append(f'releases/latest 가 prerelease: {latest.get("tag_name")}')
    return errs


def run_post_verify(args):
    rdir = report_dir_of(args)
    rep_doc = json.loads((rdir / 'run_report.json').read_text(encoding='utf-8'))
    recipe, _, _, _ = load_inputs(args)
    rep = {'zip_bytes': rep_doc['pack']['zip_bytes'], 'sha256': rep_doc['pack']['sha256']}
    errs = post_verify_api(recipe, rep, rep_doc['manifests'], latest_path=(rdir / 'latest_before.json'))
    for e in errs:
        log('POST_VERIFY FAIL ' + e)
    log(f'POST_VERIFY errors={len(errs)}')
    return 1 if errs else 0


def main():
    ap = argparse.ArgumentParser(description='lite-core-31 빌더·검증·게시 (lite-v1 도우미)')
    ap.add_argument('--mode', choices=['all', 'post-verify'], default='all')
    ap.add_argument('--skip-upload', action='store_true', help='GitHub 쓰기 없이 빌드·검증만 (로컬 테스트)')
    ap.add_argument('--story-dir', default=None, help='(로컬 테스트) lite-movie-story-01/02.zip 이 있는 폴더 — 읽기만 함')
    ap.add_argument('--recipe', default=None)
    ap.add_argument('--base-lite', default=None)
    ap.add_argument('--base-optional', default=None)
    ap.add_argument('--out-dir', default=None)
    ap.add_argument('--report-dir', default=None)
    args = ap.parse_args()
    try:
        if args.mode == 'post-verify':
            return run_post_verify(args)
        return run_all(args)
    except Exception:
        traceback.print_exc()
        log('MODE FAILED: ' + args.mode)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
