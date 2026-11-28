import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "reelcraftappapi.settings")

app = Celery("reelcraftappapi")
# All CELERY_* Django settings configure the app (acks_late, prefetch, broker...).
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(lambda: ["api"], related_name="tasks")
app.conf.imports = ("api.tasks.jobs", "api.tasks.maintenance")
