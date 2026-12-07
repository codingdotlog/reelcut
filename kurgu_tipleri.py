"""
ReelCut kurgu ayarları — PLATFORMLAR ve KURGU TİPLERİ.

Bu dosyayı düzenleyerek kurgu mantığını kendine göre ayarlayabilirsin.
  - "guide" metinleri yapay zekâya giden kurgu talimatıdır (İngilizce yazıldı, model en iyi böyle anlıyor;
    istersen Türkçe de yazabilirsin, o da çalışır).
  - "pace": çekim sürelerinin çarpanı (0.7 = daha hızlı kesim, 1.5 = daha uzun/sakin çekimler)
  - "dur_factor": varsayılan video süresinin çarpanı
  - "transitions": bu tipte izin verilen geçişler
  - "hook": yapay zekâ yokken (yerel modda) giriş klibi nasıl seçilsin:
        motion = en hareketli, quality = en net/kaliteli, last = en son çekilen (ör. yemekte bitmiş tabak)
"""

# --------------------------------------------------------------------------- PLATFORMLAR
# shot = (tipik en kısa, tipik en uzun, "kahraman" çekim en uzun) saniye
PLATFORMS = {
    "reel": {
        "label": "Instagram Reels (9:16)", "w": 1080, "h": 1920, "dur": 30, "fit": "akilli",
        "shot": (0.8, 2.5, 4.0),
        "guide": ("Vertical 9:16 Instagram Reel. Viewers decide in 1–2 s whether to keep watching: the hook "
                  "must be instantly striking. Aesthetic, polished feel works well on Instagram. The ending "
                  "should ideally loop smoothly back into the first shot so the reel replays."),
    },
    "tiktok": {
        "label": "TikTok (9:16)", "w": 1080, "h": 1920, "dur": 20, "fit": "akilli",
        "shot": (0.6, 2.0, 3.0),
        "guide": ("Vertical 9:16 TikTok. Even faster and more raw/authentic than Instagram. The hook must hit "
                  "in the very first second (motion, surprise, face, curiosity). Keep energy high, no slow "
                  "build-ups, no long establishing shots. Loopable ending."),
    },
    "shorts": {
        "label": "YouTube Shorts (9:16)", "w": 1080, "h": 1920, "dur": 30, "fit": "akilli",
        "shot": (0.8, 2.5, 4.0),
        "guide": ("Vertical 9:16 YouTube Shorts. Strong hook in the first 1–2 s, slightly more informative / "
                  "story-driven than TikTok, loopable ending helps retention."),
    },
    "youtube": {
        "label": "YouTube (16:9 yatay)", "w": 1920, "h": 1080, "dur": 60, "fit": "blur",
        "shot": (2.0, 5.0, 8.0),
        "guide": ("Horizontal 16:9 YouTube video watched on bigger screens with more patience. Still open with "
                  "a strong hook in the first 3–5 s (a quick teaser of 2–4 of the best moments works great), "
                  "then let shots breathe. Build a clear beginning → middle → end; establishing wide shots are "
                  "welcome after the hook; quicker cuts only in energetic sequences. Horizontal clips match the "
                  "frame; vertical clips get a blurred background, so don't stack many vertical clips in a row."),
    },
    "kare": {
        "label": "Instagram kare gönderi (1:1)", "w": 1080, "h": 1080, "dur": 30, "fit": "akilli",
        "shot": (0.8, 3.0, 4.5),
        "guide": ("Square 1:1 Instagram feed video. Pacing like a reel, slightly calmer. Hook in 1–2 s. "
                  "Subjects must work in a centred square crop."),
    },
}

ALL_TRANSITIONS = ["cut", "dissolve", "fadeblack", "fadewhite", "slideleft", "slideup",
                   "zoomin", "smoothleft", "circleopen"]

