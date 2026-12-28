#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Plan B 라이트 팩 스트리밍 리패커 (HTTP/로컬) — 100% 결정적 재현.

무엇을 하나
  · out/build_plan_b_recipe.json 의 targetPacks 를 읽어, 여기에 적힌 '승자 항목'만 원본 팩에서 꺼내
    새 라이트 zip 들(< out_dir >/lite-core-01.zip …, lite-movie-*.zip)로 다시 포장한다.
  · 원본 팩은 한 번에 하나씩만 꺼내 쓴다:
      ① --source-dir 에서 찾기(같은 크기면 sha256 확인)  ② --cache-dir 에 이미 받아 둔 것  ③ URL 로 받기(크기·sha 확인)
    HTTP 로 받은 원본은 다 쓰면 삭제( --keep-sources 를 주면 보관) → 원본 36 GB 를 다 쌓아 둘 필요가 없다.
  · 항목은 원본 zip 에서 읽어 그대로 흘려 넣는다(메모리 상주 X, 1 MB 청크). 압축 방식은 원본이 압축돼 있었으면
    ZIP_DEFLATED(level 9), 원본이 무압축이었으면 ZIP_STORED — 그래서 다운로드 용량이 Plan B 목표(12.70 GB)와 같아진다.
  · 모든 zip 항목의 날짜·순서를 고정 → 같은 입력이면 바이트까지 같은 zip 이 나온다(sha256 재현 가능).
  · 끝나면 실제 size·sha256 으로 latest-lite.json · optional-movies.json 을 쓰고 repack_report.json 에 기록한다.

사용 예
  python3 streaming_repacker.py --recipe out/build_plan_b_recipe.json --out-dir /tmp/lite-build \
      --source-dir /workspace/downloads --build all
  python3 streaming_repacker.py --recipe ... --out-dir ... --build core          # 본편만
  python3 streaming_repacker.py --recipe ... --out-dir ... --build optional --categories lb,od
  python3 streaming_repacker.py --recipe ... --out-dir ... --source-dir <mock> --build all --url-base https://example/
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
import zipfile
import zlib
from pathlib import Path

FIXED_DT = (2026, 12, 28, 0, 0, 0)   # 고정 타임스탬프(결정적 zip 재현용)
DEFLATE_LEVEL = 9
CHUNK = 1 << 20
PACK_SIZE_LIMIT = 2147483648
MAX_PACKS = 1000
ID_RE_ALLOWED = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-')
REQUIRED_FILES = [
    'static/client/game-assets.apk',
    'static/mst_decoded/F_UNIT_MST.ndjson',
    'native/mst/Ver9001_YW9MUm2H.dat',
]
UA = 'ffbe-lite-plan-b-repacker/1.0'


