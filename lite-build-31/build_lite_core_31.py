#!/usr/bin/env python3
# TEMPORARY (2026-12-31): rejoin 64MiB parts uploaded to draft releases and publish the joined asset.
# Replaces lite-build-31/build_lite_core_31.py only for the approved v143.16.0 deployment;
# the original script is restored right after. Phase is read from lite-build-31/PHASE.txt.
import hashlib, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("LITE_REPO") or os.environ.get("REPO") or "hoojiwara4742-boop/Exvius-Ko-story-Pack"
PHASE = open(os.path.join(HERE, "PHASE.txt"), encoding="utf-8").read().strip()
CPK = json.loads(r"""{"name": "ko-vortex-en-49-2-icons-cpk.zip", "size": 104694059, "sha256": "404106fca8db3b1de4537eeede2a11fc2cce458ef8528292ff2f988c50783d58", "parts": [{"asset": "tmp-part-ko-vortex-en-49-2-icons-cpk.zip.p01", "part": 1, "size": 67108864}, {"asset": "tmp-part-ko-vortex-en-49-2-icons-cpk.zip.p02", "part": 2, "size": 37585195}]}""")
PACKS = json.loads(r"""[{"name": "lite-core-13.zip", "size": 437823200, "sha256": "8a6537f1e7dead81039287c52f151f1fdded16fe4c02cb3b562b52056fdf1b4a", "parts": [{"asset": "lite-core-13.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-13.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-13.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-13.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-13.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-13.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-13.zip.p07", "part": 7, "size": 35170016}]}, {"name": "lite-core-14.zip", "size": 437400065, "sha256": "1d6aa2e7f404b70544bd58c6ec35b3f03be70127ae09ded699c30f0275093138", "parts": [{"asset": "lite-core-14.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-14.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-14.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-14.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-14.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-14.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-14.zip.p07", "part": 7, "size": 34746881}]}, {"name": "lite-core-15.zip", "size": 438507682, "sha256": "603fd313233543dc57a56dce336743d31cdb6f4331395b853c13f4f7f9f538b7", "parts": [{"asset": "lite-core-15.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-15.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-15.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-15.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-15.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-15.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-15.zip.p07", "part": 7, "size": 35854498}]}, {"name": "lite-core-16.zip", "size": 439568671, "sha256": "6b99bd73b776606614992cc8b48928657ccad08e682c583dc4f0711992c0a952", "parts": [{"asset": "lite-core-16.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-16.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-16.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-16.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-16.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-16.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-16.zip.p07", "part": 7, "size": 36915487}]}, {"name": "lite-core-17.zip", "size": 440433485, "sha256": "85599fe9521d34dc67eb717cb188db1cade35757155caf6d367f032538d7b867", "parts": [{"asset": "lite-core-17.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-17.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-17.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-17.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-17.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-17.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-17.zip.p07", "part": 7, "size": 37780301}]}, {"name": "lite-core-18.zip", "size": 440089893, "sha256": "375fda7b3650e9abbd619306069678ac8bac0b5b61cce0f8aa7e0263c42aed36", "parts": [{"asset": "lite-core-18.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-18.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-18.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-18.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-18.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-18.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-18.zip.p07", "part": 7, "size": 37436709}]}, {"name": "lite-core-19.zip", "size": 423567099, "sha256": "798caed95c34ecaab9e0918098e6634d8fe30f050d48021079257b2fdceab1c3", "parts": [{"asset": "lite-core-19.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-19.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-19.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-19.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-19.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-19.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-19.zip.p07", "part": 7, "size": 20913915}]}, {"name": "lite-core-20.zip", "size": 439336739, "sha256": "fabfb5fec087011b255aa96c10da0e9f67d39694b56c4a66ea6fd26778d01b2d", "parts": [{"asset": "lite-core-20.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-20.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-20.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-20.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-20.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-20.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-20.zip.p07", "part": 7, "size": 36683555}]}, {"name": "lite-core-21.zip", "size": 438679453, "sha256": "a8ff64ff8f1ab89830da1438fda71186c3ac9698459769dacd7c65c89df460a2", "parts": [{"asset": "lite-core-21.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-21.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-21.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-21.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-21.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-21.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-21.zip.p07", "part": 7, "size": 36026269}]}, {"name": "lite-core-22.zip", "size": 437846532, "sha256": "1baef785a2ece576068d0ca9265bb74418feb443e023601f3241bef2e5d02e77", "parts": [{"asset": "lite-core-22.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-22.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-22.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-22.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-22.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-22.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-22.zip.p07", "part": 7, "size": 35193348}]}, {"name": "lite-core-23.zip", "size": 440148742, "sha256": "0f6ffcd3a59b01d077297cf02dab02a91a64a3cf2d485a0f3656b01ef9007546", "parts": [{"asset": "lite-core-23.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-23.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-23.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-23.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-23.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-23.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-23.zip.p07", "part": 7, "size": 37495558}]}, {"name": "lite-core-24.zip", "size": 439920669, "sha256": "fad3322dbcfe8c421af56ea2f59a9948732f240c3c5f2da9a418512f34aa5800", "parts": [{"asset": "lite-core-24.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-24.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-24.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-24.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-24.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-24.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-24.zip.p07", "part": 7, "size": 37267485}]}, {"name": "lite-core-25.zip", "size": 439906646, "sha256": "aba47dde952b30e30d098c3dda17084e94fb2147183342005d8e4905af6768ea", "parts": [{"asset": "lite-core-25.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-25.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-25.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-25.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-25.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-25.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-25.zip.p07", "part": 7, "size": 37253462}]}, {"name": "lite-core-26.zip", "size": 440369018, "sha256": "8e40e9d766a8832e21bf4851f35446f70ec304590078b2276818ca55a08dbeb6", "parts": [{"asset": "lite-core-26.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-26.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-26.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-26.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-26.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-26.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-26.zip.p07", "part": 7, "size": 37715834}]}, {"name": "lite-core-27.zip", "size": 423629572, "sha256": "21c70f764829c82997f1ee5483a033dae98d291802aad5b934277aef390ae4de", "parts": [{"asset": "lite-core-27.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-27.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-27.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-27.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-27.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-27.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-27.zip.p07", "part": 7, "size": 20976388}]}, {"name": "lite-core-28.zip", "size": 431747877, "sha256": "a633e83a9eaa5c20d2375bc8acea1dc96266af8cc326e77cf93ac9ae1a0b0aa8", "parts": [{"asset": "lite-core-28.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-28.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-28.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-28.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-28.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-28.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-28.zip.p07", "part": 7, "size": 29094693}]}, {"name": "lite-core-29.zip", "size": 439684319, "sha256": "9736958aca1932cd4921a9dae636b729b33d6b53bb6d8afd2793f0b0042d4951", "parts": [{"asset": "lite-core-29.zip.p01", "part": 1, "size": 67108864}, {"asset": "lite-core-29.zip.p02", "part": 2, "size": 67108864}, {"asset": "lite-core-29.zip.p03", "part": 3, "size": 67108864}, {"asset": "lite-core-29.zip.p04", "part": 4, "size": 67108864}, {"asset": "lite-core-29.zip.p05", "part": 5, "size": 67108864}, {"asset": "lite-core-29.zip.p06", "part": 6, "size": 67108864}, {"asset": "lite-core-29.zip.p07", "part": 7, "size": 37031135}]}, {"name": "lite-core-30.zip", "size": 38648585, "sha256": "844b50d52f65285551b1808cd3064307d47cc9557a72b17f237e6338fe1eb086", "parts": [{"asset": "lite-core-30.zip.p01", "part": 1, "size": 38648585}]}]""")
WORK = "/tmp/rejoin"; os.makedirs(WORK, exist_ok=True)
t0 = time.time()

