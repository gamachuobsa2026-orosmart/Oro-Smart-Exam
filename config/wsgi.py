import os
import time
import traceback

from django.core.wsgi import get_wsgi_application

_start_time = time.time()

print(
    "[ORO-STARTUP] WSGI_IMPORT_BEGIN",
    flush=True,
)

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings"
)

print(
    "[ORO-STARTUP] DJANGO_SETTINGS_CONFIGURED",
    flush=True,
)

try:
    application = get_wsgi_application()

    print(
        "[ORO-STARTUP] WSGI_APPLICATION_READY "
        f"elapsed={time.time() - _start_time:.2f}s",
        flush=True,
    )

except Exception:
    print(
        "[ORO-STARTUP] WSGI_APPLICATION_FAILED",
        flush=True,
    )
    traceback.print_exc()
    raise
