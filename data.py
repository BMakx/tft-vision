"""Pobiera compy z TFT Academy i dane setu (championy, traity, itemy) do folderu data/."""
import html
import json
import re
import time
import urllib.request
from pathlib import Path

DATA = Path(__file__).parent / "data"
SET = DATA / "set.json"
DDRAGON = "https://ddragon.leagueoflegends.com"
METATFT = "https://data.metatft.com/lookups/TFTSet{}_latest_en_us.json"
ACADEMY = "https://tftacademy.com"
SECTIONS = ["Early Units", "Item Priority", "Flex Units", "Positioning Example", "Alt Builds", "General Tips"]


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def parse_index(page):
    """Zwraca patch i listę (slug, tier) w kolejności ze strony."""
    patch = re.search(r'patch:"([^"]+)"', page)[1]
    comps, tier = {}, None
    for letter, slug in re.findall(r'id="(\w)-tier-banner"|href="/tierlist/comps/(set-\d+-[\w-]+)"', page):
        if letter:
            tier = letter
        else:
            comps.setdefault(slug, tier)
    return patch, comps


def parse_comp(page):
    """Wyciąga z poradnika jednostki z itemami, wczesne i zamienne jednostki oraz priorytet itemów."""
    title = html.unescape(re.search(r"<title>(.+?) TFT Comp Guide", page)[1])
    # Strona zawiera ten sam poradnik dwa razy (desktop i mobile), bierzemy pierwszy.
    guide = page.split("Copy team code")[1]
    parts = re.split("|".join(SECTIONS), guide)
    sections = dict(zip(["Board"] + re.findall("|".join(SECTIONS), guide), parts))

    def units(section):
        result = []
        for kind, name in re.findall(r"/(champion_icons|items)/([\w-]+)\.webp", sections.get(section, "")):
            if kind == "champion_icons":
                result.append({"id": name, "items": []})
            elif result:
                result[-1]["items"].append(name)
        return result

    tips = html.unescape(re.sub(r"<!--.*?-->|<[^>]+>", " ", sections.get("General Tips", "")))

    return {
        "name": title,
        "units": units("Board"),
        "early": [u["id"] for u in units("Early Units")],
        "flex": [u["id"] for u in units("Flex Units")],
        "item_priority": re.findall(r"/items/([\w-]+)\.webp", sections.get("Item Priority", "")),
        "tips": " ".join(tips.split()).split(" Copy comp")[0],
    }


def update():
    for folder in ("items", "champions"):
        (DATA / folder).mkdir(parents=True, exist_ok=True)
    patch, index = parse_index(get(f"{ACADEMY}/tierlist/comps").decode())
    meta = json.loads(get(METATFT.format(re.match(r"\d+", patch)[0])))

    champions = {u["apiName"]: {k: u[k] for k in ("name", "cost", "traits")} for u in meta["units"] if u["name"]}
    # Dwie wersje Akali mają w grze tę samą nazwę, różnią się traitem.
    champions["DA_AkaliKDA19"]["name"] = "Akali K/DA"
    champions["DA_Akali_TrueDamage19"]["name"] = "Akali True Damage"
    traits = {t["name"]: [e["minUnits"] for e in t["effects"]] for t in meta["traits"]}

    version = json.loads(get(f"{DDRAGON}/api/versions.json"))[0]
    icons = json.loads(get(f"{DDRAGON}/cdn/{version}/data/en_US/tft-item.json"))["data"].values()
    icons = {i["id"]: i["image"]["full"] for i in icons}
    items = {}
    for item in meta["items"]:
        items[item["apiName"]] = {"name": item["name"], "recipe": item["composition"]}
        icon = DATA / "items" / f"{item['apiName']}.png"
        if item["apiName"] in icons and not icon.exists():
            icon.write_bytes(get(f"{DDRAGON}/cdn/{version}/img/tft-item/{icons[item['apiName']]}"))

    for champion in json.loads(get(f"{DDRAGON}/cdn/{version}/data/en_US/tft-champion.json"))["data"].values():
        splash = DATA / "champions" / f"{champion['id']}.png"
        if champion["id"] in champions and not splash.exists():
            splash.write_bytes(get(f"{DDRAGON}/cdn/{version}/img/tft-champion/{champion['image']['full']}"))

    comps = []
    for slug, tier in index.items():
        comps.append({"tier": tier, **parse_comp(get(f"{ACADEMY}/tierlist/comps/{slug}").decode())})
        time.sleep(0.5)

    result = {
        "patch": patch,
        "champions": champions,
        "traits": traits,
        "items": items,
        "comps": comps,
    }
    check(result)
    # Podmiana na końcu, żeby przerwane pobieranie nie zostawiło uszkodzonego pliku.
    fresh = SET.with_suffix(".tmp")
    fresh.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8")
    fresh.replace(SET)
    return result


def check(game):
    """Zmiana układu strony nie może nadpisać dobrych danych pustymi albo niespójnymi."""
    if len(game["comps"]) < 10:
        raise ValueError(f"tylko {len(game['comps'])} compów")
    for comp in game["comps"]:
        ids = [u["id"] for u in comp["units"]] + comp["early"] + comp["flex"]
        items = [i for u in comp["units"] for i in u["items"]]
        if len(comp["units"]) < 5 or not game["champions"].keys() >= set(ids) or not game["items"].keys() >= set(items):
            raise ValueError(f"niepełny comp {comp['name']}")


def load():
    """Dane z dysku, bez internetu. Pobiera je tylko przy pierwszym uruchomieniu."""
    return json.loads(SET.read_text(encoding="utf8")) if SET.exists() else update()


def refresh():
    """Raz dziennie pobiera nową metę w tle. Bez internetu zostaje poprzednia. True, gdy jest coś nowego."""
    if time.time() - SET.stat().st_mtime < 24 * 3600:
        return False
    old = load()
    try:
        return update() != old
    except Exception as error:
        print(f"Nie udało się odświeżyć mety, zostaje patch {old['patch']}: {error}")
        return False


if __name__ == "__main__":
    d = update()
    print(f"Patch {d['patch']}: {len(d['comps'])} compów, {len(d['champions'])} championów, {len(d['items'])} itemów")
