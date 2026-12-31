#!/usr/bin/env python3
"""Lokales CLI-Skript zur Vorbereitung und Speicherung arabischer Lesetexte.

Verwendung:
  python konvertieren.py prep --text "ذَهَبَ أَحْمَدُ إِلَى الْمَقْهَى."
  python konvertieren.py prep --file roh.txt --out prompt.txt
  python konvertieren.py prep --url "https://example.org/artikel" --clipboard
  python konvertieren.py save --file antwort.txt --build
"""

from __future__ import annotations

import argparse
import html
from html.parser import HTMLParser
import pathlib
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
TEXTE_DIR = HERE / "texte"
NIVEAUS = ("A1+", "A2-", "A2", "B1-")

# Arabische Diakritika (Harakat, Sukun, Shadda, Tanwin, Koranzeichen)
_ARABIC_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u06d6-\u06ed]")
_TATWEEL_RE = re.compile(r"\u0640+")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\ufeff]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SENTENCE_SPLIT_RE = re.compile(r"([.!؟?]+[»\"'\)\]]*)(?=\s|$)")
_PUNCT_STRIP = ".,!؟?،؛:\"'«»()[]{}…-–—/*\\|"
_HAS_WORD_CHAR_RE = re.compile(r"[\w\u0600-\u06ff]", re.UNICODE)


class _HTMLTextExtractor(HTMLParser):
    """Extrahiert bereinigten Fließtext aus HTML ohne externe Bibliotheken."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "head", "svg", "template"})
    _BLOCK_TAGS = frozenset(
        {
            "p",
            "div",
            "br",
            "li",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "tr",
            "blockquote",
            "article",
            "section",
            "hr",
        }
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        return "".join(self._chunks)


def extrahiere_html_text(raw_html: str) -> str:
    """Wandelt HTML-Quelltext in reinen Text um."""
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


def lade_url(url: str, timeout: int = 15) -> str:
    """Lädt eine URL mit urllib und extrahiert den Text aus HTML."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; ArabischLesenKonverter/1.0)"
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        raw_bytes = resp.read()
    try:
        raw_html = raw_bytes.decode(charset, errors="replace")
    except LookupError:
        raw_html = raw_bytes.decode("utf-8", errors="replace")
    return extrahiere_html_text(raw_html)


def bereinige_text(text: str) -> str:
    """Bereinigt Whitespace, HTML-Reste, Tatweel und unsichtbare Steuerzeichen."""
    text = html.unescape(text)
    if "<" in text and ">" in text:
        text = _HTML_TAG_RE.sub(" ", text)
    text = _TATWEEL_RE.sub("", text)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    zeilen = [re.sub(r"[ \t\u00a0]+", " ", z).strip() for z in text.split("\n")]
    bereinigt = "\n".join(zeilen)
    bereinigt = re.sub(r"\n{3,}", "\n\n", bereinigt)
    return bereinigt.strip()


def segmentiere_saetze(text: str) -> list[list[str]]:
    """Segmentiert bereinigten Text in Sätze und Wort-Tokens (Satzzeichen bleiben am Wort)."""
    saetze: list[list[str]] = []
    for absatz in text.split("\n"):
        absatz = absatz.strip()
        if not absatz:
            continue
        teile = _SENTENCE_SPLIT_RE.split(absatz)
        i = 0
        while i < len(teile):
            roh_satz = teile[i].strip()
            satzzeichen = teile[i + 1].strip() if i + 1 < len(teile) else ""
            i += 2
            komplett = f"{roh_satz}{satzzeichen}".strip() if roh_satz else ""
            if not komplett:
                continue
            woerter = [
                tok for tok in komplett.split() if _HAS_WORD_CHAR_RE.search(tok)
            ]
            if woerter:
                saetze.append(woerter)
    return saetze


def normalisiere_wort(wort: str) -> str:
    """Entfernt Rand-Satzzeichen, Tatweel und Vokalzeichen für den Glossar-Abgleich."""
    w = wort.strip(_PUNCT_STRIP + " \t\n\r")
    w = _TATWEEL_RE.sub("", w)
    w = _ARABIC_DIACRITICS_RE.sub("", w)
    return w


