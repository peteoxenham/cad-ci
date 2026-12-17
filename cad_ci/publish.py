"""Publish one review from the default branch. Never check out a PR, extract its ZIP or post its Markdown."""
import hashlib
from http.client import HTTPSConnection
import io
import json
import os
from pathlib import Path
import re
from struct import pack, unpack
from urllib.parse import urlencode, urlsplit
from zipfile import ZipFile
import zlib

from .checks import Invalid, TITLE as TITLE_PATTERN, code, parse, read, require
from .comment import ASSET, MARK, PREVIOUS, comment, image_names, revision

# Defaults are for tests. The publisher process overrides them from the environment.
REPO = "example/parts"
WORKFLOW = ".github/workflows/cad-review.yml"
TITLE = "CAD"
REQUIRE_PRIVATE = True
MAX_ZIP = 24 * 1024**2
PNG = b"\x89PNG\r\n\x1a\n"


def number(value, field):
    # GitHub IDs can exceed 2^53. Keep them as integers below 2^63.
    require(type(value) is int and 0 < value < 2**63, "invalid "+field)
    return value


def request(host, path, *, method="GET", token=None, data=None, media="application/json", limit=2**22):
    """Fixed destinations, no cookie jar, ambient auth, automatic redirects or response logging."""
    headers = {"User-Agent": "cad-ci", "Accept": "application/vnd.github+json"}
    if host == "github.com":
        headers["Accept"] = "image/avif,image/webp,image/png,image/*,*/*;q=0.8"
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers["Content-Type"] = media
    conn = HTTPSConnection(host, timeout=40)
    try:
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        body = response.read(limit+1)
        require(len(body) <= limit, "oversize response")
        return response.status, response.getheader("Location"), body
    finally:
        conn.close()


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    status,_,raw = request("api.github.com", "/repos/"+REPO+path, token=os.environ["GH_TOKEN"],
                           method=method, data=data, limit=10*1024**2)
    require(status in (200,201), f"GitHub API returned {status}")
    return parse(raw)


def download(run):
    attempt = number(run["run_attempt"], "run attempt")
    rid = number(run["id"], "run")
    name = f"cad-review-{attempt}"
    records = api(f"/actions/runs/{rid}/artifacts?name={name}")["artifacts"]
    require(len(records)==1 and records[0]["name"]==name and not records[0]["expired"], "missing review")
    record = records[0]
    require(record["workflow_run"]["id"]==rid and record["workflow_run"]["head_sha"]==run["head_sha"]
            and 0 < record["size_in_bytes"] <= MAX_ZIP, "wrong archive")
    aid = number(record["id"], "artifact")
    status,url,_ = request("api.github.com", f"/repos/{REPO}/actions/artifacts/{aid}/zip",
                           token=os.environ["GH_TOKEN"])
    require(status==302, "missing archive redirect")
    target = urlsplit(url)
    require(target.scheme=="https" and target.hostname.endswith((".blob.core.windows.net",".githubusercontent.com"))
            and not target.username and not target.port, "unexpected artifact store")
    status,_,blob = request(target.hostname,target.path+"?"+target.query,limit=MAX_ZIP)
    require(status==200 and "sha256:"+hashlib.sha256(blob).hexdigest()==record["digest"], "bad ZIP digest")
    return blob


def chunk(tag, data):
    return pack(">I",len(data)) + tag + data + pack(">I", zlib.crc32(tag+data))


def probe(width=64, height=48):
    """Generated flat color, with no geometry, text or project data."""
    line = b"\x00"+b"\x49\xa4\xac\xff"*width
    return (PNG + chunk(b"IHDR",pack(">IIBBBBB",width,height,8,6,0,0,0)) +
            chunk(b"IDAT",zlib.compress(line*height)) + chunk(b"IEND",b""))


