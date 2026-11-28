"""
Settings entry point. The environment is chosen with DJANGO_ENV:
development (default) | staging | production | test
"""
import os

_env = os.getenv("DJANGO_ENV", "development").lower()

if _env == "production":
    from .production import *  # noqa: F401,F403
elif _env == "staging":
    from .staging import *  # noqa: F401,F403
elif _env == "test":
    from .test import *  # noqa: F401,F403
else:
    from .development import *  # noqa: F401,F403
