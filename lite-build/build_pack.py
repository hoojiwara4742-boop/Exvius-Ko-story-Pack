#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""450 MiB 이하 독립 zip 하나를 레시피대로 만든다 (프로세스 1개 = 팩 1개 이상, 원하면 여러 팩).

원본 팩은 로컬 단일 파일 또는 500MB 조각(원격 다운로드분·content-r56)을 이어 읽는다.
zip 바이트는 원본 리패커와 같은 규칙(고정 날짜 2026-12-28 00:00:00, store 또는 deflate level 9,
레시피 항목 순서, force_zip64=False) → 같은 입력이면 바이트까지 동일.

출력: <out-dir>/<id>.zip  (임시 <id>.zip.part 에 쓴 뒤 rename)
      <out-dir>/<id>.build.json  (실측 size·sha256·unpackedSize·항목수·예측 대비 등)
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time
import zipfile
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'out'
FIXED_DT = (2026, 12, 28, 0, 0, 0)
DEFLATE_LEVEL = 9
CHUNK = 1 << 20
MIB = 1024 * 1024
HARD_ZIP_BYTES = 450 * MIB
APP_LIMIT = 2147483648


class RepackError(Exception):
    pass


class PackTooBig(RepackError):
    pass


class HashingWriter:
    """write 를 받아 해시·바이트 수를 누적하고 상한을 강제하는 파일 래퍼."""
    def __init__(self, f, limit):
        self.f = f; self.limit = limit; self.count = 0
        self.h = hashlib.sha256()

    def write(self, data):
        if self.count + len(data) > self.limit:
            raise PackTooBig(f'zip 이 상한 {self.limit:,} B 를 넘음 ({self.count + len(data):,})')
        n = self.f.write(data)
        self.h.update(data); self.count += len(data)
        return n

    def tell(self):
        return self.count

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


class MultiPartFile(io.RawIOBase):
    """여러 조각 파일을 이어 붙인 하나의 읽기 전용 seekable 파일 객체."""
    def __init__(self, parts):
        self.parts = [str(p) for p in parts]
        self.sizes = [os.path.getsize(p) for p in self.parts]
        self.offs = [0]
        for s in self.sizes:
            self.offs.append(self.offs[-1] + s)
        self.total = self.offs[-1]
        self.pos = 0
        self._cur = -1
        self._fh = None

    def readable(self): return True
    def seekable(self): return True

    def seek(self, off, whence=0):
        if whence == 0: self.pos = off
        elif whence == 1: self.pos += off
        elif whence == 2: self.pos = self.total + off
        if self.pos < 0: self.pos = 0
        return self.pos

    def tell(self): return self.pos

    def _part_of(self, pos):
        lo, hi = 0, len(self.offs) - 2
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.offs[mid] <= pos: lo = mid
            else: hi = mid - 1
        return lo

    def readinto(self, b):
        n = len(b)
        if n == 0 or self.pos >= self.total: return 0
        i = self._part_of(self.pos)
        if i != self._cur:
            if self._fh: self._fh.close()
            self._fh = open(self.parts[i], 'rb'); self._cur = i
        self._fh.seek(self.pos - self.offs[i])
        want = min(n, self.offs[i + 1] - self.pos)
        chunk = self._fh.read(want)
        b[:len(chunk)] = chunk
        self.pos += len(chunk)
        return len(chunk)

    def close(self):
        if self._fh: self._fh.close(); self._fh = None
        super().close()


def open_source(s):
    if s['mode'] == 'single':
        return open(s['path'], 'rb')
    elif s['mode'] == 'parts':
        return io.BufferedReader(MultiPartFile(s['parts']), buffer_size=4 << 20)
    elif s['mode'] == 'remote':
        parts = [Path(s['tmp_dir']) / nm for nm in s['part_names']]
        if not all(p.is_file() for p in parts):
            raise RepackError(f'원격 조각 없음: {s["id"]}')
        return io.BufferedReader(MultiPartFile(parts), buffer_size=4 << 20)
    raise RepackError(f'알 수 없는 source mode: {s["mode"]}')


