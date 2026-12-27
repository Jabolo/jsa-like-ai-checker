"""Synthetic Polish technical Results fixtures, independent of student files."""

import unittest

from jsa.research.technical import measurement_count


class TechnicalResults(unittest.TestCase):
    def check_counts(self, cases):
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(measurement_count(text), expected)

    def test_measurement_rich(self):
        self.check_counts(
            {
                "Przewodność 2 S i ładunek 3 C.": 2,
                "Wymiary 3 × 100 mm.": 2,
                "Granice plastyczności wyniosły 15 MPa oraz 21 MPa.": 2,
                "Grubości wynosiły 2,5 mm i 3,1 mm.": 2,
                "Napięcie wzrosło z 3,5 V do 4 V.": 2,
                "Moc szczytowa wynosiła 1,2 kW i 3,0 kW.": 2,
                "Stężenia wynosiły 3,5 i 4,0 mg/L.": 2,
                "Stężenia wynosiły 3,5, 3,6 oraz 4,0 mg/L.": 3,
                "Prędkość wyniosła 4,2 ± 0,1 m/s.": 2,
                "Przyspieszenie 9,81 m/s², gęstość 1010 kg/m³.": 2,
                "Czas wynosił od 10 do 12 ms przy 500 obr./min.": 3,
                "Zakres 10-12 µm, temperatura −10–−5 °C.": 4,
                "Prąd 4,5e-3 A dla oporu 1,2 kΩ.": 2,
                "Stężenie 1,1 × 10⁻³ mol/l i 3 · 10^-5 mol/L.": 2,
                "Taktowanie 3 GHz, pamięć 64 GiB, transfer 1 Gbps.": 3,
                "Czułość 94% (95% CI: 90–97), p ≤ 0,05.": 4,
                "Przedział ufności 95% [0,56; 0,87].": 2,
                "P=0.01, p < 0,05.": 2,
                "Dwa powtórzenia dały 15 kg oraz 15 kg.": 2,
            }
        )

    def test_mixed(self):
        self.check_counts(
            {
                "W próbie 3 odczytano 12,5 mm.": 1,
                "Na rys. 12 pokazano odchylenie 25\u00a0μm.": 1,
                "Wynik dla grupy A (p=0,007) był istotny.": 1,
                "Różnica wyniosła 2,5 × 10⁻⁴ g.": 1,
                "Zarejestrowano 15% spadku w roku 2024.": 1,
                "Odczyt wynosił −2,3°C.": 1,
            }
        )

    def test_narrative_and_distractors(self):
        self.check_counts(
            {
                "": 0,
                "Wykryto 16S rRNA i podjednostkę 30S.": 0,
                "Badano szczepy XY25-2C i AB9-5C.": 0,
                "Zaobserwowano zmianę barwy i poprawę stabilności układu.": 0,
                "Wyniki 3 i 4 przedstawiono w tabeli 5 oraz na rys. 7.": 0,
                "W latach 2019–2022 odnotowano 10 awarii i 12 zdarzeń.": 0,
                "W grupie 20 osób uzyskano 11 wyników, por. [1, 2, 3].": 0,
                "Przebadano 3 materiały, 10 modeli i 5 wariantów.": 0,
                "Próbki A10mm i B20mm oznaczono po etapie 3.": 0,
                "Dla 95% CI brak danych.": 0,
                "W tabeli 4 podano pH = 7,05 i n = 123.": 0,
            }
        )
