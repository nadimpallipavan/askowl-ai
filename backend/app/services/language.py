"""Which language is a customer writing in? English or Spanish, without any model.

Counts common little words ("the", "is", "de", "que", "el") and Spanish-only letters (ñ, ¿, ¡, accents).
Short or mixed messages that don't clearly lean one way count as unknown, and the caller decides
(the visitor's chosen language, or English).
"""

import re

SUPPORTED = ("en", "es")
NAMES = {"en": "English", "es": "Spanish"}

_ES = frozenset(
    "de la que el en los se del las por un una con no para es al lo como más mas pero sus le ya o este "
    "si porque esta entre cuando muy sin sobre también tambien me hasta hay donde quien desde todo nos "
    "durante todos uno les ni contra otros ese eso ante ellos e esto mí antes algunos qué que unos yo otro "
    "otras otra él tanto esa estos mucho quienes nada muchos cual poco ella estar estas algunas algo "
    "nosotros mi mis tú te ti tu tus ellas nosotras vosotros os mío mía tuyo suyo nuestro cuánto cuanto "
    "cuánta cuesta cuestan cómo cuándo dónde puedo puede pueden tienen tiene tengo quiero necesito están "
    "están son hola gracias buenos buenas días dias horario abierto abiertos precio precios cita sábado "
    "sabado domingo lunes martes miércoles jueves viernes ustedes usted aceptan hacen hago encanta gusta "
    "servicio ayuda chiste poema hoy mañana".split()
)
_EN = frozenset(
    "the of and to in is it you that was for on are with as at be this have from or by not but what all "
    "were we when your can said there use an each which she do how their if will up other about out many "
    "then them these so some her would make like him into has look two more go see no way could my than "
    "been who its now find long down did get come made may part much does don't i'm hi hello thanks please "
    "cost price open hours do you have accept book appointment i me a tell write teach give show help know "
    "want need think say explain joke poem story funny something anything please thank thanks yes yeah okay "
    "where why which should would could today tomorrow time day work business service plan free trial "
    "much many just really very good great best better than our us they he his".split()
)
# Spanish words that say nothing about the topic (left out of keyword matching, like English "the").
SPANISH_STOP = frozenset(
    "de la que el en los se del las por un una con no para es al lo como más mas pero sus le ya o este si "
    "porque esta entre cuando muy sin sobre también tambien me hasta hay donde quien desde todo nos durante "
    "todos uno les ni contra otros ese eso ante ellos e esto mí antes algunos qué unos yo otro otras otra él "
    "tanto esa estos mucho quienes nada muchos cual poco ella estas algunas algo nosotros mi mis tú te ti tu "
    "tus ellas usted ustedes su cuál cuánto cuanto cuánta cuánta cómo cuándo dónde puedo puede pueden "
    "tienen tiene tengo quiero quisiera necesito hola gracias favor por".split()
)
_WORD = re.compile(r"[a-záéíóúüñ']+")


def detect(text: str) -> str | None:
    """'es', 'en', or None when it isn't clear."""
    text = (text or "").lower()
    words = _WORD.findall(text)
    es = sum(w in _ES for w in words) + 2 * len(re.findall(r"[ñ¿¡]", text)) + len(re.findall(r"[áéíóú]", text))
    en = sum(w in _EN for w in words)
    if es == en or max(es, en) < 1:
        return None
    if es > en:
        return "es"
    return "en"


def pick(text: str, hint: str | None, allowed: list[str]) -> str:
    """The language to answer in: what the text is written in if it's clear, else the visitor's choice, else English."""
    found = detect(text)
    for choice in (found, hint):
        if choice in allowed:
            return choice
    return "en"


# ---------------- Any language (website chat, needs the AI) ----------------
# With "answer in the customer's language" on, a message clearly in another language is answered in it by
# the AI. Detected by writing system, or for languages written in Latin letters by their common words.
OTHER = {
    "fr": "French", "de": "German", "pt": "Portuguese", "it": "Italian", "nl": "Dutch", "pl": "Polish",
    "tr": "Turkish", "vi": "Vietnamese", "id": "Indonesian", "tl": "Tagalog", "ru": "Russian",
    "uk": "Ukrainian", "el": "Greek", "ar": "Arabic", "fa": "Persian", "ur": "Urdu", "he": "Hebrew",
    "hi": "Hindi", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "th": "Thai", "zh": "Chinese",
    "ja": "Japanese", "ko": "Korean",
}  # fmt: skip
ALL_NAMES = NAMES | OTHER

