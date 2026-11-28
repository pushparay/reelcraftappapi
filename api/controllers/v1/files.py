"""
Signed, expiring upload/download endpoints for LocalStorage (development only). They mimic
S3 pre-signed URLs: the token is the credential, so no X-Client-Id is needed.
"""
import mimetypes
import os
import re

from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.views.decorators.csrf import csrf_exempt

from api.adapters.v1.storage import get_storage
from api.adapters.v1.storage.local_storage import LocalStorage

_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


def _error(message, status):
    return JsonResponse({"response_message": message, "response_data": {}, "meta": {"error_code": "FILE_TOKEN"}},
                        status=status)


def _local():
    storage = get_storage()
    return storage if isinstance(storage, LocalStorage) else None


@csrf_exempt
def upload(request):
    storage = _local()
    if storage is None:
        return _error("Not available.", 404)
    if request.method == "OPTIONS":
        return HttpResponse(status=204)
    if request.method != "PUT":
        return _error("Method not allowed.", 405)
    data = LocalStorage.unsign(request.GET.get("token", ""))
    if not data or data.get("op") != "put":
        return _error("Upload link is invalid or expired.", 403)
    content_type = (request.META.get("CONTENT_TYPE") or "").split(";")[0].strip().lower()
    if content_type != data["ct"]:
        return _error("Content-Type does not match the upload link.", 400)
    try:
        storage.write_stream(data["k"], request, max_bytes=int(data["max"]))
    except ValueError:
        return _error("File is too large.", 413)
    return HttpResponse(status=200)


def _iter_range(path, start, length, chunk=512 * 1024):
    with open(path, "rb") as fh:
        fh.seek(start)
        remaining = length
        while remaining > 0:
            data = fh.read(min(chunk, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


def download(request):
    storage = _local()
    if storage is None:
        return _error("Not available.", 404)
    data = LocalStorage.unsign(request.GET.get("token", ""))
    if not data or data.get("op") != "get":
        return _error("Download link is invalid or expired.", 403)
    try:
        path = storage.path_for(data["k"])
    except ValueError:
        return _error("Not found.", 404)
    if not path.is_file():
        return _error("Not found.", 404)
    content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    size = path.stat().st_size

    # Single-range support so <video> seeking works (Safari requires it).
    match = _RANGE.match(request.headers.get("Range", ""))
    if match and not data.get("dl"):
        start = int(match.group(1)) if match.group(1) else max(0, size - int(match.group(2) or 0))
        end = int(match.group(2)) if match.group(1) and match.group(2) else size - 1
        end = min(end, size - 1)
        if start > end:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        resp = StreamingHttpResponse(_iter_range(path, start, end - start + 1), status=206, content_type=content_type)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
        resp["Content-Length"] = str(end - start + 1)
    else:
        resp = FileResponse(open(path, "rb"), content_type=content_type,
                            as_attachment=bool(data.get("dl")), filename=data.get("dl") or os.path.basename(path))
    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "private, max-age=300"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