def build_one(tp, recipe, plan_sources, dl_report, out_dir: Path, force=False, keep_tmp=False):
    pack_id = tp['id']
    out_zip = out_dir / (pack_id + '.zip')
    out_report = out_dir / (pack_id + '.build.json')
    if out_zip.exists() and not force:
        if out_report.exists():
            rep = json.loads(out_report.read_text(encoding='utf-8'))
            if rep.get('ok') and rep.get('sha256'):
                print(f'[skip] {pack_id} 이미 빌드됨 ({rep["zip_bytes"]:,} B)')
                return rep
        raise RepackError(f'{out_zip} 가 이미 있는데 build report 가 없습니다')
    part_path = out_dir / (pack_id + '.zip.part')
    if part_path.exists():
        part_path.unlink()
    t0 = time.time()

    # 준비 확인
    for pid in tp['source_packs']:
        s = plan_sources.get(pid)
        if s is None:
            raise RepackError(f'source_plan 에 없음: {pid}')
        if s['mode'] == 'remote':
            if not dl_report.get(pid, {}).get('verified'):
                raise RepackError(f'원격 원본 미완료: {pid}')

    entries = tp['entries']
    # 원본 팩 순서가 단조 증가하는지 확인(캐시 없이 순차 열기 위함)
    last_i = -1
    for e in entries:
        if e['src_pack_index'] < last_i:
            raise RepackError(f'entries 가 src_pack_index 순이 아님: {e["path"]}')
        last_i = e['src_pack_index']

    cur_pid = None; zf = None; infos = None; fh = None
    written = []
    unpacked_sum = 0
    deflate_n = 0; store_n = 0
    try:
        with open(part_path, 'wb') as raw:
            hw = HashingWriter(raw, HARD_ZIP_BYTES)
            with zipfile.ZipFile(hw, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as tw:
                for idx, e in enumerate(entries):
                    if e['src_pack'] != cur_pid:
                        if zf is not None:
                            zf.close(); fh.close()
                        s = plan_sources[e['src_pack']]
                        fh = open_source(s)
                        zf = zipfile.ZipFile(fh)
                        infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}
                        cur_pid = e['src_pack']
                    info = infos.get(e['path'])
                    if info is None:
                        raise RepackError(f'원본에 항목 없음: {e["path"]} (팩 {cur_pid})')
                    if info.file_size != e['unpackedSize']:
                        raise RepackError(f'항목 크기 불일치: {e["path"]} 원본 {info.file_size} != 레시피 {e["unpackedSize"]}')
                    zi = zipfile.ZipInfo(e['path'], date_time=FIXED_DT)
                    if e['compress'] == 'deflate':
                        zi.compress_type = zipfile.ZIP_DEFLATED
                        zi._compresslevel = DEFLATE_LEVEL
                        deflate_n += 1
                    else:
                        zi.compress_type = zipfile.ZIP_STORED
                        store_n += 1
                    crc = 0; n = 0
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
                    written.append(e['path'])
                    unpacked_sum += n
                if zf is not None:
                    zf.close(); fh.close()
            hw.flush()
            zip_bytes = hw.count
            zip_sha = hw.h.hexdigest()
        if len(written) != len(entries) or set(written) != {e['path'] for e in entries} or len(written) != len(set(written)):
            raise RepackError('항목 목록 불일치')
        if unpacked_sum != tp['unpackedSize']:
            raise RepackError(f'unpackedSize 불일치 {unpacked_sum} != {tp["unpackedSize"]}')
        if zip_bytes > HARD_ZIP_BYTES:
            raise PackTooBig(f'zip {zip_bytes:,} > {HARD_ZIP_BYTES:,}')
        if zip_bytes >= APP_LIMIT:
            raise PackTooBig('앱 2GiB 상한 위반')
        os.replace(part_path, out_zip)
    except Exception:
        if part_path.exists():
            part_path.unlink()
        raise

    rep = {
        'id': pack_id, 'channel': tp['channel'], 'category': tp['category'],
        'n_entries': len(written), 'unpackedSize': unpacked_sum,
        'zip_bytes': zip_bytes, 'sha256': zip_sha,
        'predicted_zip_size': tp['predicted_zip_size'],
        'delta_bytes': zip_bytes - tp['predicted_zip_size'],
        'deflate_entries': deflate_n, 'stored_entries': store_n,
        'max_zip_bytes_limit': HARD_ZIP_BYTES,
        'under_hard_limit': zip_bytes <= HARD_ZIP_BYTES,
        'seconds': round(time.time() - t0, 2),
        'ok': True,
    }
    out_report.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'[built] {pack_id:24s} {zip_bytes:>11,} B ({zip_bytes/MIB:6.1f} MiB) '
          f'delta {rep["delta_bytes"]:+,} B · {len(written):5d}항목 · {rep["seconds"]:.1f}s')
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--recipe', default=str(OUT / 'build_plan_b_recipe.json'))
    ap.add_argument('--out-dir', default=str(OUT / 'build'))
    ap.add_argument('--packs', nargs='*', help='팩 id 들 (또는 --ready)')
    ap.add_argument('--ready', action='store_true', help='현재 원본이 모두 준비된 팩 전부')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--max-seconds', type=float, default=250, help='이 시간을 넘기면 새 팩 시작 안 함')
    args = ap.parse_args()
    out_dir = Path(args.out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    recipe = json.loads(Path(args.recipe).read_text(encoding='utf-8'))
    plan = json.loads((OUT / 'source_plan.json').read_text(encoding='utf-8'))['sources']
    dl_path = OUT / 'source_dl_report.json'
    dl = json.loads(dl_path.read_text(encoding='utf-8')).get('packs', {}) if dl_path.exists() else {}
    by_id = {t['id']: t for t in recipe['targetPacks']}
    if args.packs:
        ids = args.packs
    elif args.ready:
        ids = []
        for t in recipe['targetPacks']:
            ok = True
            for pid in t['source_packs']:
                s = plan[pid]
                if s['mode'] == 'remote':
                    if not dl.get(pid, {}).get('verified'):
                        ok = False; break
            if ok:
                ids.append(t['id'])
    else:
        ap.error('--packs 또는 --ready 필요')
    t0 = time.time(); built = 0; skipped = 0; failed = []
    for pid in ids:
        if time.time() - t0 > args.max_seconds:
            print('[max-seconds] stop before', pid); break
        tp = by_id.get(pid)
        if tp is None:
            failed.append((pid, 'unknown pack')); continue
        try:
            rep = build_one(tp, recipe, plan, dl, out_dir, force=args.force)
            if rep.get('seconds') == 0 or True:
                pass
        except RepackError as e:
            print(f'[FAIL] {pid}: {e}')
            failed.append((pid, str(e)))
            if isinstance(e, PackTooBig):
                return 2
    done = [p for p in ids if (out_dir / (p + '.zip')).exists()]
    print(f'SUMMARY ids={len(ids)} built_or_existing={len(done)} failed={len(failed)} elapsed={time.time()-t0:.1f}s')
    if failed:
        print('FAILED:', failed[:5])
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
