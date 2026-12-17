# tft-vision

I wanted to see how much of a TFT game you can read from the screen alone. Turns out quite a lot: shop, gold, traits, items, and which champions you have on the board. The app compares that with comps from [TFT Academy](https://tftacademy.com) and tells you what to buy and what to build.

## ⚠️ DO NOT USE THIS IN RANKED

This is a hobby project, not a way to climb. Riot doesn't allow tools that give live advice based on your game state, in normals either, so you can get your account punished. If you just want to try it out, run it on screenshots.

![app next to the game](docs/app.png)

## Running it

You need Windows, [uv](https://docs.astral.sh/uv/), the English client and a 1920x1080 screen. The app itself is in Polish.

```
git clone https://github.com/BMakx/tft-vision
cd tft-vision
uv run python app.py
```

The first start takes a few minutes because it downloads comps and icons. After that it works offline.

Press a side mouse button and it picks the 3 comps that fit you best. There's also a chat with Claude Haiku, but you need your own API key for it (`TFT_ANTHROPIC_API_KEY`).

It only takes screenshots. It doesn't click anything or touch the game's memory.

## Champion recognition

The HP bars give away where the champions are, then a small ResNet18 says who is who. If it's less than 70% sure, it says nothing.

At first it kept learning the arena instead of the champion. So I took screenshots of 64 empty arenas, cut the champions out of their background and trained on random floors:

![champions on different floors](docs/tlo.png)

On matches it had never seen, it names 85-90% of the champions it knows (67% with the first version), and it's almost never wrong: 2 mistakes out of about 1100 names. All of those matches are mine, so don't expect exactly the same on your screen.

It knows 61 champions for now, plus the Infernal Idol summon. Champions it doesn't know are the weak spot: in the last test it took 7 of 21 such crops for somebody else.

## Dataset

`baza/` has 3534 labeled 128x128 crops from set 19, one folder per champion. `_nikt` is empty floor, `unknown` is champions I don't have enough pictures of. There are no full screenshots or player names in there.

To train on it:

```
uv run --group train python train.py
```

To use your own games, run `screenshot.py` while playing and label the shots in `label.py`. `train.py` will then use those instead.

## Not working yet

- star levels and HP
- other resolutions and languages
- the rest of the champions

Not affiliated with Riot Games. TFT and its art belong to them.
