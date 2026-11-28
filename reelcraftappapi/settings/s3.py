"""
Object storage settings. When AWS_STORAGE_BUCKET_NAME is set the S3 adapter is used,
otherwise the LocalStorage adapter (development only) stores files under MEDIA_ROOT and
serves them through a signed, expiring Django view.
"""
import os

AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")
AWS_STORAGE_BUCKET_NAME = os.getenv("AWS_STORAGE_BUCKET_NAME", "")
AWS_S3_REGION_NAME = os.getenv("AWS_S3_REGION_NAME", "us-east-1")
# Optional: S3 compatible endpoints (MinIO, Cloudflare R2, DigitalOcean Spaces...)
AWS_S3_ENDPOINT_URL = os.getenv("AWS_S3_ENDPOINT_URL", "") or None

STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "s3" if AWS_STORAGE_BUCKET_NAME else "local")

# Pre-signed URL lifetimes (seconds)
PRESIGNED_UPLOAD_EXPIRY_S = int(os.getenv("PRESIGNED_UPLOAD_EXPIRY_S", 600))
PRESIGNED_DOWNLOAD_EXPIRY_S = int(os.getenv("PRESIGNED_DOWNLOAD_EXPIRY_S", 600))

# Public base URL of this API, used by LocalStorage to build absolute signed URLs.
PUBLIC_API_BASE_URL = os.getenv("PUBLIC_API_BASE_URL", "http://localhost:8000").rstrip("/")
