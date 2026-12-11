"""Porównuje odczytany stan gry z wybranym compem."""
from collections import Counter

# Te traity liczą gwiazdki bohaterów, a nie ich liczbę.
STAR_TRAITS = {"K/DA"}
TIER_BONUS = {"S": 0.9, "A": 0.6, "B": 0.3}


def comp_traits(comp, game):
    """Docelowa liczba bohaterów na trait, razem z emblematami."""
    counts = Counter()
    seen = set()
    for unit in comp["units"]:
        traits = game["champions"][unit["id"]]["traits"]
        if unit["id"] not in seen:
            counts.update(traits)
            seen.add(unit["id"])
        for item in unit["items"]:
            trait = game["items"][item]["name"].removesuffix(" Emblem")
            if trait in game["traits"] and trait not in traits:
                counts[trait] += 1
    return counts


def shop_advice(shop, comp, game):
    """Dla każdej karty w sklepie: comp / early / flex albo None."""
    name = lambda unit_id: game["champions"][unit_id]["name"]
    groups = {
        "comp": {name(u["id"]) for u in comp["units"]},
        "early": {name(u) for u in comp["early"]},
        "flex": {name(u) for u in comp["flex"]},
    }
    return [next((g for g, names in groups.items() if card in names), None) for card in shop]


def trait_progress(current, complete, comp, game):
    """Lista (trait, ile jest lub None gdy nie widać, ile docelowo, następny próg), najważniejsze najpierw.

    Przy traitach liczonych gwiazdkami cel to None, bo comp nie mówi, ile gwiazdek mieć."""
    rows = []
    for trait, target in comp_traits(comp, game).most_common():
        levels = game["traits"][trait]
        stars = trait in STAR_TRAITS
        # Większość bohaterów kończy grę na dwóch gwiazdkach.
        if target * (2 if stars else 1) < min(levels):
            continue
        have = current.get(trait, 0 if complete else None)
        rows.append((trait, have, None if stars else target, next((n for n in levels if have is not None and n > have), None)))
    return rows


def trait_text(have, target, following):
    """Np. "4 / 4", "1 / 4, próg 2" albo "13★, próg 15"."""
    count = "?" if have is None else have
    if target is None:
        return f"{count}★" + (f", próg {following}" if following else "")
    return f"{count} / {target}" + (f", próg {following}" if following and following < target else "")


def owned(units):
    """Ile sztuk każdego rozpoznanego bohatera masz na planszy i ławce."""
    return Counter(unit["name"] for unit in units or [] if unit["name"])


def worn(units):
    return [item for unit in units or [] for item in unit["items"]]


def item_advice(bench, built, comp, game):
    """Co złożyć teraz z komponentów na ławce, bez gotowych itemów: lista (item, [komponenty], dla kogo)."""
    wanted = [(item, unit["id"]) for unit in comp["units"] for item in unit["items"]]
    priority = comp["item_priority"]
    wanted.sort(key=lambda w: priority.index(w[0]) if w[0] in priority else len(priority))
    have, built, result = Counter(bench), Counter(bench + built), []
    for item, unit_id in wanted:
        # Item na innym bohaterze też się liczy, bo wraca na ławkę po jego sprzedaży.
        if built[item]:
            built[item] -= 1
            continue
        need = Counter(game["items"][item]["recipe"])
        if need and need <= have:
            have -= need
            result.append((item, list(need.elements()), unit_id))
    return result


def best_comps(state, game, count=3):
    """Compy najlepiej pasujące do stanu gry: lista (comp, Twoi bohaterowie, wspólne traity, pasujące itemy, karty ze sklepu)."""
    champions, built = owned(state["units"]), worn(state["units"])
    items_owned = state["items"] + built
    # Dwa komponenty to jeden item.
    item_count = sum(1 if game["items"][i]["recipe"] else 0.5 for i in items_owned)
    # Dwie gwiazdki to mniej więcej jeden bohater.
    current = {t: n / 2 if t in STAR_TRAITS else n for t, n in state["traits"].items() if n}
    ranked = []
    for comp in game["comps"]:
        # Tier X wymaga konkretnego augmentu, a tego nie widać na ekranie.
        if comp["tier"] == "X":
            continue
        early = {"units": [{"id": i, "items": []} for i in comp["early"]]}
        target = comp_traits(comp, game) | comp_traits(early, game)
        traits = {t: min(n, target[t]) for t, n in current.items() if target[t]}
        names = {game["champions"][i]["name"] for i in [unit["id"] for unit in comp["units"]] + comp["early"]}
        mine = [name for name, _ in champions.most_common() if name in names]
        ready = Counter(items_owned) & Counter(i for unit in comp["units"] for i in unit["items"])
        items = list(ready.elements()) + [i for i, _, _ in item_advice(state["items"], built, comp, game)]
        shop = [card for card, v in zip(state["shop"], shop_advice(state["shop"], comp, game)) if v in ("comp", "early")]
        # shortcut: wagi dobrane ręcznie na dwóch meczach, do strojenia, gdy podpowiedzi zaczną mijać się z grą
        score = (
            3 * sum(traits.values()) / max(sum(current.values()), 1)
            + 3 * len(items) / max(item_count, 1)
            + 3 * len(mine) / max(len(champions), 1)
            + len(shop) / 5
            + TIER_BONUS.get(comp["tier"], 0)
        )
        ranked.append((score, comp, mine, sorted(traits, key=traits.get, reverse=True), items, shop))
    ranked.sort(key=lambda row: -row[0])
    return [row[1:] for row in ranked[:count]]
