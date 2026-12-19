"""Interface translation, checked in the source code (no Qt needed):
- every French-looking text is passed to tr() / tr_n(), unless its line says "# i18n: no";
- tr() and tr_n() get plain literals, each with an English entry in lang_en.CATALOG that has
  the same {placeholders};
- tr() picks the language and fills templates; tr_n() picks the plural form.
Run: python3 tests/test_i18n.py [module.py …]   (default: every module)"""
import ast, glob, os, re, string, sys
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)
os.environ["KESTREL_LANG"] = "en"
from kestrel import i18n
from kestrel.lang_en import CATALOG

ACCENTS = re.compile(r"[àâçéèêëîïôûùüÿœÀÂÇÉÈÊÎÔÛ…«»]")
FR_WORDS = set("le la les de des du un une et à en pour avec sans dans sur est sont ne pas plus ou au aux ce "
               "cette ces votre vos vous il elle on par qui que se sa son ses leur été être fichier fichiers "
               "dossier dossiers nom taille ouvrir fermer copier coller couper supprimer renommer annuler "
               "afficher masquer nouveau nouvelle onglet fenêtre aperçu propriétés corbeille aucun aucune "
               "erreur chemin droits contenu lignes liste arbre détails dimensions pages média vidéo titre "
               "durée débit inode type".split())
# texts given to these calls are keys, paths, formats or code, not interface text
NOT_UI_CALLS = {"setObjectName", "value", "setValue", "setProperty", "property", "startswith", "endswith",
                "which", "getattr", "hasattr", "setattr", "get", "pop", "beginGroup", "QColor", "Signal",
                "QKeySequence", "join", "split", "replace", "find", "strftime", "encode", "decode", "open",
                "setdefault", "fromString", "toString", "mimeTypeForName", "setData", "data", "hasFormat",
                "rstrip", "lstrip", "strip", "isinstance", "compile", "sub", "match", "search", "fullmatch",
                "ui_icon", "color_icon", "svg_path", "icon_for", "tr", "tr_n", "print"}

def looks_french(s):
    if not s or len(s.strip()) < 2:
        return False
    if ACCENTS.search(s):
        return True
    if re.search(r"[<>{};=\\]|/\w|^[\w.+-]+$", s):   # markup, code, paths, identifiers
        return False
    words = re.findall(r"[A-Za-zÀ-ÿ']+", s.lower())
    return any(w in FR_WORDS for w in words) or bool(re.fullmatch(r"[A-Z][a-z]+( [a-z]+)+", s))

def fields(s):
    return sorted({f for _, f, _, _ in string.Formatter().parse(s) if f is not None})

fails = []
def fail(msg):
    fails.append(msg); print("FAIL", msg)

files = sys.argv[1:] or [os.path.basename(f) for f in sorted(glob.glob(os.path.join(SRC, "kestrel", "*.py")))]
skip = {"i18n.py", "lang_en.py"}
used = set()
for name in files:
    if name in skip:
        continue
    path = os.path.join(SRC, "kestrel", name)
    src = open(path, encoding="utf-8").read()
    lines = src.splitlines()
    tree = ast.parse(src)
    parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
    docs = {n.body[0].value for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    def marked(node):
        return any("i18n: no" in lines[i - 1] for i in range(node.lineno, (node.end_lineno or node.lineno) + 1))
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("tr", "tr_n"):
            texts = n.args[:1] if n.func.id == "tr" else n.args[1:3]
            for a in texts:
                if not (isinstance(a, ast.Constant) and isinstance(a.value, str)):
                    fail(f"{name}:{n.lineno}: {n.func.id}() needs a plain text, not {ast.unparse(a)[:60]}")
                    continue
                used.add(a.value)
                if a.value not in CATALOG:
                    fail(f"{name}:{n.lineno}: no English text for {a.value!r}")
                elif fields(a.value) != fields(CATALOG[a.value]):
                    fail(f"{name}:{n.lineno}: placeholders differ: {a.value!r} / {CATALOG[a.value]!r}")
            continue
        if isinstance(n, ast.JoinedStr):
            if isinstance(parents.get(n), ast.JoinedStr):
                continue
            text = "".join(v.value if isinstance(v, ast.Constant) else "x" for v in n.values)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n not in docs \
                and not isinstance(parents.get(n), ast.JoinedStr):
            text = n.value
        else:
            continue
        p = parents.get(n)
        if isinstance(p, ast.Call):
            f = p.func
            fname = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if fname in NOT_UI_CALLS:
                continue
        if isinstance(p, (ast.Subscript, ast.Compare)) or (isinstance(p, ast.Dict) and n in p.keys):
            continue
        if looks_french(text) and not marked(n):
            fail(f"{name}:{n.lineno}: French text not translated: {text[:70]!r}")

if not sys.argv[1:]:
    for k, v in CATALOG.items():
        if fields(k) != fields(v):
            fail(f"catalog: placeholders differ: {k!r} / {v!r}")
    unused = sorted(set(CATALOG) - used)
    if unused:
        print(f"--   {len(unused)} English texts no longer used, e.g. {unused[:3]}")
# the functions themselves
assert i18n.LANG == "en"
if "Copier" in CATALOG:
    assert i18n.tr("Copier") == CATALOG["Copier"]
assert i18n.tr("pas dans le catalogue {x}", x=1) == "pas dans le catalogue 1"
i18n.LANG = "fr"; assert i18n.tr_n(0, "{n} a", "{n} b") in ("{n} a".format(n=0), CATALOG.get("{n} a", "").format(n=0))
i18n.LANG = "en"
if fails:
    print(f"{len(fails)} échec(s)"); sys.exit(1)
print("TOUS LES TESTS OK")
