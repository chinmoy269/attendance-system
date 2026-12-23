from django.conf import settings
from django.shortcuts import render
from django.utils.cache import add_never_cache_headers


class PortalHeaders:
    """Keep private responses out of browser caches and restrict portal content."""

    policy = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Django normally replaces the 404 template with a debug page locally.
        if settings.DEBUG and response.status_code == 404 and request.accepts("text/html"):
            response = render(request, "404.html", status=404)
        response["Content-Security-Policy"] = self.policy
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "same-origin"
        add_never_cache_headers(response)
        return response
