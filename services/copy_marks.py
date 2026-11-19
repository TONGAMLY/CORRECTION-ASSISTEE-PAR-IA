"""Repères écrits par l'étudiant (« Exercice 2 », « 3) »…) : découpage des blocs et rattachement avant le recours à l'IA. Fonctions pures."""
import re


# ---------------------------------------------------------------- repères écrits par l'étudiant (avant l'IA)

_EX_START = re.compile(r"^\s*(?:exercice|exercise|exo|probl[èe]me|partie|part|section)\s*(?:n\s*[°º]\s*)?(\d{1,2}|[IVX]{1,4}|[A-Za-z])\b", re.I)
_Q_START = re.compile(r"^\s*(?:(?:question|q)\s*\.?\s*°?\s*(\d{1,2}(?:\s*[.\-]\s*\d{1,2})?)\b|(\d{1,2}(?:\s*\.\s*\d{1,2})?)\s*[\.\)])", re.I)
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def _ex_label(s):
    s = s.upper()
    return int(s) if s.isdigit() else _ROMAN.get(s) or (ord(s) - 64 if len(s) == 1 and s.isalpha() else None)


def split_blocks(blocks):
    """Un bloc qui contient plusieurs réponses (« 2) … » puis « 3) … » sur des lignes différentes) est coupé à chaque repère ;
    la zone est partagée en hauteur au prorata du texte."""
    out = []
    for b in blocks:
        lines = b["texte"].split("\n")
        cuts = [0] + [i for i, l in enumerate(lines) if i and (_EX_START.match(l) or _Q_START.match(l))]
        if len(cuts) == 1:
            out.append(b)
            continue
        parts = [("\n".join(lines[a:z]).strip(), a, z) for a, z in zip(cuts, cuts[1:] + [len(lines)])]
        parts = [p for p in parts if p[0]]
        total, done = sum(len(p[0]) for p in parts) or 1, 0
        z = b.get("zone")
        for txt, _, _ in parts:
            nb = dict(b, texte=txt)
            if z:
                y0 = z[1] + z[3] * done / total
                done += len(txt)
                nb["zone"] = (z[0], int(y0), z[2], max(1, int(z[1] + z[3] * done / total - y0)))
            out.append(nb)
    return out


def marker_assignment(questions, blocks):
    """Rattachement par les numéros que l'étudiant a écrits (« Exercice 2 », « 3) »…) : {id_question: [blocs]}.
    Un bloc sans numéro prolonge la question en cours. Un numéro déjà vu dans l'exercice (ou inconnu) est laissé à l'IA."""
    ids = {}
    for it in questions:
        qid, ref, ex_n = it[0], it[2] if len(it) > 2 else None, it[3] if len(it) > 3 else None
        ids[(ex_n, str(ref if ref is not None else qid).strip(" .").lower())] = qid
    single = {k[0] for k in ids} <= {None}
    cur_ex, cur_q, seen, out = None, None, set(), {}
    for i, b in enumerate(blocks):
        t = b["texte"]
        m = _EX_START.match(t)
        if m:
            lab = _ex_label(m.group(1))
            if lab is not None and any(k[0] == lab for k in ids):
                cur_ex = lab
            cur_q = None
            rest = t[m.end():]
            if not _Q_START.match(rest.lstrip(" :.-–—)")):
                continue
        q = _Q_START.match(t)
        if q:
            raw = re.sub(r"\s+", "", (q.group(1) or q.group(2))).replace("-", ".")
            key = (None if single else cur_ex, raw.lower())
            if key in ids and key not in seen:
                seen.add(key)
                cur_q = ids[key]
            else:
                cur_q = None                         # numéro inconnu ou déjà pris : on ne devine pas
                continue
        if cur_q is not None:
            out.setdefault(cur_q, []).append(i)
    return out


def merge_assignment(by_ai, by_marks, nb_blocks, expected):
    """Prudent : ce que l'IA a rattaché est conservé tel quel. Les numéros écrits par l'étudiant ne servent qu'à compléter
    les questions restées SANS réponse, avec des blocs que l'IA n'a donnés à personne."""
    used = {i for v in by_ai.values() for i in v}
    final = {}
    for qid in expected:
        if by_ai.get(qid):
            final[qid] = sorted(by_ai[qid])
        else:
            free = [i for i in by_marks.get(qid, []) if i not in used]
            final[qid] = free
            used.update(free)
    return final
