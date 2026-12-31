#!/usr/bin/env python3
"""Bündelt texte/**/*.txt zu texte.js und prüft das Format. Aufruf: python bauen.py"""
import json, re, pathlib
HERE = pathlib.Path(__file__).resolve().parent
DIR = HERE / 'texte'
NIVEAUS = {'A1+', 'A2-', 'A2', 'B1-'}

def dateien():
    for p in sorted(DIR.rglob('*.txt')):
        rel = p.relative_to(DIR)
        if any(x.startswith('_') for x in rel.parts):
            continue
        yield rel.as_posix(), p

def pruefen(rel, text, titel, kapitel):
    w, offen, kopf = [], 0, None
    def ende(n):
        nonlocal offen
        if offen:
            w.append((n, 'Satz ohne Übersetzung (= Zeile)')); offen = 0
        if kopf and (kopf['serie'] or kopf['kap'] is not None):
            if not kopf['serie'] or kopf['kap'] is None:
                w.append((kopf['n'], 'Serie und Kapitel gehören zusammen'))
            else:
                k = (kopf['serie'], kopf['kap'])
                if k in kapitel: w.append((kopf['n'], f'Kapitel doppelt (auch in {kapitel[k]})'))
                kapitel[k] = rel
    zeilen = text.split('\n')
    for n, z in enumerate(zeilen, 1):
        s = z.strip()
        if s.startswith('//'): continue
        if not s:
            if offen: w.append((n, 'Satz ohne Übersetzung (= Zeile)')); offen = 0
            continue
        if s.startswith('##'):
            ende(n)
            f = [x.strip() for x in s[2:].split('|')]
            kopf = {'serie': None, 'kap': None, 'n': n}
            if len(f) < 4: w.append((n, 'Kopfzeile braucht 4 Felder: Titel arabisch | Titel deutsch | Niveau | Kategorie'))
            else:
                if f[2] not in NIVEAUS: w.append((n, f'Niveau {f[2]!r} unbekannt'))
                titel.setdefault(f[0], []).append(rel)
            continue
        if kopf is None:
            w.append((n, 'Text beginnt ohne Kopfzeile ##')); kopf = {'serie': None, 'kap': None, 'n': n}
        if s.startswith('Quelle:'): continue
        if s.startswith('Serie:'): kopf['serie'] = s[6:].split('|')[0].strip(); continue
        if s.startswith('Kapitel:'):
            if re.fullmatch(r'Kapitel:\s*\d+', s): kopf['kap'] = int(s[8:])
            else: w.append((n, 'Kapitel braucht eine ganze Zahl'))
            continue
        if s.startswith('='):
            if not offen: w.append((n, 'Übersetzung ohne Wörter davor'))
            offen = 0; continue
        if '||' in s: offen = 0; continue
        if '|' in s:
            p = [x.strip() for x in s.split('|')]
            if not p[1]: w.append((n, 'Wort ohne Bedeutung'))
            offen += 1
    ende(len(zeilen))
    if kopf is None: w.append((1, 'Kopfzeile ## fehlt'))
    return w

def main():
    out, warn, titel, kapitel = [], 0, {}, {}
    for rel, p in dateien():
        t = p.read_text(encoding='utf-8-sig')
        for n, m in pruefen(rel, t, titel, kapitel):
            print(f'WARNUNG {rel}:{n}  {m}'); warn += 1
        out.append({'f': rel, 't': t})
    for k, v in titel.items():
        if len(v) > 1: print(f'WARNUNG doppelter Titel {k}: {", ".join(v)}'); warn += 1
    (HERE / 'texte.js').write_text('// erzeugt von bauen.py, nicht bearbeiten\nwindow.TEXTE = ' + json.dumps(out, ensure_ascii=False) + ';\n', encoding='utf-8')
    print(f'{len(out)} Dateien gebündelt, {warn} Warnungen. texte.js geschrieben.')

if __name__ == '__main__':
    main()