def log(*a): print(*a, flush=True)

def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True)
    if r.returncode != 0:
        sys.stderr.write((r.stderr or b"").decode(errors="replace")[:1500]); raise SystemExit("gh failed: %s" % (args[:4],))
    return r.stdout.decode()

def find_release(tag):
    rels = json.loads(gh("api", "repos/%s/releases?per_page=50" % REPO))
    for r in rels:
        if r["tag_name"] == tag: return r
    raise SystemExit("release not found: " + tag)

def list_assets(rel_id):
    out = []; page = 1
    while True:
        a = json.loads(gh("api", "repos/%s/releases/%s/assets?per_page=100&page=%d" % (REPO, rel_id, page)))
        if not a: break
        out += a; page += 1
    return out

def download_asset(asset_id, dest):
    with open(dest, "wb") as f:
        p = subprocess.Popen(["gh", "api", "-H", "Accept: application/octet-stream",
                              "repos/%s/releases/assets/%s" % (REPO, asset_id)], stdout=f, stderr=subprocess.PIPE)
        err = p.communicate()[1]
        if p.returncode != 0: raise SystemExit("download failed: " + err.decode(errors="replace")[:600])

def delete_asset(asset_id):
    last = ""
    for k in range(6):
        r = subprocess.run(["gh", "api", "-X", "DELETE", "repos/%s/releases/assets/%s" % (REPO, asset_id)], capture_output=True)
        if r.returncode == 0: return
        last = (r.stderr or b"").decode(errors="replace")[:300]
        if "404" in last or "Not Found" in last: return
        time.sleep(2 + k * 2)
    raise SystemExit("delete failed: asset %s: %s" % (asset_id, last))

