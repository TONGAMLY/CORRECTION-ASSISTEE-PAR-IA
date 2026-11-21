"""Formules mathématiques : écriture linéaire NORMALISÉE, la même partout (lecture des copies, corrigés, correction).

Pourquoi : une copie de maths lue par l'OCR arrive sous des formes variées (LaTeX `\\frac{a}{b}`, exposants Unicode `x²`, « racine(3) »,
`√x`...) et le correcteur IA comparait alors des écritures différentes d'une même formule. Convention unique, citée dans les prompts :

    puissance  a^2   a^(n+1)      indice  u_n   u_(n+1)       fraction  a/b   (a+b)/(c+d)
    racine     sqrt(x)   root(3, x)       somme     sum(k=1..n) k^2      intégrale  int(0..1) x^2 dx
    limite     lim(x->0) sin(x)/x        produit   a*b          comparaison  <=  >=  !=  ~=       constantes  pi  inf

`normaliser(texte)` convertit de façon déterministe le LaTeX courant et les symboles Unicode vers cette écriture. Fonction pure, idempotente
(une formule déjà linéaire n'est pas modifiée), qui ne touche ni au code, ni aux chevrons < >, ni aux barres obliques inverses inconnues
(un `\\n` dans du code reste intact)."""
import re

REGLE_FORMULES = (
    "FORMULES : écris toute formule en texte linéaire normalisé, jamais en LaTeX ni avec une barre oblique inverse. Conventions : "
    "puissance a^2 ou a^(n+1) ; indice u_n ou u_(n+1) ; fraction a/b, avec parenthèses si le numérateur ou le dénominateur est composé, "
    "(a+b)/(c+d) ; racine sqrt(x) ou root(3, x) ; somme sum(k=1..n) k^2 ; intégrale int(0..1) x^2 dx ; limite lim(x->0) sin(x)/x ; "
    "produit a*b ; comparaisons <= >= != ; constantes pi et inf. "
)
# Consigne propre à la correction : comparer le sens, pas l'écriture
REGLE_COMPARAISON = (
    "Pour une formule ou un calcul, compare le SENS et non l'écriture : 2x+2 et 2(x+1), 1/2 et 0,5, x^2*x et x^3 sont équivalents. "
    "Refais toi-même le calcul avant de noter ; une erreur de signe, d'exposant, de dénominateur ou d'arrondi rend le résultat faux, "
    "même si la méthode est bonne (accorde alors seulement les points de méthode prévus au barème). "
)

_EXPOSANTS = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "ⁿ": "n",
              "⁺": "+", "⁻": "-"}
_INDICES = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9", "ₙ": "n",
            "₊": "+", "₋": "-"}
_SUP = re.compile("[" + "".join(_EXPOSANTS) + "]+")
_SUB = re.compile("[" + "".join(_INDICES) + "]+")
_SYMBOLES = {"×": "*", "·": "*", "⋅": "*", "÷": "/", "−": "-", "–": "-", "≤": "<=", "⩽": "<=", "≥": ">=", "⩾": ">=", "≠": "!=",
             "≈": "~=", "±": "+-", "π": "pi", "∞": "inf", "→": "->", "⟶": "->", "∑": "sum", "∫": "int", "∏": "prod", "∈": " in ",
             "∀": "pour tout ", "∃": "il existe ", "θ": "theta", "α": "alpha", "β": "beta", "λ": "lambda", "μ": "mu", "σ": "sigma",
             "Δ": "Delta", "ω": "omega", "φ": "phi"}
_COMMANDES = {"times": "*", "cdot": "*", "div": "/", "leq": "<=", "le": "<=", "geq": ">=", "ge": ">=", "neq": "!=", "ne": "!=",
              "approx": "~=", "pm": "+-", "pi": "pi", "infty": "inf", "to": "->", "rightarrow": "->", "longrightarrow": "->",
              "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "Delta": "Delta", "theta": "theta",
              "lambda": "lambda", "mu": "mu", "sigma": "sigma", "omega": "omega", "phi": "phi", "varphi": "phi", "epsilon": "epsilon",
              "varepsilon": "epsilon", "in": " in ", "forall": "pour tout ", "exists": "il existe ",
              "ln": "ln", "log": "log", "exp": "exp", "sin": "sin", "cos": "cos", "tan": "tan", "max": "max", "min": "min",
              "left": "", "right": "", "displaystyle": "", "dots": "...", "ldots": "...", "cdots": "..."}
