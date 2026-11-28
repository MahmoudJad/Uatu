import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

USER_AGENT = "Mozilla/5.0 (compatible; ArabicContentEngine/1.0)"


def _transient(e: BaseException) -> bool:
    if isinstance(e, httpx.HTTPStatusError):
        return e.response.status_code == 429 or e.response.status_code >= 500
    return isinstance(e, httpx.TransportError)


client = httpx.Client(
    timeout=15, follow_redirects=True, headers={"User-Agent": USER_AGENT}
)


@retry(retry=retry_if_exception(_transient), stop=stop_after_attempt(4),
       wait=wait_exponential(multiplier=5, max=40), reraise=True)
def get(url: str, **kw) -> httpx.Response:
    r = client.get(url, **kw)
    r.raise_for_status()
    return r