_LATIN_WORDS = {
    "fr": "le la les des est je vous nous pour avec bonjour merci combien coûte coute quel quelle quels "
    "heures ouvert ouverte rendez-vous est-ce pas une du au aux sur dans mon ma mes votre vos s'il plaît "
    "prix puis-je voudrais pouvez êtes avez c'est qu'est-ce où quand comment aujourd'hui demain",
    "de": "der die das und ist ich sie wir nicht mit für ein eine einen was wie wann wo kostet danke hallo "
    "guten tag haben habt öffnungszeiten offen geöffnet termin bitte können kann ihr ihre preis heute morgen "
    "gibt es auch noch mein meine",
    "pt": "você vocês não obrigado obrigada olá quanto custa uma com por favor quais horário é os do da dos "
    "das em no na meu minha tem têm aberto aberta preço quero preciso fazer está estão bom dia tarde hoje "
    "amanhã onde quando como posso",
    "it": "il lo gli della che è sono quanto costa grazie ciao buongiorno per con una orari aperto aperti "
    "prezzo vorrei posso avete siete dove quando come non mi ti oggi domani anche mio mia sei c'è",
    "nl": "het een ik je jij wij niet met voor wat hoe wanneer waar kost dank bedankt hebben afspraak "
    "alstublieft kunnen kan jullie prijs zijn van vandaag morgen ook graag goedemorgen hoi",
    "pl": "jest nie się czy jak ile kosztuje dziękuję dzień dobry mam masz pan pani proszę otwarte godziny "
    "cena wizyta chcę mogę jestem są gdzie kiedy dzisiaj jutro witam cześć",
    "tr": "bir ve bu ne kadar nedir mı mi mu mü merhaba teşekkürler teşekkür ederim fiyat açık saat randevu "
    "istiyorum var yok için nasıl nerede bugün yarın kaç",
    "vi": "bao nhiêu không cảm ơn xin chào giờ mở cửa giá tôi bạn có là của được muốn hôm nay mai",
    "id": "apa yang dan ini itu berapa harga terima kasih halo selamat pagi buka jam saya anda bisa tidak "
    "ada untuk dengan ke mau janji hari besok kapan dimana",
    "tl": "ang ng mga sa ko mo po magkano salamat kumusta ba ito may wala gusto oras bukas presyo paano "
    "saan kailan opo hindi",
}
_LATIN = {k: frozenset(v.split()) for k, v in _LATIN_WORDS.items()}
_LATIN_MARKS = {  # letters that point to one language
    "fr": "àâçèêëîïôûœ", "de": "äöüß", "pt": "ãõ", "pl": "ąćęłńśźż", "tr": "ğış", "it": "ìò",
    "vi": "ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ",
}  # fmt: skip
_ANY_WORD = re.compile(r"[^\W\d_]+(?:['-][^\W\d_]+)?")


def _script(text: str) -> str | None:
    """A language known from its writing system alone, when most letters are in it."""
    counts: dict[str, int] = {}
    letters = 0
    for ch in text:
        if not ch.isalpha():
            continue
        letters += 1
        o = ord(ch)
        if 0x0400 <= o <= 0x04FF:
            k = "uk" if ch in "іїєґІЇЄҐ" else "ru"
        elif 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F:
            k = "ur" if ch in "ٹڈڑںےۓھ" else ("fa" if ch in "پچژگکی" else "ar")
        elif 0x0590 <= o <= 0x05FF:
            k = "he"
        elif 0x0900 <= o <= 0x097F:
            k = "hi"
        elif 0x0980 <= o <= 0x09FF:
            k = "bn"
        elif 0x0B80 <= o <= 0x0BFF:
            k = "ta"
        elif 0x0C00 <= o <= 0x0C7F:
            k = "te"
        elif 0x0E00 <= o <= 0x0E7F:
            k = "th"
        elif 0x0370 <= o <= 0x03FF:
            k = "el"
        elif 0xAC00 <= o <= 0xD7AF or 0x1100 <= o <= 0x11FF:
            k = "ko"
        elif 0x3040 <= o <= 0x30FF:
            k = "ja"
        elif 0x4E00 <= o <= 0x9FFF:
            k = "zh"
        else:
            continue
        counts[k] = counts.get(k, 0) + 1
    if not counts or sum(counts.values()) * 2 < letters:
        return None
    if counts.get("ja"):  # Japanese mixes kana with Chinese characters
        return "ja"
    for strong, weak in (("uk", "ru"), ("ur", "fa"), ("ur", "ar"), ("fa", "ar")):
        if counts.get(strong) and counts.get(weak):  # one telltale letter decides it
            counts[strong] += counts.pop(weak)
    return max(counts, key=counts.get)


def detect_any(text: str) -> str | None:
    """'en', 'es', another code from OTHER, or None when it isn't clear."""
    text = (text or "").strip()
    if not text:
        return None
    found = _script(text)
    if found:
        return found
    low = text.lower()
    words = _ANY_WORD.findall(low)
    scores = {k: sum(w in vocab for w in words) for k, vocab in _LATIN.items()}
    for k, marks in _LATIN_MARKS.items():
        scores[k] += sum(low.count(m) for m in marks)
    scores["es"] = sum(w in _ES for w in words) + 2 * len(re.findall(r"[ñ¿¡]", low)) + len(re.findall(r"[áéíóú]", low))
    scores["en"] = sum(w in _EN for w in words)
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (best, top), (_, second) = ranked[0], ranked[1]
    if top < 1 or top == second:
        return None
    if best not in ("en", "es") and top < 2:  # one shared little word isn't enough for a third language
        return None
    return best


def name(code: str) -> str:
    return ALL_NAMES.get(code, "English")
