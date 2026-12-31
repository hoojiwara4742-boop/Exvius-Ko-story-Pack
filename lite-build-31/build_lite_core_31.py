#!/usr/bin/env python3
# TEMPORARY (2026-12-31): v143.16.1 긴급 핫픽스 — 64MiB 조각 2개를 이어 붙여 고침판 zip 을 초안 릴리스에 올리고 조각을 지운다.
# lite-build-31/build_lite_core_31.py 를 잠시 대신한다(끝나면 원본 78db073e… 그대로 원복).
import hashlib
import json
import os
import subprocess
import sys
import time

REPO = os.environ.get("LITE_REPO") or os.environ.get("REPO") or "hoojiwara4742-boop/Exvius-Ko-story-Pack"
TAG = "v143.16.1"
PACK = {
    "name": "ko-vortex-en-49-2-icons-cpk.zip",
    "size": 103001400,
    "sha256": "011f7f12304c9686d8e99f09c1cf342ae1bd17c0dc0638c71d3582f6ce1bfd26",
    "parts": [
        {"asset": "tmp-part-ko-vortex-en-49-2-icons-cpk.zip.p01", "part": 1, "size": 67108864},
        {"asset": "tmp-part-ko-vortex-en-49-2-icons-cpk.zip.p02", "part": 2, "size": 35892536},
    ],
}
WORK = "/tmp/rejoin"
os.makedirs(WORK, exist_ok=True)
t0 = time.time()


def log(*a):
    print(*a, flush=True)


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True)
    if r.returncode != 0:
        sys.stderr.write((r.stderr or b"").decode(errors="replace")[:1500])
        raise SystemExit("gh failed: %s" % (args[:4],))
    return r.stdout.decode()


def find_release(tag):
    rels = json.loads(gh("api", "repos/%s/releases?per_page=50" % REPO))
    for r in rels:
        if r["tag_name"] == tag:
            return r
    raise SystemExit("release not found: " + tag)


def list_assets(rel_id):
    out = []
    page = 1
    while True:
        a = json.loads(gh("api", "repos/%s/releases/%s/assets?per_page=100&page=%d" % (REPO, rel_id, page)))
        if not a:
            break
        out += a
        page += 1
    return out


def download_asset(asset_id, dest):
    with open(dest, "wb") as f:
        p = subprocess.Popen(["gh", "api", "-H", "Accept: application/octet-stream",
                              "repos/%s/releases/assets/%s" % (REPO, asset_id)], stdout=f, stderr=subprocess.PIPE)
        err = p.communicate()[1]
        if p.returncode != 0:
            raise SystemExit("download failed: " + err.decode(errors="replace")[:600])


def delete_asset(asset_id):
    last = ""
    for k in range(6):
        r = subprocess.run(["gh", "api", "-X", "DELETE", "repos/%s/releases/assets/%s" % (REPO, asset_id)], capture_output=True)
        if r.returncode == 0:
            return
        last = (r.stderr or b"").decode(errors="replace")[:300]
        if "404" in last or "Not Found" in last:
            return
        time.sleep(2 + k * 2)
    raise SystemExit("delete failed: asset %s: %s" % (asset_id, last))


def verify_asset(a):
    return (a is not None and a["size"] == PACK["size"]
            and a.get("digest") == "sha256:" + PACK["sha256"] and a["state"] == "uploaded")


rel = find_release(TAG)
if rel.get("draft") is not True:
    raise SystemExit("v143.16.1 is not a draft — refusing to touch: draft=%r" % rel.get("draft"))
assets = {a["name"]: a for a in list_assets(rel["id"])}
log("release id=%s draft=%s assets=%s" % (rel["id"], rel["draft"], sorted(assets)))

if verify_asset(assets.get(PACK["name"])):
    log("target asset already uploaded & verified — skip assemble/upload")
else:
    out = os.path.join(WORK, PACK["name"])
    h = hashlib.sha256()
    total = 0
    for p in PACK["parts"]:
        a = assets.get(p["asset"])
        if a is None:
            raise SystemExit("missing part asset: " + p["asset"])
        if a["size"] != p["size"]:
            raise SystemExit("part size mismatch: %s %s != %s" % (p["asset"], a["size"], p["size"]))
        tmp = os.path.join(WORK, "dl.tmp")
        download_asset(a["id"], tmp)
        if os.path.getsize(tmp) != p["size"]:
            raise SystemExit("downloaded part size mismatch: " + p["asset"])
        with open(tmp, "rb") as f, open(out, "ab" if p["part"] > 1 else "wb") as o:
            while True:
                b = f.read(8 * 1024 * 1024)
                if not b:
                    break
                h.update(b)
                o.write(b)
                total += len(b)
        os.remove(tmp)
    if total != PACK["size"]:
        raise SystemExit("assembled size mismatch: %s != %s" % (total, PACK["size"]))
    if h.hexdigest() != PACK["sha256"]:
        raise SystemExit("assembled sha mismatch: " + h.hexdigest())
    log("assembled %s size=%s sha=%s elapsed=%.0fs" % (PACK["name"], total, h.hexdigest()[:16], time.time() - t0))
    gh("release", "upload", TAG, out, "-R", REPO)
    os.remove(out)
    assets = {a["name"]: a for a in list_assets(rel["id"])}
    a = assets.get(PACK["name"])
    if not verify_asset(a):
        raise SystemExit("post-verify failed: %s" % json.dumps(a)[:500])
    log("UPLOADED %s size=%s digest=%s state=%s" % (a["name"], a["size"], a["digest"], a["state"]))

# delete the two temp parts (only if the target asset is verified)
assets = {a["name"]: a for a in list_assets(rel["id"])}
if not verify_asset(assets.get(PACK["name"])):
    raise SystemExit("refusing to delete parts: target asset not verified")
for p in PACK["parts"]:
    aa = assets.get(p["asset"])
    if aa is not None:
        delete_asset(aa["id"])
        log("deleted part %s" % p["asset"])
left = [a["name"] for a in list_assets(rel["id"])]
log("REMAINING ASSETS: %s" % sorted(left))
if any(n.startswith("tmp-part-") for n in left):
    raise SystemExit("temp parts still left")
log("HOTFIX REJOIN DONE elapsed=%.0fs" % (time.time() - t0))
print("ALL OK")
