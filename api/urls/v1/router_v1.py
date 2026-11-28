from django.urls import include, path
from rest_framework.routers import DefaultRouter

from api.controllers.v1 import files
from api.controllers.v1.assets import AssetsViewSet
from api.controllers.v1.common import CommonViewSet
from api.controllers.v1.jobs import JobsViewSet
from api.controllers.v1.platforms import PlatformsViewSet

router = DefaultRouter(trailing_slash=True)


def register(prefix, viewset, basename=None):
    """Single place to register v1 ViewSets (keeps URL naming consistent)."""
    router.register(prefix, viewset, basename=basename or prefix.replace("/", "-"))


register("common", CommonViewSet)
register("platforms", PlatformsViewSet)
register("assets", AssetsViewSet)
register("jobs", JobsViewSet)

urlpatterns = [
    path("files/upload/", files.upload, name="files-upload"),
    path("files/download/", files.download, name="files-download"),
    path("", include(router.urls)),
]
