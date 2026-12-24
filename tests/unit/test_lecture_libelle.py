"""Valeurs de caractéristiques lues dans le libellé d'une pièce (libellés réels de la base)."""

import pytest

from src.utils.prestashop.lecture_libelle import caracteristiques_du_libelle

W, V, F, D, L = 39, 40, 41, 43, 22


@pytest.mark.parametrize('libelle, attendu', [
    ('Résistance 2000W', {W: ['2000 W']}),
    ('Résistance 2.2 kW', {W: ['2200 W']}),
    ('Résistance 1500 watts', {W: ['1500 W']}),
    ('Ampoule LED E14 2,3W', {W: ['2,3 W']}),
    # Plusieurs puissances, une seule fois la même
    ('Résistance 1400W + 1000W IRCA', {W: ['1400 W', '1000 W']}),
    ('Résistance 1600-900W', {W: ['1600 W', '900 W']}),
    ('Résistance chauffante (E1=700W/E2=1800W)', {W: ['700 W', '1800 W']}),
    ('Résistance de voûte 1100/1100W', {W: ['1100 W']}),
    ('Résistance 850+850W', {W: ['850 W']}),
    # Tension
    ('Pompe de vidange 230V 15W', {W: ['15 W'], V: ['230 V']}),
    ('Lampe halogène 25W/G9 230-240V', {W: ['25 W'], V: ['230-240 V']}),
    ('Pompe de cyclage BLDC 220/240V + joint', {V: ['220-240 V']}),
    ('Transformateur LED 110-240V 0,7A 10W', {W: ['10 W'], V: ['110-240 V']}),
    ('Lampe 25W/230V', {W: ['25 W'], V: ['230 V']}),
    # Numéros de modèle
    ('Carte de puissance MZ-4600 W', {}),
    ('Carte de puissance MR232 V.2 ERP', {}),
    # Capacité
    ('Condensateur 3,15µF', {F: ['3,15 µF']}),
    ('Condensateur 6\u03bcF 450V', {F: ['6 µF'], V: ['450 V']}),
    ('Condensateur antiparasite 0,47µF + 2 X 25NF', {}),
    ('Condensateur antiparasites 0,47mF + 2x10mF', {}),
    # Diamètre : seulement s'il est annoncé, en mm
    ('Filtre à charbon B210 Ø210mm', {D: ['210 mm']}),
    ('Joint Ø 220 mm', {D: ['220 mm']}),
    ('Plateau tournant en verre Ø28cm', {D: ['280 mm']}),
    ('Bobine diam. 5 m/m', {D: ['5 mm']}),
    ('Injecteur rapide butane/propane Ø0,85', {}),
    ('Poignée de tuyau raccords 32mm', {}),
    # Longueur : seulement si elle est annoncée, en cm
    ('Résistance 2000W L23cm', {W: ['2000 W'], L: ['23 cm']}),
    ('Résistance 1850W L18,5cm', {W: ['1850 W'], L: ['18,5 cm']}),
    ('Thermocouple L 272 mm', {L: ['27,2 cm']}),
    ('Bougie bruleur L:420mm', {L: ['42 cm']}),
    ('Anode L500mm Ø33mm', {L: ['50 cm'], D: ['33 mm']}),
    ('Câble longueur 1,5 m', {L: ['150 cm']}),
    ('Tuyau Long. 30cm', {L: ['30 cm']}),
    ('Résistance 2100W 30 cm', {W: ['2100 W']}),
    ('Grille 466x385mm', {}),
    ('Tiroir l 30 cm', {}),                                 # largeur
    ('Joint Ø235mm pour cocotte-minute 8/10L', {D: ['235 mm']}),
    ('Joint de hublot', {}),
])
def test_libelle(libelle, attendu):
    assert caracteristiques_du_libelle([libelle]) == attendu


def test_deux_libelles_reunis():
    assert caracteristiques_du_libelle(['Résistance 2250W L420mm Ø47mm', 'Résistance stéatite 2250 W', '', None]) == {
        W: ['2250 W'], D: ['47 mm'], L: ['42 cm']}
