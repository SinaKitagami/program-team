import discord

SITE = "https://ja.wikipedia.org"
HEADERS = {"User-Agent": f"sina-chan/3 (https://home.sina-chan.com/) discord.py/{discord.__version__}"}
IMAGE_SIZE = 800


async def look_up(session, words):
    """いちばん近いページの(題名, 要約, 画像のURL)。曖昧さ回避のページは、要約がNone。見つからなければNone"""
    params = {
        "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
        "generator": "search", "gsrsearch": words, "gsrlimit": "1",
        "prop": "extracts|pageimages|pageprops", "exintro": "1", "explaintext": "1",
        "piprop": "thumbnail", "pithumbsize": str(IMAGE_SIZE), "ppprop": "disambiguation"}
    async with session.get(f"{SITE}/w/api.php", params=params, headers=HEADERS) as response:
        response.raise_for_status()
        answer = await response.json()
    if "error" in answer:
        raise ValueError(f"Wikipediaの返事: {answer['error'].get('code')}")
    pages = answer.get("query", {}).get("pages")
    if not pages:
        return None
    page = pages[0]
    is_ambiguous = "disambiguation" in page.get("pageprops", {})
    summary = None if is_ambiguous else page.get("extract") or None
    return page["title"], summary, page.get("thumbnail", {}).get("source")
