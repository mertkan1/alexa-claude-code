from alexa_claude.media import Media


def make(conf, *names):
    for n in names:
        f = conf["media"] / n
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"ID3")
    return Media(conf)


def test_finds_by_words(conf):
    m = make(conf, "birthday song.mp3", "rain.mp3", "loop/white noise.mp3")
    assert m.find("play the birthday song")["name"] == "birthday song"
    noise = m.find("play white noise")
    assert noise["name"] == "white noise" and noise["l"] == 1
    assert m.find("birthday song") is None  # not a play command: goes to Claude
    assert m.find("play a story about a dragon") is None
    assert m.find("birthday", need_command=False)["name"] == "birthday song"


def test_signed_urls(conf):
    m = make(conf, "rain.mp3")
    mid = m.find("play rain")["q"][0]
    url = m.url("https://x", mid)
    assert m.file(url.removeprefix("https://x")).name == "rain.mp3"
    assert m.file(f"/media/{'0' * 40}/{mid}.mp3") is None