def check_png(raw):
    """Allow only fixed-size RGB(A) images with bounded inflation."""
    require(raw.startswith(PNG), "bad image")
    offset, size, data = len(PNG), 0, bytearray()
    while offset < len(raw):
        n,tag = unpack(">I4s",raw[offset:offset+8])
        end = offset+12+n
        part = raw[offset+8:end-4]
        require(end <= len(raw) and raw[offset:end]==chunk(tag,part), "invalid PNG chunk")
        if tag==b"IHDR":
            w,h,bits,color,compression,filtering,interlace = unpack(">IIBBBBB",part)
            require(offset==8 and (w,h,bits,compression,filtering,interlace)==(1080,720,8,0,0,0)
                    and color in (2,6), "unexpected raster")
            size = h*(1+w*(4 if color==6 else 3))
        elif tag==b"IDAT" and size:
            data.extend(part)
        elif tag==b"IEND" and end==len(raw) and data and n==0:
            inflater = zlib.decompressobj()
            require(len(inflater.decompress(data,size+1))==size and inflater.eof and
                    not inflater.unused_data and not inflater.unconsumed_tail, "bad image size")
            return
        else:
            raise Invalid("unexpected image data")
        offset = end
    raise Invalid("truncated image")


def review(blob, base, head):
    """Only read bounded, expected members as bytes. The trusted formatter builds all markup."""
    with ZipFile(io.BytesIO(blob)) as archive:
        names = archive.namelist()
        require(len(names)<=11 and len(names)==len(set(names)) and
                all(re.fullmatch(r"manifest\.json|comment\.md|(?:[0-3]-[01]|context|detail)\.png",n) for n in names)
                and sum(x.file_size for x in archive.infolist())<=MAX_ZIP, "bad ZIP directory")
        require(archive.getinfo("manifest.json").file_size <= 2**21, "large review")
        data = parse(archive.read("manifest.json"))
        require(data["head"]==head and data["base"]==base, "review commits do not match the event")
        comment(data, {})  # Validate all displayed fields before any upload.
        files = {}
        for name in image_names(data):
            raw = archive.read(name)
            check_png(raw)
            files[name] = raw
        return data, files


def upload(repo_id, name, raw):
    # Same binary POST as github.com/cli/cli internal/attachments/client.go.
    query = urlencode({"name":name, "content_type":"image/png", "repository_id":repo_id})
    status,_,result = request("uploads.github.com","/user-attachments/assets?"+query,method="POST",
                              token=os.environ["CAD_CI_ATTACHMENT_TOKEN"],data=raw,
                              media="application/octet-stream")
    require(status in (200,201), f"GitHub attachment endpoint returned HTTP {status}")
    url = parse(result)["url"]
    require(ASSET.fullmatch(url), "unexpected attachment URL")
    return url


def attach(repo_id, files):
    if not files:
        return {}, None
    if not os.environ.get("CAD_CI_ATTACHMENT_TOKEN"):
        return {}, ("Store `CAD_CI_ATTACHMENT_TOKEN` on the comment job's environment. "
                    "Download the pictures from the review run until that secret is set.")
    if REQUIRE_PRIVATE:
        test = upload(repo_id,"access-test.png",probe())
        # Never follow a redirect to a CDN. An ambiguous result keeps every real picture in the artifact.
        status,_,_ = request("github.com",urlsplit(test).path)
        print(f"Anonymous GET of synthetic image {test} returned HTTP {status}.")
        require(status==404, "anonymous image privacy was not established")
    return {name:upload(repo_id,"review-"+name,raw) for name,raw in files.items()}, None


def branch_name(value):
    parts = value.split("/") if type(value) is str else []
    require(parts and 1 <= len(value) <= 250 and all(
            part and part not in (".", "..") and not part.startswith("-") for part in parts)
            and all(c.isascii() and c not in " \t~^:?*[\\\x7f" for c in value), "invalid default branch")
    return value


