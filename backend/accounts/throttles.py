from rest_framework.throttling import SimpleRateThrottle


class IPAddressRateThrottle(SimpleRateThrottle):
    """Apply a scoped rate limit to the request IP, regardless of auth state."""

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }


class LoginRateThrottle(IPAddressRateThrottle):
    scope = "auth_login"
    rate = "10/minute"


class RegisterRateThrottle(IPAddressRateThrottle):
    scope = "auth_register"
    rate = "5/minute"
