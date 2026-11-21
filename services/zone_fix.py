"""Recalage des zones de réponse sur l'encre réellement présente sur la page (Pillow seul, fonctions pures).

Les boîtes données par le modèle de vision sont approximatives : décalées, trop larges ou trop petites. On les « aimante » sur
le texte écrit ; si une boîte tombe sur du blanc (coordonnées fausses), on la retrouve d'après les lignes d'écriture de la page.
Zone = (x, y, largeur, hauteur) en millièmes de la page, comme partout dans l'application."""
from PIL import Image, ImageOps, ImageStat

PAD_X, PAD_Y = 8, 6                 # marge ajoutée autour de l'encre (‰)
EXPAND_Y, EXPAND_X = 14, 20         # tolérance de recherche autour de la boîte annoncée (‰)
ROW_MIN = 0.004                     # part minimale d'encre sur une ligne de pixels pour la compter
MARGIN_L, MARGIN_R = 60, 985        # colonnes utiles (‰) : on ignore la marge et le bord de la feuille


def ink_mask(img, maxw=500):
    """Image binaire (255 = encre) réduite à maxw pixels de large. Seuil adapté à la page (feuille claire, trait foncé)."""
    g = ImageOps.grayscale(ImageOps.exif_transpose(img))
    if g.width > maxw:
        g = g.resize((maxw, max(1, round(g.height * maxw / g.width))), Image.BILINEAR)
    st = ImageStat.Stat(g)
    thr = max(80, min(150, st.mean[0] - 1.2 * st.stddev[0]))
    return g.point(lambda v: 255 if v < thr else 0)


def _profile(mask, x0, y0, x1, y1, axis):
    """Part d'encre par ligne (axis='y') ou par colonne (axis='x') dans la fenêtre (en ‰)."""
    w, h = mask.size
    box = (max(0, int(x0 * w / 1000)), max(0, int(y0 * h / 1000)), min(w, max(int(x0 * w / 1000) + 1, int(x1 * w / 1000))),
           min(h, max(int(y0 * h / 1000) + 1, int(y1 * h / 1000))))
    c = mask.crop(box)
    if c.width < 1 or c.height < 1:
        return [], box
    r = c.resize((1, c.height), Image.BOX) if axis == "y" else c.resize((c.width, 1), Image.BOX)
    return [v / 255 for v in getattr(r, "get_flattened_data", r.getdata)()], box


def _extent(vals, lo, thr):
    idx = [i for i, v in enumerate(vals) if v > thr]
    return (idx[0], idx[-1]) if idx else None


def ink_share(mask, zone):
    """Part des lignes de la zone qui contiennent de l'encre (0 à 1)."""
    x, y, w, h = zone
    rows, _ = _profile(mask, x, y, x + w, y + h, "y")
    return sum(1 for v in rows if v > ROW_MIN) / len(rows) if rows else 0.0


def snap(mask, zone):
    """Boîte resserrée sur l'encre trouvée dans la zone (légèrement élargie), ou None s'il n'y a pas d'encre."""
    x, y, w, h = zone
    x0, y0 = max(MARGIN_L - 30, x - EXPAND_X), max(0, y - EXPAND_Y)
    x1, y1 = min(1000, x + w + EXPAND_X), min(1000, y + h + EXPAND_Y)
    rows, box = _profile(mask, x0, y0, x1, y1, "y")
    ry = _extent(rows, 0, ROW_MIN)
    if ry is None:
        return None
    ph = box[3] - box[1]
    ya, yb = y0 + (y1 - y0) * ry[0] / ph, y0 + (y1 - y0) * (ry[1] + 1) / ph
    cols, box2 = _profile(mask, x0, ya, x1, yb, "x")
    rx = _extent(cols, 0, 0.004)
    if rx is None:
        return None
    pw = box2[2] - box2[0]
    xa, xb = x0 + (x1 - x0) * rx[0] / pw, x0 + (x1 - x0) * (rx[1] + 1) / pw
    xa, xb, ya, yb = max(0, xa - PAD_X), min(1000, xb + PAD_X), max(0, ya - PAD_Y), min(1000, yb + PAD_Y)
    return int(xa), int(ya), max(1, int(xb - xa)), max(1, int(yb - ya))


def text_bands(mask):
    """Lignes d'écriture de la page : [(y_haut, y_bas)] en ‰ (en ignorant les marges)."""
    rows, box = _profile(mask, MARGIN_L, 0, MARGIN_R, 1000, "y")
    n = len(rows)
    if not n:
        return []
    on = [v > ROW_MIN * 1.5 for v in rows]
    bands, start, gap = [], None, 0
    maxgap = max(1, round(n * 0.006))
    for i, f in enumerate(on + [False] * (maxgap + 1)):
        if f:
            if start is None:
                start = i
            gap, last = 0, i
        elif start is not None:
            gap += 1
            if gap > maxgap:
                bands.append((start * 1000 / n, (last + 1) * 1000 / n))
                start = None
    return [b for b in bands if b[1] - b[0] >= 6]


def _lines_zone(mask, y0, y1):
    cols, box = _profile(mask, MARGIN_L, y0, MARGIN_R, y1, "x")
    rx = _extent(cols, 0, 0.004)
    if rx is None:
        return None
    pw = box[2] - box[0]
    xa, xb = MARGIN_L + (MARGIN_R - MARGIN_L) * rx[0] / pw, MARGIN_L + (MARGIN_R - MARGIN_L) * (rx[1] + 1) / pw
    xa, xb, ya, yb = max(0, xa - PAD_X), min(1000, xb + PAD_X), max(0, y0 - PAD_Y), min(1000, y1 + PAD_Y)
    return int(xa), int(ya), max(1, int(xb - xa)), max(1, int(yb - ya))


