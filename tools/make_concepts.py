"""Developer tool: turns the text prompts below into the small `clip_concepts.json` that ships with the app.
The app itself only needs the CLIP *image* model (downloaded by the user on demand); the text side is computed once, here.

    pip install onnxruntime tokenizers
    python tools/make_concepts.py <dir with text_model_quantized.onnx and tokenizer.json> [out.json] [model id]
"""
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

OUT = Path(__file__).resolve().parents[1] / "engine" / "albengine" / "models" / "clip_concepts.json"

# id: (label shown in the app, [prompts])
MOMENT = {
    "kiss": ("Kiss", ["a bride and groom kissing", "a couple kissing", "a photo of two people kissing each other"]),
    "first_dance": ("First dance", ["a couple dancing their first dance", "a bride and groom dancing together on the dance floor"]),
    "ceremony": ("Ceremony", ["a wedding ceremony at the altar", "a bride and groom exchanging vows in front of guests", "a priest or officiant marrying a couple"]),
    "rings": ("Rings", ["a close-up photo of wedding rings", "two gold wedding bands lying on a surface", "a groom putting a ring on the bride's finger"]),
    "aisle": ("Aisle", ["a bride walking down the aisle", "a father walking his daughter down the aisle"]),
    "cake": ("Cake", ["a wedding cake", "a couple cutting the cake together", "a birthday cake with candles"]),
    "toast": ("Toast", ["people raising glasses for a toast", "champagne glasses clinking together"]),
    "confetti": ("Confetti", ["guests throwing confetti or petals at a couple", "a couple walking through sparklers"]),
    "bouquet": ("Bouquet", ["a bridal bouquet of flowers", "a bride holding a bouquet"]),
    "party": ("Party", ["guests dancing at a party", "a crowd celebrating and dancing", "friends laughing together at a party"]),
    "getting_ready": ("Getting ready", ["a bride getting ready, having her makeup done", "a groom putting on a tie and jacket", "bridesmaids helping the bride with her dress"]),
    "couple": ("Couple portrait", ["a romantic portrait of a couple", "a bride and groom posing together outdoors", "a couple looking at each other lovingly"]),
    "dress": ("Dress", ["a wedding dress hanging", "a bridal gown on a hanger", "wedding shoes and accessories"]),
    "decor": ("Décor", ["wedding decorations with flowers and candles", "an elegantly set table with flowers", "a decorated venue, nobody in the picture"]),
    "venue": ("Venue", ["the inside of a church", "an empty event hall", "a beautiful building or garden venue"]),
    "food": ("Food & drink", ["a plate of food", "glasses of champagne or drinks on a table"]),
    "scenery": ("Scenery", ["a landscape photograph", "a sunset over the sea", "a city street or skyline", "mountains and nature"]),
    # look-alikes that must not be mistaken for the real thing (a watch on a wrist is not a wedding ring)
    "hands": ("Hands", ["a close-up of a hand wearing a wristwatch", "a man with his arms crossed wearing a suit and a watch", "a close-up of hands and arms", "a close-up of a sleeve and a cuff"]),
    "clothes": ("Clothing", ["a close-up of a suit jacket and tie", "a close-up of a dress fabric", "a person's torso in a formal outfit"]),
    # decoys for things that are not wedding / party content, so they do not leak into the labels above
    "animals": ("Animals", ["a photo of animals", "a pet dog or cat", "wild animals in nature"]),
    "sport": ("Sport", ["a sports match with players", "people running or playing sport"]),
    "street": ("Street", ["a busy city street with buildings and cars", "a photo of a crowd in a public place"]),
    "plain": ("People", ["a person standing and looking at the camera", "a casual snapshot of a few people", "a portrait of a person"]),
}
# a photo is "junk" when these win against the ordinary / good prompts
JUNK = {
    "good": ["a nice photo", "a clear, well exposed photograph of people or a place", "a sharp, well composed photograph"],
    "bad": ["a blurry photo", "a photo of the floor", "a photo of a ceiling", "a very dark photo where nothing is visible",
            "a photo of the back of someone's head", "an accidental photo taken with the lens covered", "a person with their mouth full of food, eating",
            "a person caught mid-blink with eyes closed, an unflattering photo"],
}
ROLE = {
    "bride": ["a bride in a white wedding dress", "a woman wearing a white bridal gown and veil"],
    "groom": ["a groom in a suit and bow tie", "a man in a wedding tuxedo with a boutonniere"],
    "guest": ["a wedding guest in casual formal clothes", "a person in an ordinary outfit"],
    "child": ["a small child", "a little girl in a flower girl dress"],
}
AESTHETIC = {
    "good": ["a beautiful, professional photograph with great composition and light", "a stunning, award-winning photo"],
    "bad": ["a boring, badly composed amateur snapshot", "an ugly, poorly lit photo"],
}


def main(src: Path, out: Path = OUT, model: str = "clip-vit-base-patch32") -> None:
    tok = Tokenizer.from_file(str(src / "tokenizer.json"))
    sess = ort.InferenceSession(str(src / "text_model_quantized.onnx"))

    def embed(prompts):
        vs = []
        for p in prompts:
            ids = np.array([tok.encode(p).ids], dtype=np.int64)
            v = sess.run(None, {"input_ids": ids})[0][0]
            vs.append(v / np.linalg.norm(v))
        m = np.mean(vs, axis=0)
        return [round(float(x), 5) for x in m / np.linalg.norm(m)]

    res = {"model": model, "moment": [], "junk": {}, "role": {}, "aesthetic": {}}
    for k, (label, prompts) in MOMENT.items():
        res["moment"].append({"id": k, "label": label, "emb": embed(prompts)})
    for k, ps in JUNK.items():
        res["junk"][k] = [embed([p]) for p in ps]
    for k, ps in ROLE.items():
        res["role"][k] = embed(ps)
    for k, ps in AESTHETIC.items():
        res["aesthetic"][k] = [embed([p]) for p in ps]
    out.write_text(json.dumps(res, separators=(",", ":")))
    print("wrote", out, out.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else OUT, sys.argv[3] if len(sys.argv) > 3 else "clip-vit-base-patch32")