def source(event):
    repo,run = event["repository"],event["workflow_run"]
    rid = number(repo["id"], "repository")
    base = branch_name(repo.get("default_branch"))
    require((repo["private"] is True or not REQUIRE_PRIVATE) and repo["full_name"]==REPO
            and run["event"]=="pull_request" and run["path"]==WORKFLOW and run["repository"]["id"]==rid
            and run["head_repository"]["id"]==rid and run["conclusion"] in ("success","failure","timed_out"),
            "wrong trigger")
    candidates = run["pull_requests"]
    if not candidates:
        # Some workflow_run payloads omit the association. Resolve it from GitHub, never the ZIP.
        sha = revision(run["head_sha"])
        candidates = [p for p in api(f"/commits/{sha}/pulls?per_page=100") if
                      p["state"]=="open" and p["head"]["sha"]==sha and p["head"]["ref"]==run["head_branch"]
                      and p["head"]["repo"] and p["head"]["repo"]["id"]==rid and p["base"]["ref"]==base]
        if not candidates:
            return None
    require(len(candidates)==1, "ambiguous pull request")
    pr = candidates[0]
    require(pr["base"]["ref"]==base and pr["base"]["repo"]["id"]==rid==pr["head"]["repo"]["id"]
            and pr["head"]["sha"]==run["head_sha"], "wrong target")
    return number(pr["number"],"pull request"), revision(pr["base"]["sha"]), revision(run["head_sha"])


def current(pr, head):
    info = api(f"/pulls/{pr}")
    base = branch_name(info["base"]["repo"].get("default_branch"))
    return (info["state"]=="open" and info["base"]["ref"]==base and info["head"]["sha"]==head
            and info["base"]["repo"]["full_name"]==REPO==info["head"]["repo"]["full_name"]
            and (info["base"]["repo"]["private"] is True or not REQUIRE_PRIVATE))


def post(pr, text):
    # Read every page, never edit a user's lookalike comment.
    endpoint = f"/issues/{pr}/comments"
    page = 1
    while True:
        rows = api(f"{endpoint}?per_page=100&page={page}")
        for row in rows:
            if (row["user"]["login"]=="github-actions[bot]" and row["user"]["type"]=="Bot"
                    and row["body"].startswith((MARK+"\n", PREVIOUS+"\n"))):
                cid = number(row["id"],"comment")
                return api(f"/issues/comments/{cid}", "PATCH", {"body":text})
        if len(rows)<100:
            return api(endpoint, "POST", {"body":text})
        page += 1


def publish(event):
    target = source(event)
    if not target:
        print("No open PR for this run.")
        return
    pr,base,head = target
    run = event["workflow_run"]
    link = f"https://github.com/{REPO}/actions/runs/{number(run['id'],'run')}"
    if not current(pr,head):
        print("Closed or superseded pull request.")
        return
    failed = False
    try:
        data,files = review(download(run),base,head)
        require((run["conclusion"]=="success") == (data["status"]=="complete"),"inconsistent run status")
    except Exception as exc:
        print("Review not available ·", type(exc).__name__)
        data = dict(version=1, status="comparison-failed", base=base, head=head)
        files,failed = {},True
    try:
        urls,notice = attach(event["repository"]["id"],files)
    except Exception as exc:
        print("Attachments withheld ·", str(exc) if type(exc) is Invalid else type(exc).__name__)
        failed = True
        urls,notice = {}, ("Could not upload with `CAD_CI_ATTACHMENT_TOKEN`. "
                          "Check that environment secret, then download the pictures from the review run.")
    if current(pr,head):
        post(pr, comment(data,urls,link=link,notice=notice,title=TITLE))
    if failed:
        raise SystemExit("Review could not be published in full. Check the preceding step.")


def configure():
    """Apply the trusted workflow's settings. A pull request cannot change this process."""
    global REPO, WORKFLOW, TITLE, REQUIRE_PRIVATE
    REPO = os.environ.get("CAD_CI_REPOSITORY", REPO)
    WORKFLOW = os.environ.get("CAD_CI_WORKFLOW", WORKFLOW)
    TITLE = code(os.environ.get("CAD_CI_TITLE", TITLE), "title", TITLE_PATTERN)
    REQUIRE_PRIVATE = os.environ.get("CAD_CI_PRIVATE", "true" if REQUIRE_PRIVATE else "false") != "false"


def main():
    configure()
    event = read(Path(os.environ["GITHUB_EVENT_PATH"]))
    branch = branch_name(event["repository"].get("default_branch"))
    require(os.environ["GITHUB_EVENT_NAME"]=="workflow_run" and os.environ["GITHUB_REF"]=="refs/heads/"+branch
            and os.environ["GITHUB_REPOSITORY"]==REPO, "not a default-branch workflow_run")
    publish(event)


if __name__ == "__main__":
    main()
