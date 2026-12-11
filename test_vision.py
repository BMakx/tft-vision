from collections import Counter

import cv2
import numpy as np

import advice
import chat
import data
import label
from app import new_match
from reader import LEVEL, Reader, load_image
from units import SIZE, covered, find_units

game = data.load()
reader = Reader(game)


def check_reader():
    early = reader.read(load_image("testdata/early.jpg"))
    units = early.pop("units")
    assert all(not unit["items"] for unit in units)
    assert early == {
        "stage": "2-3",
        "level": 4,
        "gold": 14,
        "shop": ["Qiyana", "Gragas", "Qiyana", "Kayn", "Taric"],
        "traits": {"Ionic Spark": 3, "Arcanist": 2, "Frontman": 2, "Juggernaut": 1, "Swiftstriker": 1, "Rock": 1},
        "traits_complete": True,
        "items": ["DA_Component_SparringGloves", "DA_Component_BFSword", "DA_Component_RecurveBow"],
    }, early
    # Dymek itemu zasłania część traitów, więc lista nie może udawać kompletnej.
    tooltip = reader.read(load_image("testdata/tooltip.jpg"))
    assert tooltip["traits"]["Classical"] == 4 and not tooltip["traits_complete"], tooltip
    worn = {u["name"]: [game["items"][i]["name"] for i in u["items"]] for u in tooltip["units"] if u["items"]}
    assert worn == {"Elise": ["Sunfire Cape"], "Jhin": ["Infinity Edge", "Guinsoo's Rageblade", "Gambler's Blade"]}, worn
    # Infinity Force to artefakt, który gra rysuje mniejszy od zwykłych itemów.
    worn = [game["items"][i]["name"] for i in reader.worn_by(load_image("testdata/items.png"), (5, 6, 95, 106))]
    assert worn == ["Giant Slayer", "Infinity Force", "Hextech Gunblade"], worn
    # Spisane z obrazu. None to bohater zasłonięty czarnym polem.
    names = [u["name"] for u in tooltip["units"]]
    board = ["Yunara", "Lux", "Annie", "Renata Glasc", "Elise", "Samira", None, "Jhin"]
    assert names == board + ["Elise", "Swain", "Yunara", "Annie", "Elise", "Yunara", "Garen", "Renata Glasc", "Swain"], names
    # Traity rozpoznanej planszy nie mogą przekraczać tego, co pokazuje panel w grze.
    traits = {c["name"]: c["traits"] for c in game["champions"].values() if c["traits"]}
    for state in (early | {"units": units}, tooltip):
        board = {u["name"] for u in state["units"] if u["name"] and not u["bench"]}
        for trait, count in Counter(t for name in board for t in traits[name]).items():
            assert count <= (state["traits"].get(trait) or 99), (trait, count, state)
    # Sama cyfra bez "Lvl." nie jest levelem (dymek traitu, karuzela).
    image = load_image("testdata/early.jpg")
    image[882:910, 340:388] = image[882:910, 388:389]
    assert reader.number(image, LEVEL) == 4 and reader.level(image) is None
    # Sama ławka, bez planszy: przejście do walki, a nie brak itemów.
    image = load_image("testdata/tooltip.jpg")
    image[:660] = 0
    assert find_units(image) and reader.units(image) is None
    # Dymek z opisem to nie bohater.
    tip = np.full((SIZE, SIZE, 3), (20, 16, 12), np.uint8)
    cv2.putText(tip, "Buy XP", (5, 90), 0, 1, (200, 220, 220), 2)
    assert covered(tip) and reader.recognize([tip, np.full_like(tip, (230, 190, 20))]) == [None, None]


    # Potwory stoją na planszy już w fazie zakupów, a w walce bez ławki lista byłaby niepełna.
    image = load_image("testdata/tooltip.jpg")
    cv2.rectangle(image, (900, 120), (962, 123), (30, 30, 160), -1)
    assert len(find_units(image)) == 17
    image[660:] = 0
    assert find_units(image) == []
    assert new_match("5-7", "1-3") and not new_match("2-1", "2-2") and not new_match(None, "1-1")