_CMD = re.compile(r"\\(" + "|".join(sorted(_COMMANDES, key=len, reverse=True)) + r")(?![A-Za-z])")
_SIMPLE = re.compile(r"^(?:[A-Za-z0-9_.]+|(?:sqrt|sin|cos|tan|ln|log|exp|root)\([^()]*\))$")
_FRAC = re.compile(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}")
_RACINE_N = re.compile(r"\\sqrt\s*\[([^\]]*)\]\s*\{([^{}]*)\}")
_RACINE = re.compile(r"\\sqrt\s*\{([^{}]*)\}")
_LIMITE = re.compile(r"\\lim\s*_\s*\{([^{}]*)\}")
_BORNES = re.compile(r"\\(sum|int|prod)\s*(?:_\s*(?:\{([^{}]*)\}|(\w)))?\s*(?:\^\s*(?:\{([^{}]*)\}|(\w)))?")
_PUIS = re.compile(r"\^\s*\{([^{}]*)\}")
_IND = re.compile(r"_\s*\{([^{}]*)\}")


def _groupe(x):
    x = x.strip()
    return x if _SIMPLE.match(x) else f"({x})"


def _fraction(m):
    """a/b ; entre parenthèses si une lettre ou un chiffre suit (1/2x serait ambigu : on écrit (1/2)x)."""
    f = f"{_groupe(m.group(1))}/{_groupe(m.group(2))}"
    suite = m.string[m.end():m.end() + 1]
    return f"({f})" if suite.isalnum() else f


def _puissance(m):
    x = m.group(1).strip()
    return "^" + (x if re.fullmatch(r"\w+", x) else f"({x})")


def _indice(m):
    x = m.group(1).strip()
    return "_" + (x if re.fullmatch(r"\w+", x) else f"({x})")


def _bornes(m):
    nom, bas1, bas2, haut1, haut2 = m.groups()
    bas, haut = (bas1 or bas2 or "").strip(), (haut1 or haut2 or "").strip()
    if not bas and not haut:
        return nom
    return f"{nom}({bas}..{haut})"


def _sup(m):
    s = "".join(_EXPOSANTS[c] for c in m.group())
    return "^" + (s if re.fullmatch(r"\d+|n", s) else f"({s})")


def _sub(m):
    s = "".join(_INDICES[c] for c in m.group())
    return "_" + (s if re.fullmatch(r"\d+|n", s) else f"({s})")


def normaliser(texte):
    """Texte avec formules en écriture linéaire normalisée (voir l'en-tête du module). None -> ''."""
    if not texte:
        return ""
    t = str(texte)
    # délimiteurs LaTeX
    t = re.sub(r"\$\$|\\\(|\\\)|\\\[|\\\]", "", t)
    t = re.sub(r"(?<![\\\w])\$([^$\n]{1,200})\$", r"\1", t)
    # bornes d'abord (leurs accolades ne doivent pas être prises pour un exposant ou un indice), puis structures de l'intérieur vers l'extérieur
    t = _LIMITE.sub(lambda m: "lim(" + re.sub(r"\s*(?:\\to|\\rightarrow)\s*", "->", m.group(1)).strip() + ")", t)
    t = _BORNES.sub(_bornes, t)
    for _ in range(6):
        avant = t
        t = _PUIS.sub(_puissance, t)                       # a^{2} d'abord : sinon ses accolades empêchent de reconnaître \frac{a^{2}}{b}
        t = _IND.sub(_indice, t)
        t = _FRAC.sub(_fraction, t)
        t = _RACINE_N.sub(lambda m: f"root({m.group(1).strip()}, {m.group(2).strip()})", t)
        t = _RACINE.sub(lambda m: f"sqrt({m.group(1).strip()})", t)
        if t == avant:
            break
    t = _CMD.sub(lambda m: _COMMANDES[m.group(1)], t)
    # Unicode
    t = _SUP.sub(_sup, t)
    t = _SUB.sub(_sub, t)
    t = re.sub(r"√\s*\(", "sqrt(", t)
    t = re.sub(r"√\s*([A-Za-z0-9_.]+)", r"sqrt(\1)", t)
    t = t.replace("√", "sqrt")
    for k, v in _SYMBOLES.items():
        t = t.replace(k, v)
    # écriture française
    t = re.sub(r"\bracine\s*\(", "sqrt(", t, flags=re.IGNORECASE)
    t = re.sub(r"\bracine carrée\s+de\s+([A-Za-z0-9_.]+)", r"sqrt(\1)", t, flags=re.IGNORECASE)
    return t
