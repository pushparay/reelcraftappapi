"""Server-generated storage keys. User supplied names never reach the object store."""
from api.constants.media import MIME_EXTENSIONS


def source_key(client_id, asset_id, mime_type):
    return f"uploads/{client_id}/{asset_id}/source.{MIME_EXTENSIONS[mime_type]}"


def output_key(client_id, job_id, ext):
    return f"outputs/{client_id}/{job_id}/output.{ext}"


def thumbnail_key(client_id, job_id):
    return f"outputs/{client_id}/{job_id}/thumb.jpg"