def check_advice():
    gnar, vayne = "DA_Gnar19", "DA_Vayne19"
    comp = {
        "units": [
            {"id": gnar, "items": []},
            {"id": vayne, "items": ["DA_LastWhisper", "DA_GuinsoosRageblade"]},
        ],
        "early": ["DA_Olaf19"],
        "flex": ["DA_Draven19"],
        "item_priority": ["DA_GuinsoosRageblade"],
    }
    assert advice.shop_advice(["Vayne", "Olaf", "Draven", "Zoe", None], comp, game) == ["comp", "early", "flex", None, None]
    # Jeden łuk wystarcza na jeden item, wygrywa ten z priorytetem.
    bench = ["DA_Component_RecurveBow", "DA_Component_SparringGloves", "DA_Component_NeedlesslyLargeRod"]
    assert [a[0] for a in advice.item_advice(bench, [], comp, game)] == ["DA_GuinsoosRageblade"]
    # Rageblade już złożony, więc łuk idzie na drugi item.
    assert [a[0] for a in advice.item_advice(bench, ["DA_GuinsoosRageblade"], comp, game)] == ["DA_LastWhisper"]
    trait = game["champions"][gnar]["traits"][0]
    assert advice.comp_traits(comp, game)[trait] >= 1
    assert all(row[1] is None for row in advice.trait_progress({}, False, comp, game))
    # K/DA liczy gwiazdki, więc liczba bohaterów nie może być celem.
    kda = {**comp, "units": [{"id": i, "items": []} for i in ("DA_19_Ahri", "DA_Leona19")]}
    assert ("K/DA", 13, None, 15) in advice.trait_progress({"K/DA": 13}, True, kda, game)

    # Same traity K/DA muszą prowadzić do compa K/DA, a compy zależne od augmentu odpadają.
    state = {"items": [], "units": None, "shop": [None] * 5, "traits": {"K/DA": 8, "Bodyguard": 1}}
    best = advice.best_comps(state, game)
    assert len(best) == 3 and best[0][0]["name"].startswith("K/DA") and all(row[0]["tier"] != "X" for row in best)
    # Sami bohaterowie, bez traitów i itemów, też wystarczą do wskazania compa.
    target = next(c for c in game["comps"] if "Jhin" in c["name"])
    units = [{"name": game["champions"][u["id"]]["name"], "items": [], "bench": True} for u in target["units"]]
    best = advice.best_comps({**state, "units": units, "traits": {}}, game)
    assert best[0][0] is target and len(best[0][1]) == len({u["name"] for u in units})


def check_data():
    data.check(game)
    # Zepsuta strona z compami nie może nadpisać zapisanej mety.
    for broken in ({**game, "comps": []}, {**game, "champions": {}}):
        try:
            data.check(broken)
        except ValueError:
            continue
        raise AssertionError("zepsute dane przeszły")


def check_labels():
    # 8 jednostek na planszy i 9 na ławce, bez paska gracza.
    assert len(find_units(load_image("testdata/tooltip.jpg"))) == 17
    boxes = [((600, 300, 690, 400), "Zoe"), ((1000, 700, 1090, 800), "Ahri")]
    classes = ["Ahri", "Zoe"]
    assert label.from_yolo(label.to_yolo(boxes, classes, 1920, 1080), classes, 1920, 1080) == boxes


def check_chat():
    text = chat.knowledge(game)
    # Cache działa tylko, gdy instrukcja jest identyczna co do znaku.
    assert text == chat.knowledge(game)
    assert all(comp["name"] in text for comp in game["comps"])
    assert "Last Whisper = " in text and "Juggernaut: 2/4/6" in text


check_reader()
check_advice()
check_data()
check_chat()
check_labels()
print("ok")
