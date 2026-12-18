"""Questions must be in English: a question in another alphabet, or in another language written in Latin letters,
is stopped before the model is called, while every English question of the test set still goes through."""
from pathlib import Path

import pandas as pd
import pytest

from app.ui_ask import EXAMPLES, is_english

RESULTS = Path(__file__).resolve().parents[1] / "results" / "v4_development_20261205_1533.csv"

ENGLISH = [
    "Cafes in Muharraq?", "Muharraq vs Capital cafes", "Single person company rules", "And in the Capital?",
    "Can I open a salon at home?", "Café licence fees", "Bakery Hamad Town block 1203",
    "How many cafes in Umm Al Hassam and Al Juffair?", "Cafes Al Seef Al Juffair", "Where is La Fontaine restaurant?",
]
NOT_ENGLISH = [
    "كم عدد المطاعم والمقاهي في المحرق؟",                      # Arabic
    "How many مطاعم in Muharraq?",                              # English with Arabic words
    "محرق میں کتنے ریستوران ہیں؟",                              # Urdu
    "मुहर्रक में कितने रेस्तरां हैं?",                                # Hindi
    "മുഹറഖിൽ എത്ര റെസ്റ്റോറന്റുകൾ ഉണ്ട്?",                          # Malayalam
    "Сколько ресторанов в Мухарраке?",                          # Russian
    "穆哈拉格有多少家餐厅？",                                      # Chinese
    "Ilan ang mga restawran sa Muharraq?",                      # Tagalog
    "Berapa jumlah restoran di Muharraq?",                      # Indonesian
    "Combien de restaurants y a-t-il à Muharraq ?",             # French
    "¿Cuántos restaurantes hay en la gobernación de Muharraq?",  # Spanish
    "Quantos restaurantes existem em Muharraq?",                # Portuguese
    "Wie viele Restaurants gibt es im Gouvernement Muharraq?",  # German
]


@pytest.mark.parametrize("question", ENGLISH + EXAMPLES)
def test_english_questions_go_through(question):
    assert is_english(question)


def test_every_development_question_goes_through():
    df = pd.read_csv(RESULTS, encoding="utf-8-sig")
    questions = df.loc[df["Set"] == "Development", "Question"].tolist()
    assert len(questions) == 20
    assert [q for q in questions if not is_english(q)] == []


@pytest.mark.parametrize("question", NOT_ENGLISH)
def test_other_languages_are_stopped(question):
    assert not is_english(question)