# --------------------------------------------------------------------------- KURGU TİPLERİ
STYLES = {
    "otomatik": {
        "label": "Otomatik (içeriğe bakıp yapay zekâ seçsin)",
        "short": "Yapay zekâ görüntülere bakıp tipi kendisi seçer",
        "pace": 1.0, "dur_factor": 1.0, "hook": "motion",
        "transitions": ALL_TRANSITIONS,
        "guide": ("AUTO: first look at all clips and decide which genre fits the footage best: yemek (food/recipe), "
                  "mekan (venue promo), gezi (travel), vlog, urun (product), etkinlik (event/wedding/concert), "
                  "aksiyon (sport/action), emlak (real estate) or genel (mixed). Put it in detected_style and apply "
                  "that genre's logic — food: money-shot hook, then cooking order, end on hero dish/bite; venue: "
                  "atmosphere → space → details → signature → name/sign; travel: breathtaking hook, journey grouped "
                  "by location, sunset climax; vlog: teaser hook then strict chronology, faces matter; product: "
                  "action hook → features → in use → hero shot; event: peak hook → build-up → peak → emotional end; "
                  "action: extreme hook, very fast cuts, slow-motion peaks; real estate: walk-through order, smooth "
                  "long shots; genel: strongest visual story."),
    },
    "yemek": {
        "label": "Yemek / tarif",
        "short": "Bitmiş tabakla açılır, tarif sırasıyla akar",
        "pace": 0.85, "dur_factor": 1.0, "hook": "last",
        "transitions": ["cut", "dissolve", "zoomin"],
        "guide": ("FOOD / RECIPE. Hook: open on the 'money shot' — the finished dish, a cheese pull, a sauce pour, "
                  "a sizzle, a knife cut revealing the inside or a first bite — then go back and show the process. "
                  "Structure: hook (most appetizing) → ingredients (quick) → prep steps in the real cooking order "
                  "(chopping, mixing: quick rhythmic cuts) → cooking (sizzle, steam, flip) → plating → hero shot of "
                  "the dish → bite / reaction / final close-up that loops back to the hook. Never show a step after "
                  "its result in the process part. Prefer close-ups, macro texture, steam, glossy sauces; drop shots "
                  "where the food looks dull or the frame is messy. Slow motion on pours, drips, cheese pulls, "
                  "sprinkles and splashes (when min_speed allows). Hard cuts; 'zoomin' at most once into the hero dish."),
    },
    "mekan": {
        "label": "Mekân tanıtımı (kafe, restoran, otel, mağaza)",
        "short": "Atmosfer → detaylar → imza ürün → logo",
        "pace": 1.25, "dur_factor": 1.0, "hook": "quality",
        "transitions": ["cut", "dissolve", "fadeblack", "smoothleft"],
        "guide": ("VENUE PROMO (café, restaurant, bar, hotel, shop, salon). Goal: make the viewer want to visit. "
                  "Hook: the most atmospheric or signature visual (signature dish/drink being served, the best "
                  "interior view, a striking design detail, a lively moment). Structure: hook → entrance / exterior → "
                  "wide interior to establish the space → atmosphere (light, people enjoying, staff at work) → details "
                  "(decor, textures, menu, products) → signature products/dishes → closing shot showing the name, "
                  "sign or logo, or the best wide view (brand recall). Smooth gimbal / slow moves are valuable: give "
                  "them room. Prefer clean, well-lit, tidy frames; drop empty-looking or messy shots. Elegant pacing; "
                  "dissolves are fine for mood shifts; gentle slow motion on pours/serving when min_speed allows."),
    },
    "gezi": {
        "label": "Gezi / seyahat",
        "short": "Manzarayla açılır, gün batımında doruk",
        "pace": 1.0, "dur_factor": 1.0, "hook": "motion",
        "transitions": ["cut", "dissolve", "fadeblack", "slideleft", "smoothleft", "zoomin"],
        "guide": ("TRAVEL. Goal: wanderlust. Hook: the single most breathtaking view or exciting moment (drone / "
                  "top view, dramatic landscape, jumping into the sea, landmark reveal). Structure: hook → departure "
                  "/ arrival (plane window, road, walking in) → establishing wide shots → exploring: landmarks, streets, "
                  "local life, food, activities — group shots by location, keep a rough chronological journey → "
                  "climax: golden hour / sunset / best viewpoint → calm closing shot (walking away, sunset, view). "
                  "Alternate wide landscapes with POV and close details (hands, food, textures). Whip transitions "
                  "(slideleft/smoothleft) can link two locations when both shots move in the same direction; dissolve "
                  "for time jumps (day → night). Speed up (1.5–3x) long walks, traffic, clouds; slow motion for water, "
                  "jumps, hair or flags in the wind."),
    },
    "vlog": {
        "label": "Vlog / günlük",
        "short": "Günün en iyi anı, sonra kronolojik akış",
        "pace": 1.15, "dur_factor": 1.3, "hook": "motion",
        "transitions": ["cut", "dissolve", "fadeblack"],
        "guide": ("VLOG / DAY IN THE LIFE. Goal: personal, authentic story. Hook: the most interesting, funny or "
                  "emotional moment of the day as a teaser, ideally with a face. Structure: teaser hook → start of the "
                  "day → events in true chronological order → highlight moment → wind down (evening, night, going "
                  "home). Strictly keep chronology after the hook. Faces, talking, reactions and interactions matter "
                  "more than pretty b-roll — give them a bit more time. Jump cuts are fine; mainly hard cuts, a "
                  "dissolve or fadeblack for big time jumps. Speed up (2–4x) routine activities (cleaning, walking, "
                  "driving)."),
    },
    "urun": {
        "label": "Ürün tanıtımı",
        "short": "Ürün iş başında → özellikler → temiz final",
        "pace": 0.9, "dur_factor": 1.0, "hook": "quality",
        "transitions": ["cut", "dissolve", "zoomin", "slideup"],
        "guide": ("PRODUCT. Goal: desire + clarity. Hook: the product in action or its most satisfying moment "
                  "(reveal, unboxing peak, transformation, before → after). Structure: hook → context / problem "
                  "(optional) → reveal / unboxing → key features in close-up (one feature per shot) → product in use "
                  "→ result / benefit → clean centred hero shot of the product to end. Prefer clean, sharp, well-lit "
                  "close-ups; drop cluttered shots. Satisfying actions (pouring, clicking, opening) can get slow "
                  "motion. 'zoomin' or 'slideup' sparingly for reveals."),
    },
    "etkinlik": {
        "label": "Etkinlik (düğün, konser, parti, lansman)",
        "short": "Doruk anla açılır, duygusal kapanış",
        "pace": 0.9, "dur_factor": 1.0, "hook": "motion",
        "transitions": ["cut", "dissolve", "fadeblack", "fadewhite"],
        "guide": ("EVENT (wedding, concert, party, launch, festival). Goal: relive the emotion. Hook: the peak moment "
                  "(first dance, confetti, crowd jumping, cake, fireworks) or an emotional reaction. Structure: hook "
                  "→ setup / venue details (decoration, place) → people arriving, greetings, smiles → building energy "
                  "→ peak moment(s) → emotional calm ending (hug, sparklers, leaving, night view). Cuts get faster as "
                  "energy rises; emotional moments get longer. Slow motion for confetti, dancing, hugs, throws. "
                  "'fadewhite' can act like a camera flash at the peak; 'fadeblack' before the ending."),
    },
    "aksiyon": {
        "label": "Spor / aksiyon / araba",
        "short": "Çok hızlı kesimler, doruk anı ağır çekimde",
        "pace": 0.7, "dur_factor": 0.8, "hook": "motion",
        "transitions": ["cut", "zoomin", "slideleft", "smoothleft", "fadewhite"],
        "guide": ("SPORT / ACTION / CARS. Goal: adrenaline. Hook: the most extreme moment (jump, trick, speed, "
                  "impact). Structure: hook → preparation / gear-up (quick) → building runs → biggest action peak "
                  "(climax) in slow motion → final shot (celebration, rider looking at camera, car driving away). "
                  "Very fast cutting in energetic parts; cut exactly on the action. Slow motion on peaks when "
                  "min_speed allows. Whip transitions (slideleft/smoothleft/zoomin) are welcome when motion matches."),
    },
    "emlak": {
        "label": "Emlak / ev turu",
        "short": "Gerçek ev gezisi sırası, uzun sabit çekimler",
        "pace": 1.5, "dur_factor": 1.3, "hook": "quality",
        "transitions": ["cut", "dissolve", "fadeblack"],
        "guide": ("REAL ESTATE / HOME TOUR. Goal: help the viewer imagine living there. Hook: the most impressive "
                  "feature (view, terrace, pool, best-lit living room). Structure: hook → exterior / entrance → living "
                  "area → kitchen → bedrooms → bathrooms → special features (balcony, garden, view, amenities) → "
                  "closing wide / exterior or view. Follow a logical walk-through order like a real visit. Only "
                  "smooth, stable, well-lit shots — drop shaky ones. Longer shots, gentle dissolves or cuts, never "
                  "flashy effects. No slow motion; at most a gentle 1.5x speed-up of slow gimbal walks."),
    },
    "genel": {
        "label": "Genel / karışık",
        "short": "Karışık içerik için en güçlü hikâye",
        "pace": 1.0, "dur_factor": 1.0, "hook": "motion",
        "transitions": ALL_TRANSITIONS,
        "guide": ("GENERAL / MIXED content. Find the strongest visual story in the footage: striking hook, coherent "
                  "grouping of related shots, variety of shot sizes, satisfying ending."),
    },
}


def shot_range(platform: str, style: str) -> tuple[float, float, float]:
    a, b, c = PLATFORMS[platform]["shot"]
    k = STYLES[style]["pace"]
    return round(a * k, 1), round(b * k, 1), round(c * k, 1)


def default_duration(platform: str, style: str) -> float:
    d = PLATFORMS[platform]["dur"] * STYLES[style]["dur_factor"]
    return max(10, round(d / 5) * 5)
