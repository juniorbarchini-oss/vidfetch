"""Asks Jellyfin to look for new videos."""
import http.client
import urllib.error
import urllib.request

TIMEOUT = 5  # seconds


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key only goes to the address that was configured."""

    def redirect_request(self, *args):
        return None


opener = urllib.request.build_opener(NoRedirect)


class JellyfinError(RuntimeError):
    pass


class Jellyfin:
    def __init__(self, url: str, key: str):
        self.enabled = bool(url and key)
        self._url = url.rstrip("/")
        self._key = key

    def refresh(self) -> None:
        try:
            request = urllib.request.Request(
                f"{self._url}/Library/Refresh", method="POST", headers={"Authorization": f'MediaBrowser Token="{self._key}"'})
            opener.open(request, timeout=TIMEOUT).close()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise JellyfinError("Jellyfin rejected the API key.") from None
            if 300 <= exc.code < 400:
                raise JellyfinError("Jellyfin is at another address. Use the final address in JELLYFIN_URL.") from None
            raise JellyfinError(f"Jellyfin answered with an error ({exc.code}).") from None
        except TimeoutError:
            pass  # it received the request, and only answers when the scan has ended
        except (OSError, ValueError, http.client.HTTPException):
            raise JellyfinError("Jellyfin is not responding. Check JELLYFIN_URL.") from None
