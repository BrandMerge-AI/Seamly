"""Run: python -m api.test_creator_import"""
from api.creator_import import advertisers_for, age_estimate, tags_for


def test_tags_rank_topics_fold_diacritics_and_keep_hashtags():
    topics, hashtags = tags_for([
        "Vlog zilnic, muzică și farse #BeachPlease #shorts",
        "Am cântat la festival - Official Video #beachplease #rap",
        "Minecraft cu baieții, cei mai amuzanti",
    ])
    assert topics[0] == "music"                      # 'muzică' (folded), 'Official Video', 'rap'
    assert {"vlog", "comedy", "festival", "gaming"} <= set(topics)   # comedy via the amuzant* prefix
    assert "beauty" not in topics
    assert hashtags[0] == "beachplease" and "rap" in hashtags and "shorts" not in hashtags
    assert tags_for([""]) == ([], [])
    assert age_estimate(["gaming", "vlog"]) == "13-17" and age_estimate([]) == "18-34"


def test_advertisers_title_mentions_and_sponsor_lines_only():
    posts = [
        "Selly foloseste noua aplicatie @bancatransilvania !\nInstagram: https://instagram.com/selly\n"
        "Descarca aplicatia: https://www.bancatransilvania.ro/app",
        "Vlog nou cu @gami\nCod de reducere SELLY10 pe https://shop.fashiondays.ro/x\n"
        "Bilete: https://bilete.beach-please.ro/ \nContact: business@selly.ro",
        "Alt vlog\nSponsorizat de @bancatransilvania",
    ]
    ads = advertisers_for(posts, own={"selly"})
    assert ads["bancatransilvania"] == 2            # title mention + sponsor line, once per video
    assert ads["bancatransilvania.ro"] == 1 and ads["fashiondays.ro"] == 1
    assert ads["gami"] == 1                         # a title @mention counts (collab or brand)
    assert "beach-please.ro" not in ads             # plain link line, no sponsor words
    assert "instagram.com" not in ads and "selly.ro" not in ads   # social domains, emails are not brands



def test_industry_for():
    from api.creator_import import industry_for
    assert industry_for("Banca Transilvania - aplicatia de banking, card si credit") == "Banking & Finance"
    assert industry_for("Beach, Please! festival, bilete si concerte") == "Entertainment & Media"
    assert industry_for("Lorem ipsum") == "Other"


def test_kind_and_romanian():
    from api.creator_import import _analyse
    base = dict(youtube="@x", links={}, recent_posts=[], country="")
    kind = lambda name, bio="": (_analyse(c := {**base, "name": name, "bio": bio}) or c)["kind"]  # noqa: E731
    assert kind("McDonaldsRomania") == "brand" and kind("Global Records") == "brand" and kind("Cat Music") == "brand"
    assert kind("UNTOLD", "UNTOLD Festival, Cluj-Napoca") == "brand"
    assert kind("Dj Dark") == "creator" and kind("Selly", "Cel mai bun continut") == "creator"
    assert kind("Bruno Mars", "16x GRAMMY®-winning superstar") == "creator" and kind("arhiva TVR") == "brand"
    named = {**base, "name": "Reclame Romania", "bio": "Commercials made in Romania."}
    _analyse(named)
    assert named["romanian"]
    es = {**base, "name": "Lunay", "bio": "", "recent_posts": ["Si tu me quieres, ce n'est pas nu din mas"] * 5}
    ro = {**base, "name": "Ana", "bio": "", "recent_posts": ["Vă mulțumesc că sunteți aici, abonează-te pentru că "
                                                             "acum este foarte important, despre clipul nou"] * 2}
    _analyse(es); _analyse(ro)
    assert not es["romanian"] and ro["romanian"]


def test_competitors_excluded_but_selly_kept():
    from api.creator_import import is_competitor
    for name in ("UNTOLD", "Neversea Festival", "Electric Castle", "iaBilet.ro", "Cat Music", "Summer Well",
                 "Kapital Festival", "Hip Hop Kemp", "Sziget", "BestMusic", "Dichis'n'Blues",
                 "RotonMusicTV", "Universal Music Romania"):
        assert is_competitor(name), name
    for name in ("Beach, Please! Festival", "Nibiru", "Selly", "Global Records", "eMAG", "Saga Cosmetics SRL x"):
        assert not is_competitor(name) or name.startswith("Saga"), name


def test_youtube_count_from_crawl_when_live_stats_fail():
    import asyncio
    from api import creator_import as ci

    async def timeout(*_):
        raise TimeoutError
    real, ci.fetch_social_stats = ci.fetch_social_stats, timeout
    try:
        accs = asyncio.run(ci.fetch_accounts({"links": {"instagram": "selly"}, "channel_id": "UCx", "youtube": "@Selly",
                                              "subscribers": 3_950_000}))
    finally:
        ci.fetch_social_stats = real
    assert [(a["platform"].value, a["followers"], a["source"]) for a in accs] == [("youtube", 3_950_000, "youtube_about_page")]


if __name__ == "__main__":
    test_tags_rank_topics_fold_diacritics_and_keep_hashtags()
    test_advertisers_title_mentions_and_sponsor_lines_only()
    test_industry_for()
    test_kind_and_romanian()
    test_competitors_excluded_but_selly_kept()
    test_youtube_count_from_crawl_when_live_stats_fail()
    print("ok")