def refine_blocks(blocks, images):
    """blocks : [{"page","texte","zone"}] dans l'ordre de lecture ; images : pages (PIL). Recale chaque zone (en place).
    Zone absente ou posée sur du blanc : retrouvée d'après les lignes d'écriture situées entre les blocs voisins sûrs."""
    masks = {}
    for p in sorted({b["page"] for b in blocks}):
        if 1 <= p <= len(images):
            masks[p] = ink_mask(images[p - 1])
    for p, m in masks.items():
        mine = [b for b in blocks if b["page"] == p]
        bad = []
        for b in mine:
            z = b.get("zone")
            s = snap(m, z) if z and ink_share(m, z) >= 0.3 else None
            if s:
                b["zone"] = s
            else:
                bad.append(b)
        if not bad:
            continue
        bands = text_bands(m)
        k = 0
        while k < len(mine):
            if mine[k] not in bad:
                k += 1
                continue
            j = k
            while j < len(mine) and mine[j] in bad:
                j += 1
            run = mine[k:j]                                              # blocs consécutifs sans zone fiable
            top = mine[k - 1]["zone"][1] + mine[k - 1]["zone"][3] if k > 0 else 0
            bottom = mine[j]["zone"][1] if j < len(mine) else 1000
            free = [b for b in bands if b[0] >= top - 4 and b[1] <= bottom + 4]
            if free:
                total = sum(len(b["texte"]) for b in run) or 1
                done, cum = 0, 0
                for b in run:
                    cum += len(b["texte"])
                    upto = max(done + 1, round(cum / total * len(free))) if b is not run[-1] else len(free)
                    part = free[done:min(len(free), upto)]
                    done = min(len(free), upto)
                    if part:
                        b["zone"] = _lines_zone(m, part[0][0], part[-1][1])
            k = j
    return blocks


def refine_zone(img, zone):
    """Recale une zone unique (réponse déjà assemblée, ou moteur sans blocs). Garde la zone d'origine si rien à resserrer."""
    if not zone:
        return zone
    m = ink_mask(img)
    return (snap(m, zone) if ink_share(m, zone) >= 0.3 else None) or zone


# ───────────── Contrôles de plausibilité et recalage de l'ensemble des réponses d'une copie ─────────────
H_MAX = 750                      # une réponse haute de plus de 75 % de la page est presque sûrement une zone fausse
H_MIN, W_MIN = 8, 40             # zone plus petite : bruit, pas une réponse (‰)


def borner(zone):
    """Zone ramenée dans la page (0..1000 ‰) ; None si elle est inexploitable (absente, non numérique, dégénérée)."""
    try:
        x, y, w, h = (float(v) for v in zone)
    except (TypeError, ValueError):
        return None
    x0, y0, x1, y1 = max(0.0, x), max(0.0, y), min(1000.0, x + w), min(1000.0, y + h)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    return int(x0), int(y0), max(1, int(x1 - x0)), max(1, int(y1 - y0))


def plausible(zone):
    z = borner(zone)
    return z is not None and z[3] <= H_MAX and z[3] >= H_MIN and z[2] >= W_MIN


def degager_chevauchements(reponses):
    """Deux réponses d'une même page ne se recouvrent pas verticalement : la zone du haut s'arrête où celle du bas commence.
    reponses : dict/liste de {"page","zone"} (modifiées en place). Sans effet si les zones se côtoient normalement."""
    items = list(reponses.values()) if isinstance(reponses, dict) else list(reponses)
    for p in {r.get("page") for r in items}:
        zs = sorted((r for r in items if r.get("page") == p and r.get("zone")), key=lambda r: (r["zone"][1], r["zone"][0]))
        for a, b in zip(zs, zs[1:]):
            xa, ya, wa, ha = a["zone"]
            xb, yb = b["zone"][0], b["zone"][1]
            chevauche_x = xa < xb + b["zone"][2] and xb < xa + wa
            if chevauche_x and ya + ha > yb + 2 and yb - ya >= H_MIN:
                a["zone"] = (xa, ya, wa, max(1, yb - ya))
    return reponses


def refine_answers(found, images):
    """found : {numero: {"page","texte","zone"}} (chemin Gemini, une boîte par réponse) ; images : pages (PIL).
    1. zone aberrante (hors page, trop grande, minuscule) -> écartée ; 2. recalage sur l'encre ; 3. zone posée sur du blanc ou écartée
    -> retrouvée d'après les lignes d'écriture situées entre les réponses voisines ; 4. chevauchements levés. Modifie `found` en place."""
    blocs = [found[n] for n in sorted(found)]
    for b in blocs:
        z = b.get("zone")
        b["zone"] = borner(z) if plausible(z) else None
        if b.get("page") is None or not (1 <= b["page"] <= len(images)):
            b["zone"] = None
    sur_page = [b for b in blocs if b.get("page") and 1 <= b["page"] <= len(images)]
    if sur_page:
        refine_blocks(sur_page, images)
    for b in blocs:
        if b.get("zone") and not plausible(b["zone"]):
            b["zone"] = None
    degager_chevauchements(blocs)
    return found