def upload_asset(tag, path, name, clobber):
    a = ["release", "upload", tag, "%s#%s" % (path, name), "-R", REPO]
    if clobber: a.append("--clobber")
    gh(*a)

def assemble(pack, src_assets, rel_id):
    out = os.path.join(WORK, pack["name"])
    h = hashlib.sha256(); total = 0
    for p in pack["parts"]:
        a = src_assets.get(p["asset"])
        if a is None: raise SystemExit("missing part asset: " + p["asset"])
        if a["size"] != p["size"]: raise SystemExit("part size mismatch: %s %s != %s" % (p["asset"], a["size"], p["size"]))
        tmp = os.path.join(WORK, "dl.tmp")
        download_asset(a["id"], tmp)
        if os.path.getsize(tmp) != p["size"]: raise SystemExit("downloaded part size mismatch: " + p["asset"])
        with open(tmp, "rb") as f, open(out, "ab" if p["part"] > 1 else "wb") as o:
            while True:
                b = f.read(8 * 1024 * 1024)
                if not b: break
                h.update(b); o.write(b); total += len(b)
        os.remove(tmp)
    if total != pack["size"]: raise SystemExit("assembled size mismatch %s: %s != %s" % (pack["name"], total, pack["size"]))
    if h.hexdigest() != pack["sha256"]: raise SystemExit("assembled sha mismatch %s: %s" % (pack["name"], h.hexdigest()))
    return out

if PHASE == "cpk":
    rel = find_release("v143.16.0")
    assets = {a["name"]: a for a in list_assets(rel["id"])}
    if CPK["name"] in assets: raise SystemExit("target asset already exists on v143.16.0: " + CPK["name"])
    out = assemble(CPK, assets, rel["id"])
    log("assembled %s %s %s" % (CPK["name"], CPK["size"], CPK["sha256"][:16]))
    upload_asset("v143.16.0", out, CPK["name"], clobber=False)
    assets2 = {a["name"]: a for a in list_assets(rel["id"])}
    a = assets2.get(CPK["name"])
    if not a or a["size"] != CPK["size"] or a.get("digest") != "sha256:" + CPK["sha256"] or a["state"] != "uploaded":
        raise SystemExit("post-verify failed: %s" % json.dumps(a)[:500])
    for p in CPK["parts"]:
        delete_asset(assets[p["asset"]]["id"])
    os.remove(out)
    log("CPK PHASE DONE uploaded=%s size=%s digest=%s remaining_assets=%d" % (CPK["name"], a["size"], a["digest"], len(list_assets(rel["id"]))))
elif PHASE == "lite":
    staging = find_release("tmp-lite-parts-1231")
    sassets = {a["name"]: a for a in list_assets(staging["id"])}
    lrel = find_release("lite-v1")
    la = {a["name"]: a for a in list_assets(lrel["id"])}
    for pack in PACKS:
        a = la.get(pack["name"])
        done = bool(a and a["size"] == pack["size"] and a.get("digest") == "sha256:" + pack["sha256"] and a["state"] == "uploaded")
        if not done:
            out = assemble(pack, sassets, staging["id"])
            upload_asset("lite-v1", out, pack["name"], clobber=True)
            os.remove(out)
            la = {a["name"]: a for a in list_assets(lrel["id"])}
            a = la.get(pack["name"])
            if not a or a["size"] != pack["size"] or a.get("digest") != "sha256:" + pack["sha256"] or a["state"] != "uploaded":
                raise SystemExit("post-verify failed for %s: %s" % (pack["name"], json.dumps(a)[:500]))
        for p in pack["parts"]:
            aa = sassets.get(p["asset"])
            if aa is None: continue
            delete_asset(aa["id"])
            del sassets[p["asset"]]
        log("%s %s size=%s digest=%s  elapsed=%.0fs" % (pack["name"], "already done" if done else "OK", a["size"], a["digest"][:30], time.time() - t0))
    la = list_assets(lrel["id"])
    if len(la) != 46: raise SystemExit("lite-v1 asset count != 46: %d" % len(la))
    if len(sassets) != 0: raise SystemExit("staging parts still left: %d" % len(sassets))
    log("LITE PHASE DONE lite-v1 assets=%d staging_left=%d" % (len(la), len(sassets)))
else:
    raise SystemExit("unknown phase " + PHASE)
log("ALL OK")