def _normalisiere_alef(norm: str) -> str:
    """Ersetzt Hamza-Alef-Varianten für toleranteren Fallback-Abgleich."""
    return re.sub(r"[أإآٱ]", "ا", norm)


def lade_glossar(
    texte_dir: pathlib.Path = TEXTE_DIR,
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Liest alle texte/**/*.txt ein und baut ein lokales Wort-Glossar.

    Bei mehrfachem Vorkommen gewinnt der zuletzt gelesene Eintrag.
    """
    exakt: dict[str, tuple[str, str]] = {}
    alef_fallback: dict[str, tuple[str, str]] = {}
    if not texte_dir.exists():
        return exakt, alef_fallback

    for pfad in sorted(texte_dir.rglob("*.txt")):
        rel = pfad.relative_to(texte_dir)
        if any(part.startswith("_") for part in rel.parts):
            continue
        try:
            inhalt = pfad.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for zeile in inhalt.splitlines():
            s = zeile.strip()
            if (
                not s
                or s.startswith(("//", "##", "Quelle:", "Serie:", "Kapitel:", "="))
                or "||" in s
                or "|" not in s
            ):
                continue
            teile = [t.strip() for t in s.split("|")]
            if len(teile) < 2 or not teile[0] or not teile[1]:
                continue
            if teile[1].upper() == "TODO":
                continue
            norm = normalisiere_wort(teile[0])
            if not norm:
                continue
            grundform = teile[2] if len(teile) > 2 else ""
            eintrag = (teile[1], grundform)
            exakt[norm] = eintrag
            alef_fallback[_normalisiere_alef(norm)] = eintrag

    return exakt, alef_fallback


def schlage_wort_nach(
    wort: str,
    glossar: dict[str, tuple[str, str]],
    alef_fallback: dict[str, tuple[str, str]],
) -> tuple[str, str] | None:
    """Sucht ein Wort im Glossar (zuerst exakt ohne Harakat, dann Alef-tolerant)."""
    norm = normalisiere_wort(wort)
    if not norm:
        return None
    if norm in glossar:
        return glossar[norm]
    return alef_fallback.get(_normalisiere_alef(norm))


def baue_geruest(
    saetze: list[list[str]],
    glossar: dict[str, tuple[str, str]],
    alef_fallback: dict[str, tuple[str, str]],
    *,
    titel_ar: str = "TODO",
    titel_de: str = "TODO",
    niveau: str = "A2",
    kategorie: str = "Alltag",
    quelle: str = "Eigener Text",
) -> str:
    """Erzeugt das Vorlagen-Gerüst im Format von bauen.py."""
    zeilen = [f"## {titel_ar} | {titel_de} | {niveau} | {kategorie}"]
    if quelle:
        zeilen.append(f"Quelle: {quelle}")
    zeilen.append("")

    for satz in saetze:
        for wort in satz:
            treffer = schlage_wort_nach(wort, glossar, alef_fallback)
            if treffer:
                bedeutung, grundform = treffer
                if grundform:
                    zeilen.append(f"{wort} | {bedeutung} | {grundform}")
                else:
                    zeilen.append(f"{wort} | {bedeutung}")
            else:
                zeilen.append(f"{wort} | TODO")
        zeilen.append("= TODO")
        zeilen.append("")

    return "\n".join(zeilen).rstrip() + "\n"


def baue_prompt(geruest: str) -> str:
    """Verpackt das Vorlagen-Gerüst in einen fertigen Chat-Prompt für ein LLM."""
    anweisung = (
        "Bitte vervollständige das folgende Lesetext-Gerüst für die App „Arabisch lesen“.\n\n"
        "Regeln:\n"
        "1. Kopfzeile prüfen und ggf. TODO ersetzen: "
        "## Titel arabisch | Titel deutsch | Niveau (A1+, A2-, A2 oder B1-) | Kategorie\n"
        "2. Alle arabischen Wörter vollständig mit Harakat (Vokalzeichen) vokalisieren. "
        "Satzzeichen direkt am Wort belassen.\n"
        "3. Jedes `TODO` bei der Wortbedeutung durch die passende deutsche Bedeutung im Kontext ersetzen "
        "(bereits vorausgefüllte Bedeutungen prüfen und bei Bedarf kontextuell anpassen).\n"
        "4. Die 3. Spalte `| Grundform` (ohne Vokalzeichen!) nur angeben, wenn die Grundform vom Wort abweicht.\n"
        "5. Jede `= TODO`-Zeile durch die natürliche deutsche Satzübersetzung ersetzen.\n"
        "6. Leerzeilen zwischen den Sätzen beibehalten.\n"
        "7. Gib ausschließlich den fertigen Text im exakt gleichen Format zurück (ohne Erklärungen).\n\n"
        "--- VORLAGE ---\n"
    )
    return anweisung + geruest


def kopiere_in_zwischenablage(text: str) -> None:
    """Kopiert Text plattformabhängig in die System-Zwischenablage."""
    if sys.platform.startswith("win"):
        cmd = ["clip"]
        enc = "utf-16-le"
        payload = text.encode(enc)
    elif sys.platform == "darwin":
        cmd = ["pbcopy"]
        payload = text.encode("utf-8")
    else:
        for tool in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
            if shutil.which(tool[0]):
                cmd = tool
                break
        else:
            raise RuntimeError("Kein Zwischenablage-Tool (clip/pbcopy/xclip/xsel) gefunden.")
        payload = text.encode("utf-8")

    proc = subprocess.run(cmd, input=payload, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Zwischenablage-Befehl {cmd[0]} fehlgeschlagen (Code {proc.returncode}).")


def bereinige_antwort(text: str) -> str:
    """Entfernt optionale Markdown-Codeblock-Marker (```) und normalisiert Zeilenenden."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    zeilen = text.split("\n")
    if zeilen and zeilen[0].strip().startswith("```"):
        zeilen = zeilen[1:]
        if zeilen and zeilen[-1].strip() == "```":
            zeilen = zeilen[:-1]
    return "\n".join(zeilen).strip() + "\n"


def pruefe_format(text: str, rel: str = "<eingabe>") -> list[tuple[int, str]]:
    """Prüft das Format analog zu bauen.py und meldet zusätzlich offene TODOs."""
    warnungen: list[tuple[int, str]] = []
    try:
        import bauen  # type: ignore

        warnungen.extend(bauen.pruefen(rel, text, {}, {}))
    except ImportError:
        warnungen.extend(_pruefe_format_eigen(text))

    for nr, zeile in enumerate(text.splitlines(), 1):
        s = zeile.strip()
        if not s or s.startswith("//"):
            continue
        if s.startswith("##") and "TODO" in s:
            warnungen.append((nr, "Kopfzeile enthält noch TODO"))
        elif s.startswith("=") and s[1:].strip().upper() == "TODO":
            warnungen.append((nr, "Satzübersetzung ist noch TODO"))
        elif "|" in s and "||" not in s:
            teile = [t.strip() for t in s.split("|")]
            if len(teile) >= 2 and teile[1].upper() == "TODO":
                warnungen.append((nr, f"Wort {teile[0]!r} hat noch TODO als Bedeutung"))
    return warnungen


def _pruefe_format_eigen(text: str) -> list[tuple[int, str]]:
    """Fallback-Prüfung, falls bauen.py nicht importiert werden kann."""
    w: list[tuple[int, str]] = []
    offen = 0
    kopf = False
    zeilen = text.split("\n")
    for n, z in enumerate(zeilen, 1):
        s = z.strip()
        if s.startswith("//"):
            continue
        if not s:
            if offen:
                w.append((n, "Satz ohne Übersetzung (= Zeile)"))
                offen = 0
            continue
        if s.startswith("##"):
            if offen:
                w.append((n, "Satz ohne Übersetzung (= Zeile)"))
                offen = 0
            f = [x.strip() for x in s[2:].split("|")]
            kopf = True
            if len(f) < 4:
                w.append((n, "Kopfzeile braucht 4 Felder: Titel arabisch | Titel deutsch | Niveau | Kategorie"))
            elif f[2] not in NIVEAUS:
                w.append((n, f"Niveau {f[2]!r} unbekannt"))
            continue
        if not kopf:
            w.append((n, "Text beginnt ohne Kopfzeile ##"))
            kopf = True
        if s.startswith(("Quelle:", "Serie:", "Kapitel:")):
            continue
        if s.startswith("="):
            if not offen:
                w.append((n, "Übersetzung ohne Wörter davor"))
            offen = 0
            continue
        if "||" in s:
            offen = 0
            continue
        if "|" in s:
            p = [x.strip() for x in s.split("|")]
            if not p[1]:
                w.append((n, "Wort ohne Bedeutung"))
            offen += 1
    if offen:
        w.append((len(zeilen), "Satz ohne Übersetzung (= Zeile)"))
    if not kopf:
        w.append((1, "Kopfzeile ## fehlt"))
    return w


def slugify(wert: str, fallback: str = "text") -> str:
    """Erzeugt einen sauberen Dateinamen-Slug (mit deutscher Umlaut-Umschrift)."""
    s = wert.strip().lower()
    for alt, neu in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(alt, neu)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or fallback


def extrahiere_kopfdaten(text: str) -> tuple[str, str, str, str]:
    """Liest (titel_ar, titel_de, niveau, kategorie) aus der ersten ##-Zeile."""
    for zeile in text.splitlines():
        s = zeile.strip()
        if s.startswith("##"):
            felder = [x.strip() for x in s[2:].split("|")]
            if len(felder) >= 4:
                return felder[0], felder[1], felder[2], felder[3]
            raise ValueError("Kopfzeile ## hat weniger als 4 Felder.")
    raise ValueError("Keine Kopfzeile ## gefunden.")


def speichere_text(
    text: str,
    texte_dir: pathlib.Path = TEXTE_DIR,
    *,
    slug: str | None = None,
    kategorie: str | None = None,
    force: bool = False,
) -> pathlib.Path:
    """Speichert einen geprüften Text unter texte/<kategorie>/<slug>.txt."""
    titel_ar, titel_de, _, kat_header = extrahiere_kopfdaten(text)
    kat_slug = slugify(kategorie or kat_header, fallback="allgemein")
    datei_slug = slugify(slug or titel_de or titel_ar, fallback="text")
    ziel = texte_dir / kat_slug / f"{datei_slug}.txt"
    if ziel.exists() and not force:
        raise FileExistsError(f"Zieldatei existiert bereits: {ziel} (nutze --force zum Überschreiben)")
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(text, encoding="utf-8")
    return ziel


def _lade_eingabetext(args: argparse.Namespace) -> tuple[str, str]:
    """Lädt Rohtext aus --text, --file oder --url und liefert (text, quelle)."""
    if args.text is not None:
        return args.text, args.quelle or "Eigener Text"
    if args.file is not None:
        pfad = pathlib.Path(args.file)
        return pfad.read_text(encoding="utf-8-sig"), args.quelle or pfad.name
    if args.url is not None:
        return lade_url(args.url), args.quelle or args.url
    raise ValueError("Bitte --text, --file oder --url angeben.")


def _cmd_prep(args: argparse.Namespace) -> int:
    roh, default_quelle = _lade_eingabetext(args)
    bereinigt = bereinige_text(roh)
    saetze = segmentiere_saetze(bereinigt)
    if not saetze:
        print("Fehler: Keine Sätze im Eingabetext erkannt.", file=sys.stderr)
        return 1

    glossar, alef_fallback = lade_glossar(pathlib.Path(args.texte_dir))
    geruest = baue_geruest(
        saetze,
        glossar,
        alef_fallback,
        titel_ar=args.title_ar,
        titel_de=args.title_de,
        niveau=args.niveau,
        kategorie=args.kategorie,
        quelle=default_quelle,
    )

    if args.skeleton_out:
        pathlib.Path(args.skeleton_out).write_text(geruest, encoding="utf-8")

    ausgabe = geruest if args.skeleton_only else baue_prompt(geruest)
    if args.out:
        pathlib.Path(args.out).write_text(ausgabe, encoding="utf-8")
        print(f"Ausgabe geschrieben nach: {args.out}")
    else:
        print(ausgabe, end="" if ausgabe.endswith("\n") else "\n")

    if args.clipboard:
        kopiere_in_zwischenablage(ausgabe)
        print("Prompt in die Zwischenablage kopiert.", file=sys.stderr)
    return 0


def _cmd_save(args: argparse.Namespace) -> int:
    if args.file:
        roh = pathlib.Path(args.file).read_text(encoding="utf-8-sig")
    else:
        roh = sys.stdin.read()

    bereinigt = bereinige_antwort(roh)
    warnungen = pruefe_format(bereinigt)
    if warnungen:
        for nr, msg in warnungen:
            print(f"WARNUNG Zeile {nr}: {msg}", file=sys.stderr)
        if not args.allow_warnings:
            print(
                "Abbruch wegen Formatwarnungen (mit --allow-warnings trotzdem speichern).",
                file=sys.stderr,
            )
            return 1

    ziel = speichere_text(
        bereinigt,
        pathlib.Path(args.texte_dir),
        slug=args.slug,
        kategorie=args.kategorie,
        force=args.force,
    )
    print(f"Gespeichert: {ziel}")

    if args.build:
        bauen_pfad = HERE / "bauen.py"
        if not bauen_pfad.exists():
            print(f"Fehler: {bauen_pfad} nicht gefunden.", file=sys.stderr)
            return 1
        res = subprocess.run([sys.executable, str(bauen_pfad)], check=False)
        return res.returncode
    return 0


def baue_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lokales Konvertierungsskript für arabisch-lesen (ohne API-Key)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    prep = sub.add_parser(
        "prep",
        help="Erzeugt Vorlagen-Gerüst und Chat-Prompt aus Text, Datei oder URL.",
    )
    src = prep.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", help="Pfad zur Eingabedatei")
    src.add_argument("--text", help="Direkter Eingabetext")
    src.add_argument("--url", help="URL einer Webseite (HTML wird lokal bereinigt)")
    prep.add_argument("--title-ar", default="TODO", help="Arabischer Titel")
    prep.add_argument("--title-de", default="TODO", help="Deutscher Titel")
    prep.add_argument("--niveau", default="A2", choices=NIVEAUS, help="Sprachniveau")
    prep.add_argument("--kategorie", default="Alltag", help="Kategorie")
    prep.add_argument("--quelle", default=None, help="Quellenangabe")
    prep.add_argument("--out", "-o", default=None, help="Zieldatei für Prompt/Gerüst")
    prep.add_argument(
        "--skeleton-out", default=None, help="Optionale Zieldatei nur für das Gerüst"
    )
    prep.add_argument(
        "--skeleton-only",
        action="store_true",
        help="Nur das Vorlagen-Gerüst ohne Prompt-Anweisung ausgeben",
    )
    prep.add_argument(
        "--clipboard",
        action="store_true",
        help="Ausgabe zusätzlich in die Zwischenablage kopieren",
    )
    prep.add_argument(
        "--texte-dir",
        default=str(TEXTE_DIR),
        help="Verzeichnis der vorhandenen Texte für das Glossar",
    )
    prep.set_defaults(func=_cmd_prep)

    save = sub.add_parser(
        "save",
        help="Bereinigt, prüft und speichert eine fertige Chat-Antwort unter texte/.",
    )
    save.add_argument(
        "--file", "-f", default=None, help="Datei mit Chat-Antwort (sonst Stdin)"
    )
    save.add_argument("--slug", default=None, help="Optionaler Dateiname ohne .txt")
    save.add_argument("--kategorie", default=None, help="Optionaler Kategorie-Ordner")
    save.add_argument(
        "--force", action="store_true", help="Existierende Zieldatei überschreiben"
    )
    save.add_argument(
        "--allow-warnings",
        action="store_true",
        help="Auch bei Formatwarnungen/TODOs speichern",
    )
    save.add_argument(
        "--build", action="store_true", help="Nach dem Speichern bauen.py ausführen"
    )
    save.add_argument(
        "--texte-dir",
        default=str(TEXTE_DIR),
        help="Basisverzeichnis für texte/<kategorie>/<slug>.txt",
    )
    save.set_defaults(func=_cmd_save)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = baue_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, urllib.error.URLError, RuntimeError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
