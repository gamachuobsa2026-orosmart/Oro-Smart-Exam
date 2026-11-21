from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def role_required(*roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            user = request.user

            if not user.is_authenticated:
                return redirect_to_login(
                    request.get_full_path(),
                    login_url="web-login",
                )

            # Superuser Admin qofa bakka bu'a.
            if user.is_superuser and "ADMIN" in roles:
                return view_func(request, *args, **kwargs)

            if getattr(user, "role", None) in roles:
                return view_func(request, *args, **kwargs)

            raise PermissionDenied

        return wrapper
    return decorator


def admin_required(view_func):
    return role_required("ADMIN")(view_func)