class RepackError(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def is_valid_id(pid: str) -> bool:
    return 1 <= len(pid) <= 80 and all(c in ID_RE_ALLOWED for c in pid)


def human(n: float) -> str:
    return f'{n / 1e9:.3f} GB'


class Repacker:
    def __init__(self, args):
        self.args = args
        self.recipe_path = Path(args.recipe)
        self.out_dir = Path(args.out_dir)
        self.recipe = json.loads(self.recipe_path.read_text(encoding='utf-8'))
        self.out_cfg = self.recipe['output']
        self.url_base = args.url_base or self.out_cfg['urlBase']
        self.t0 = time.time()
        self.source_log: list[dict] = []
        self.report: dict = {}

    # ── 대상 팩 선택 ─────────────────────────────────────────────────────
    def select_targets(self):
        all_tps = self.recipe['targetPacks']
        core = [tp for tp in all_tps if tp['channel'] == 'core']
        optional = [tp for tp in all_tps if tp['channel'] == 'optional-movies']
        build = self.args.build
        cats = None
        if self.args.categories:
            cats = [c.strip() for c in self.args.categories.split(',') if c.strip()]
            known_cat = {tp['category'] for tp in optional}
            known_group = {tp.get('ui_group') for tp in optional}
            for c in cats:
                if c not in known_cat and c not in known_group:
                    raise RepackError(f'알 수 없는 카테고리: {c} (가능: {sorted(known_cat | known_group)})')

        def keep_opt(tp):
            if cats is None:
                return True
            return tp['category'] in cats or tp.get('ui_group') in cats

        if build == 'core':
            selected = list(core)
        elif build == 'optional':
            selected = [tp for tp in optional if keep_opt(tp)]
        else:
            selected = list(core) + [tp for tp in optional if keep_opt(tp)]
        if not selected:
            raise RepackError('선택된 대상 팩이 없습니다.')
        self.selected = selected
        self.core_tps = core
        self.optional_tps = optional
        self.build_core = any(tp['channel'] == 'core' for tp in selected)
        self.build_optional_ids = {tp['id'] for tp in selected if tp['channel'] == 'optional-movies'}
        self.all_optional_selected = self.build_optional_ids == {tp['id'] for tp in optional}
        self.categories_filter_active = cats is not None

    # ── 사전 점검 ────────────────────────────────────────────────────────
    def precheck(self):
        all_tps = self.recipe['targetPacks']
        seen = {}
        for tp in all_tps:
            if not is_valid_id(tp['id']):
                raise RepackError(f'잘못된 팩 id: {tp["id"]}')
            if tp['predicted_zip_size'] >= PACK_SIZE_LIMIT:
                raise RepackError(f'예측 zip 크기가 2 GiB 이상: {tp["id"]}')
            for e in tp['entries']:
                if e['path'] in seen:
                    raise RepackError(f'경로가 두 대상 팩에 겹침: {e["path"]} ({seen[e["path"]]}, {tp["id"]})')
                seen[e['path']] = tp['id']
                if e['unpackedSize'] < 0:
                    raise RepackError(f'음수 크기: {e["path"]}')
        if len(all_tps) > MAX_PACKS:
            raise RepackError('대상 팩이 1000개를 넘음')
        if self.build_core:
            core_paths = {e['path'] for tp in self.core_tps for e in tp['entries']}
            miss = [r for r in REQUIRED_FILES if r not in core_paths]
            if miss:
                raise RepackError(f'본편 대상에 필수 파일 누락: {miss}')
        # out_dir 준비
        self.out_dir.mkdir(parents=True, exist_ok=True)
        existing = [tp['id'] + '.zip' for tp in self.selected if (self.out_dir / (tp['id'] + '.zip')).exists()]
        if existing and not self.args.overwrite:
            raise RepackError(f'출력 폴더에 이미 대상 zip 이 있음: {existing} (--overwrite 로 덮어쓰기)')
        self.cache_dir = Path(self.args.cache_dir) if self.args.cache_dir else self.out_dir / '.sources_tmp'
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._cache_dir_new = not any(self.cache_dir.iterdir())

    # ── 로컬 원본 색인 ──────────────────────────────────────────────────
    def index_local_sources(self):
        self.local_index: dict[str, Path] = {}
        for sd in self.args.source_dir or []:
            p = Path(sd)
            if p.is_file():
                self.local_index.setdefault(p.name, p)
                continue
            if not p.is_dir():
                continue
            for root, dirs, files in os.walk(p):
                dirs.sort()
                for f in sorted(files):
                    if f.endswith('.zip'):
                        self.local_index.setdefault(f, Path(root) / f)

    def locate_local(self, pid: str, sp: dict):
        for nm in (f'{pid}.zip', f'data_{sp["sha256"]}.zip'):
            cand = self.local_index.get(nm)
            if cand is not None and cand.is_file():
                st = cand.stat()
                if st.st_size != sp['size']:
                    print(f'  [local] 크기 불일치 건너뜀: {cand} ({st.st_size} != {sp["size"]})')
                    continue
                if self.args.verify_local_sha:
                    got = sha256_file(cand)
                    if got != sp['sha256']:
                        raise RepackError(f'로컬 원본 sha256 불일치: {cand} ({got[:16]} != {sp["sha256"][:16]})')
                return cand
        return None

    # ── 원본 확보: 로컬 → 캐시 → HTTP ──────────────────────────────────
    def download(self, pid: str, sp: dict, dest: Path):
        part = dest.with_name(dest.name + '.part')
        if part.exists():
            part.unlink()
        n = 0
        last = 0
        req = urllib.request.Request(sp['url'], headers={'Accept-Encoding': 'identity', 'User-Agent': UA})
        print(f'  [http ] {pid}: {sp["url"]} ({human(sp["size"])})')
        with urllib.request.urlopen(req, timeout=60) as r, open(part, 'wb') as f:
            cl = r.headers.get('Content-Length')
            if cl is not None and int(cl) != sp['size']:
                raise RepackError(f'Content-Length 불일치 {pid}: {cl} != {sp["size"]}')
            while True:
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                n += len(chunk)
                if n - last >= (128 << 20):
                    last = n
                    print(f'         … {pid} {n / 1e9:.2f}/{sp["size"] / 1e9:.2f} GB')
        if n != sp['size']:
            part.unlink(missing_ok=True)
            raise RepackError(f'다운로드 크기 불일치 {pid}: {n} != {sp["size"]}')
        got = sha256_file(part)
        if got != sp['sha256']:
            part.unlink(missing_ok=True)
            raise RepackError(f'다운로드 sha256 불일치 {pid}: {got} != {sp["sha256"]}')
        os.replace(part, dest)

    def acquire(self, pid: str, sp: dict):
        """return (archive_path, origin, delete_after)"""
        local = self.locate_local(pid, sp)
        if local is not None:
            return local, 'local', False
        cache_file = self.cache_dir / f'data_{sp["sha256"]}.zip'
        if cache_file.is_file() and cache_file.stat().st_size == sp['size']:
            if not self.args.verify_local_sha or sha256_file(cache_file) == sp['sha256']:
                return cache_file, 'cache', not self.args.keep_sources
            cache_file.unlink()
        if not sp.get('url'):
            raise RepackError(f'원본 확보 실패(로컬 없음·URL 없음): {pid}')
        self.download(pid, sp, cache_file)
        return cache_file, 'http', not self.args.keep_sources

    # ── 메인 실행 ────────────────────────────────────────────────────────
    def run(self) -> int:
        a = self.args
        self.select_targets()
        self.precheck()
        self.index_local_sources()

        # 대상 zip 라이터(임시 .part 파일에 쓴 뒤 마지막에 정식 이름으로 교체)
        writers: dict[str, zipfile.ZipFile] = {}
        part_paths: dict[str, Path] = {}
        written_order: dict[str, list[str]] = {}
        for tp in self.selected:
            pp = self.out_dir / (tp['id'] + '.zip.part')
            part_paths[tp['id']] = pp
            writers[tp['id']] = zipfile.ZipFile(pp, 'w', compression=zipfile.ZIP_STORED, allowZip64=True)
            written_order[tp['id']] = []

        # 원본 팩 → (대상팩, 항목) 목록
        need: dict[str, list[tuple[dict, dict]]] = collections.defaultdict(list)
        for tp in self.selected:
            for e in tp['entries']:
                need[e['src_pack']].append((tp, e))
        src_packs = self.recipe['sourcePacks']
        plan_pids = [pid for pid in src_packs if pid in need]
        unknown = [pid for pid in need if pid not in src_packs]
        if unknown:
            raise RepackError(f'레시피 sourcePacks 에 없는 원본 팩: {unknown[:5]}')

        total_entries = sum(len(v) for v in need.values())
        done_entries = 0
        bytes_out = 0
        print(f'[repack] 대상 팩 {len(self.selected)}개 · 원본 팩 {len(plan_pids)}개 · 항목 {total_entries:,}개 '
              f'→ {self.out_dir}')
        ok = True
        try:
            for n_i, pid in enumerate(plan_pids, 1):
                sp = src_packs[pid]
                items = need[pid]
                t_src = time.time()
                archive, origin, delete_after = self.acquire(pid, sp)
                n_written = 0
                try:
                    with zipfile.ZipFile(archive) as zf:
                        infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}
                        for tp, e in items:
                            info = infos.get(e['path'])
                            if info is None:
                                raise RepackError(f'원본에 항목 없음: {e["path"]} (팩 {pid})')
                            if info.file_size != e['unpackedSize']:
                                raise RepackError(f'항목 크기 불일치: {e["path"]} 원본 {info.file_size} != 레시피 {e["unpackedSize"]}')
                            zi = zipfile.ZipInfo(e['path'], date_time=FIXED_DT)
                            if e['compress'] == 'deflate':
                                zi.compress_type = zipfile.ZIP_DEFLATED
                                zi._compresslevel = DEFLATE_LEVEL
                            else:
                                zi.compress_type = zipfile.ZIP_STORED
                            crc = 0
                            n = 0
                            tw = writers[tp['id']]
                            with zf.open(info) as fi, tw.open(zi, 'w', force_zip64=False) as fo:
                                while True:
                                    chunk = fi.read(CHUNK)
                                    if not chunk:
                                        break
                                    fo.write(chunk)
                                    crc = zlib.crc32(chunk, crc)
                                    n += len(chunk)
                            if n != info.file_size:
                                raise RepackError(f'읽은 크기 불일치: {e["path"]} {n} != {info.file_size}')
                            crc &= 0xffffffff
                            if crc != info.CRC:
                                raise RepackError(f'원본 CRC 불일치: {e["path"]} {crc:08x} != {info.CRC:08x}')
                            if e.get('crc32') is not None and crc != e['crc32']:
                                raise RepackError(f'레시피 CRC 불일치: {e["path"]} {crc:08x} != {e["crc32"]:08x}')
                            written_order[tp['id']].append(e['path'])
                            n_written += 1
                            done_entries += 1
                            bytes_out += n
                finally:
                    if delete_after and archive.exists():
                        try:
                            archive.unlink()
                        except OSError:
                            pass
                self.source_log.append({
                    'pack': pid, 'origin': origin, 'bytes': sp['size'], 'entries': n_written,
                    'seconds': round(time.time() - t_src, 2), 'deleted': bool(delete_after),
                })
                print(f'  [{n_i:3d}/{len(plan_pids)}] {pid:28s} {origin:5s} {sp["size"] / 1e6:8.1f} MB → '
                      f'{n_written:4d}항목  ({time.time() - t_src:5.1f}s)')
        except Exception:
            for w in writers.values():
                try:
                    w.close()
                except Exception:
                    pass
            for pp in part_paths.values():
                pp.unlink(missing_ok=True)
            for f in self.cache_dir.glob('*.part') if self.cache_dir.exists() else []:
                f.unlink(missing_ok=True)
            raise

        # 라이터 닫기 + 검증
        for tp in self.selected:
            writers[tp['id']].close()

        actuals: dict[str, dict] = {}
        problems: list[str] = []
        for tp in self.selected:
            pp = part_paths[tp['id']]
            zsize = pp.stat().st_size
            zsha = sha256_file(pp)
            with zipfile.ZipFile(pp) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                names = [i.filename for i in infos]
                usum = sum(i.file_size for i in infos)
                bad = z.testzip() if a.deep_verify else None
            exp = tp['entries']
            if len(names) != len(exp) or set(names) != {e['path'] for e in exp} or len(names) != len(set(names)):
                problems.append(f'{tp["id"]}: 항목 목록 불일치 {len(names)} vs {len(exp)}')
            if names != written_order[tp['id']]:
                problems.append(f'{tp["id"]}: 기록 순서 불일치')
            if usum != tp['unpackedSize'] or usum != sum(e['unpackedSize'] for e in exp):
                problems.append(f'{tp["id"]}: unpackedSize 불일치 {usum} vs {tp["unpackedSize"]}')
            if zsize >= PACK_SIZE_LIMIT:
                problems.append(f'{tp["id"]}: zip 크기 {zsize} ≥ 2 GiB')
            if bad is not None:
                problems.append(f'{tp["id"]}: testzip 불량 항목 {bad}')
            actuals[tp['id']] = {
                'id': tp['id'], 'channel': tp['channel'], 'category': tp['category'],
                'n_entries': len(names), 'unpackedSize': usum, 'zip_bytes': zsize, 'sha256': zsha,
                'predicted_zip_size': tp['predicted_zip_size'], 'delta_bytes': zsize - tp['predicted_zip_size'],
                'deflate_entries': sum(1 for e in exp if e['compress'] == 'deflate'),
                'stored_entries': sum(1 for e in exp if e['compress'] == 'store'),
                'central_ok': not bad,
            }
        if problems:
            for pp in part_paths.values():
                pp.unlink(missing_ok=True)
            raise RepackError('출력 검증 실패: ' + ' | '.join(problems[:5]))

        # .part → 정식 zip 이름
        for tp in self.selected:
            os.replace(part_paths[tp['id']], self.out_dir / (tp['id'] + '.zip'))

        # 매니페스트 작성
        manifests = self.write_manifests(actuals)

        # 캐시 임시폴더 정리
        if self._cache_dir_new and self.cache_dir.exists():
            try:
                self.cache_dir.rmdir()
            except OSError:
                pass

        core_actual = [actuals[tp['id']] for tp in self.core_tps if tp['id'] in actuals]
        opt_actual = [actuals[tp['id']] for tp in self.optional_tps if tp['id'] in actuals]
        self.report = {
            'schema': 'ffbe-lite-repack-report/1',
            'recipe': str(self.recipe_path), 'recipeSha256': sha256_file(self.recipe_path),
            'outDir': str(self.out_dir),
            'build': a.build, 'categories': a.categories,
            'selectedPacks': [tp['id'] for tp in self.selected],
            'manifests': manifests,
            'totals': {
                'builtPacks': len(self.selected),
                'builtEntries': sum(x['n_entries'] for x in actuals.values()),
                'builtZipBytes': sum(x['zip_bytes'] for x in actuals.values()),
                'builtUnpackedBytes': sum(x['unpackedSize'] for x in actuals.values()),
                'coreZipBytes': sum(x['zip_bytes'] for x in core_actual),
                'coreUnpackedBytes': sum(x['unpackedSize'] for x in core_actual),
                'optionalZipBytes': sum(x['zip_bytes'] for x in opt_actual),
                'optionalUnpackedBytes': sum(x['unpackedSize'] for x in opt_actual),
                'predictedBytesSelected': sum(x['predicted_zip_size'] for x in actuals.values()),
                'deltaBytesSelected': sum(x['delta_bytes'] for x in actuals.values()),
            },
            'packs': [actuals[tp['id']] for tp in self.selected],
            'sources': {
                'total': len(self.source_log),
                'fromLocal': sum(1 for s in self.source_log if s['origin'] == 'local'),
                'fromCache': sum(1 for s in self.source_log if s['origin'] == 'cache'),
                'fromHttp': sum(1 for s in self.source_log if s['origin'] == 'http'),
                'httpBytes': sum(s['bytes'] for s in self.source_log if s['origin'] == 'http'),
                'entries': self.source_log,
            },
            'elapsedSeconds': round(time.time() - self.t0, 1),
            'sourceShaVerifyLocal': bool(a.verify_local_sha),
            'deepVerify': bool(a.deep_verify),
            'ok': True,
        }
        (self.out_dir / 'repack_report.json').write_text(
            json.dumps(self.report, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'[repack] 완료: 팩 {len(self.selected)}개 · zip {human(sum(x["zip_bytes"] for x in actuals.values()))} · '
              f'예측 대비 {sum(x["delta_bytes"] for x in actuals.values()):+,} B · {self.report["elapsedSeconds"]}s')
        return 0

    # ── 매니페스트 ───────────────────────────────────────────────────────
    def pack_record(self, tp: dict, act: dict) -> collections.OrderedDict:
        return collections.OrderedDict([
            ('id', tp['id']),
            ('size', act['zip_bytes']),
            ('unpackedSize', act['unpackedSize']),
            ('sha256', act['sha256']),
            ('url', self.url_base + tp['id'] + '.zip'),
            ('file', tp['id'] + '.zip'),
        ])

    def write_manifests(self, actuals: dict[str, dict]) -> dict:
        out = {}
        oc = self.out_cfg
        # 본편
        if self.build_core:
            base = copy_ordered(self.recipe['outputTemplates']['liteManifestBase'])
            packs = [self.pack_record(tp, actuals[tp['id']]) for tp in self.core_tps]
            man = collections.OrderedDict()
            for k, v in base.items():
                man[k] = v
            # base 에는 핵심 키들이 들어 있고, 합계 키를 값에 맞게 채운다
            man['downloadBytes'] = sum(p['size'] for p in packs)
            man['installedBytes'] = sum(p['unpackedSize'] for p in packs)
            man['files'] = sum(actuals[tp['id']]['n_entries'] for tp in self.core_tps)
            man['packs'] = packs
            path = self.out_dir / oc['lite']['manifestFile']
            atomic_write_json(path, man)
            out['lite'] = {'path': str(path), 'size': path.stat().st_size, 'sha256': sha256_file(path),
                           'revision': man['revision'], 'packs': len(packs)}
            print(f'[manifest] {path.name}: rev {man["revision"]} · {len(packs)}팩 · '
                  f'dl {human(man["downloadBytes"])} · inst {human(man["installedBytes"])} · {path.stat().st_size:,} B')

        # 선택 영상
        if self.build_optional_ids:
            base = copy_ordered(self.recipe['outputTemplates']['optionalManifestBase'])
            sel_opt = [tp for tp in self.optional_tps if tp['id'] in self.build_optional_ids]
            packs = [self.pack_record(tp, actuals[tp['id']]) for tp in sel_opt]
            built_pack_ids = {p['id'] for p in packs}
            cats = []
            for c in base.get('categories', []):
                c2 = copy_ordered(c)
                c2['packs'] = [pid for pid in c['packs'] if pid in built_pack_ids]
                if not c2['packs']:
                    continue
                c2['entries'] = sum(actuals[pid]['n_entries'] for pid in c2['packs'])
                c2['downloadBytes'] = sum(actuals[pid]['zip_bytes'] for pid in c2['packs'])
                c2['installedBytes'] = sum(actuals[pid]['unpackedSize'] for pid in c2['packs'])
                cats.append(c2)
            man = collections.OrderedDict()
            for k, v in base.items():
                if k in ('categories', 'sizes', 'downloadBytes', 'installedBytes', 'files', 'packs'):
                    continue
                man[k] = v
            man['downloadBytes'] = sum(p['size'] for p in packs)
            man['installedBytes'] = sum(p['unpackedSize'] for p in packs)
            man['files'] = sum(actuals[pid]['n_entries'] for pid in built_pack_ids)
            man['categories'] = cats
            if not self.all_optional_selected:
                man['partial'] = True
                man['partialNote'] = f'부분 빌드: {sorted(built_pack_ids)} 만 포함. 전체 7팩이면 optional-movies.json.'
                fname = 'optional-movies.partial.json'
            else:
                fname = oc['optional']['manifestFile']
            man['packs'] = packs
            path = self.out_dir / fname
            atomic_write_json(path, man)
            out['optional'] = {'path': str(path), 'size': path.stat().st_size, 'sha256': sha256_file(path),
                               'revision': man['revision'], 'packs': len(packs), 'partial': not self.all_optional_selected}
            print(f'[manifest] {path.name}: rev {man["revision"]} · {len(packs)}팩 · '
                  f'dl {human(man["downloadBytes"])} · inst {human(man["installedBytes"])} · {path.stat().st_size:,} B')
        return out


def copy_ordered(obj):
    if isinstance(obj, dict):
        return collections.OrderedDict((k, copy_ordered(v)) for k, v in obj.items())
    if isinstance(obj, list):
        return [copy_ordered(v) for v in obj]
    return obj


def atomic_write_json(path: Path, obj) -> None:
    data = json.dumps(obj, ensure_ascii=False, indent=1).encode('utf-8')
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description='Plan B 라이트 팩 스트리밍 리패커')
    ap.add_argument('--recipe', required=True)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--source-dir', action='append', default=[],
                    help='로컬 원본 zip 이 있는 폴더(여러 번 지정 가능, 재귀 탐색)')
    ap.add_argument('--cache-dir', default=None, help='내려받은 원본 임시 보관(기본 <out-dir>/.sources_tmp)')
    ap.add_argument('--build', choices=['core', 'optional', 'all'], default='all')
    ap.add_argument('--categories', default=None,
                    help='선택 영상 중 만들 카테고리(쉼표): lb,beast-cg,story,od 또는 세부 lb-1000 등')
    ap.add_argument('--url-base', default=None, help='매니페스트 팩 URL 앞부분(기본 레시피 output.urlBase)')
    ap.add_argument('--keep-sources', action='store_true', help='HTTP 로 받은 원본을 다 쓴 뒤에도 삭제하지 않음')
    ap.add_argument('--overwrite', action='store_true', help='출력 폴더에 같은 이름 zip 이 있어도 덮어씀')
    ap.add_argument('--verify-local-sha', dest='verify_local_sha', action='store_true', default=True)
    ap.add_argument('--skip-local-sha', dest='verify_local_sha', action='store_false',
                    help='로컬 원본은 크기만 확인(빠름, sha256 재계산 생략)')
    ap.add_argument('--deep-verify', action='store_true', help='출력 zip 을 다시 끝까지 읽어 testzip 수행')
    args = ap.parse_args(argv)
    try:
        return Repacker(args).run()
    except RepackError as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
