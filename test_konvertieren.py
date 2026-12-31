#!/usr/bin/env python3
"""Offline-Tests für konvertieren.py (ohne Netzwerk, ohne Änderungen in texte/)."""

from __future__ import annotations

import pathlib
import tempfile
import unittest

import konvertieren


class TestKonvertieren(unittest.TestCase):
    def test_html_und_bereinigung(self) -> None:
        raw_html = (
            "<html><head><style>body{}</style><script>alert(1)</script></head>"
            "<body><p>ذَهَبَ\u0640 أَحْمَدُ&nbsp;إِلَى الْمَقْهَى.</p>"
            "<p>كَيْفَ حَالُكَ؟</p></body></html>"
        )
        text = konvertieren.bereinige_text(konvertieren.extrahiere_html_text(raw_html))
        self.assertNotIn("alert", text)
        self.assertNotIn("\u0640", text)
        self.assertEqual(text, "ذَهَبَ أَحْمَدُ إِلَى الْمَقْهَى.\n\nكَيْفَ حَالُكَ؟")

    def test_segmentierung_behaelt_satzzeichen(self) -> None:
        saetze = konvertieren.segmentiere_saetze(
            "ذهب أحمد إلى المقهى. هل شرب القهوة؟ نعم! هذا جيد?"
        )
        self.assertEqual(len(saetze), 4)
        self.assertEqual(saetze[0][-1], "المقهى.")
        self.assertEqual(saetze[1][-1], "القهوة؟")
        self.assertEqual(saetze[2][-1], "نعم!")
        self.assertEqual(saetze[3][-1], "جيد?")

    def test_glossar_und_prep_modus(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            texte = root / "texte"
            (texte / "alltag").mkdir(parents=True)
            (texte / "_entwurf").mkdir(parents=True)

            (texte / "alltag" / "01.txt").write_text(
                "## أ | A | A1+ | Alltag\nذَهَبَ | ging alt | ذهب\n= Alt\n",
                encoding="utf-8",
            )
            (texte / "alltag" / "02.txt").write_text(
                "## ب | B | A1+ | Alltag\nذَهَبَ | ging | ذهب\n= Neu\n",
                encoding="utf-8",
            )
            (texte / "_entwurf" / "skip.txt").write_text(
                "## ج | C | A1+ | Alltag\nذَهَبَ | ignoriert | ذهب\n= Skip\n",
                encoding="utf-8",
            )

            out_file = root / "prompt.txt"
            rc = konvertieren.main(
                [
                    "prep",
                    "--text",
                    "ذهب الولد.",
                    "--title-ar",
                    "الولد",
                    "--title-de",
                    "Der Junge",
                    "--niveau",
                    "A1+",
                    "--kategorie",
                    "Alltag",
                    "--texte-dir",
                    str(texte),
                    "--out",
                    str(out_file),
                ]
            )
            self.assertEqual(rc, 0)
            inhalt = out_file.read_text(encoding="utf-8")
            self.assertIn("ذهب | ging | ذهب", inhalt)
            self.assertIn("الولد. | TODO", inhalt)
            self.assertIn("= TODO", inhalt)
            self.assertIn("## الولد | Der Junge | A1+ | Alltag", inhalt)

    def test_save_modus_bereinigt_markdown_und_speichert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            texte = root / "texte"
            antwort = root / "antwort.txt"
            antwort.write_text(
                "```txt\n"
                "## فِي الْبَيْتِ | Im Haus | A1+ | Alltag\n"
                "Quelle: Eigener Text\n\n"
                "جَلَسَ | setzte sich | جلس\n"
                "أَحْمَدُ | Ahmad\n"
                "فِي | in\n"
                "الْبَيْتِ. | dem Haus | بيت\n"
                "= Ahmad setzte sich ins Haus.\n"
                "```\n",
                encoding="utf-8",
            )

            rc = konvertieren.main(
                [
                    "save",
                    "--file",
                    str(antwort),
                    "--texte-dir",
                    str(texte),
                ]
            )
            self.assertEqual(rc, 0)
            ziel = texte / "alltag" / "im-haus.txt"
            self.assertTrue(ziel.exists())
            gespeichert = ziel.read_text(encoding="utf-8")
            self.assertNotIn("```", gespeichert)
            self.assertEqual(konvertieren.pruefe_format(gespeichert), [])

    def test_save_lehnt_fehlerhaftes_format_ab(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            texte = root / "texte"
            bad = root / "bad.txt"
            bad.write_text(
                "## تَجْرِبَة | Test | A1+ | Alltag\n"
                "كَلِمَة | TODO\n"
                "= TODO\n",
                encoding="utf-8",
            )
            rc = konvertieren.main(
                ["save", "--file", str(bad), "--texte-dir", str(texte)]
            )
            self.assertEqual(rc, 1)
            self.assertFalse((texte / "alltag" / "test.txt").exists())


if __name__ == "__main__":
    unittest.main()
