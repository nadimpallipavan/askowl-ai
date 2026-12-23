"""Small talk, answered like a receptionist would: greetings, "how are you?", "are you a robot?", thanks.

These are never in a business's documents, so without this they'd be searched, not found, and passed to
the team. Matching is on the whole message (after a leading greeting is removed), so a real question that
starts with "Hi" is still answered from the documents ("Hi, how much is HBO?" → strip_greeting()).
Each reply already asks how it can help, so calls don't add "Anything else?" after it.

The assistant is honest that it's an AI assistant when asked.
"""

import re

from app.db.models import Organization

_GREETING = (
    r"(?:hi|hello|hey|hiya|howdy|good (?:morning|afternoon|evening|day)|greetings|hola|buenos d[ií]as"
    r"|buenas tardes|buenas noches|buenas)(?: there| again| everyone)?"
)
_LEAD = re.compile(rf"^\W*{_GREETING}\b[\s,.!¡]*", re.I)
_END = r"(?:\s*[,.!?]?\s*(?:please|thanks|thank you|today|then|now|there|ma'?am|sir|again))*\W*$"

_RULES = {
    "en": [
        (
            "how_are_you",
            rf"^\W*(?:how are (?:you|u|ya)(?: doing)?|how'?s it going|how are things|how do you do"
            rf"|how have you been|how(?:'?s| is) (?:your|ur) day(?: going)?|(?:are )?you doing (?:ok|okay|well|good)"
            rf"|what'?s up|wassup|sup|how(?:'?s| is) everything)(?: today)?"
            rf"(?:[,.!]?\s*(?:i )?hope (?:you'?re|you are|your day is) (?:doing )?(?:well|good|great|fine))?{_END}",
        ),
        (
            "how_are_you",
            r"^\W*(?:i'?m |i am )?(?:good|fine|great|well|ok|okay|not bad)(?:,? thanks?(?: you)?)?,?"
            r" (?:and|how about|what about) (?:you|yourself)\W*$",
        ),
        (
            "robot",
            rf"^\W*(?:(?:are|r) (?:you|u) (?:a |an )?(?:robot|bot|ai|machine|computer|recording|"
            rf"real(?: person)?|human|person)(?: or (?:a |an )?(?:robot|bot|ai|machine|human|person|real person))?"
            rf"|is this (?:a |an )?(?:robot|bot|ai|machine|computer|real person|recording|human)"
            rf"|am i (?:talking|speaking) (?:to|with) (?:a |an )?(?:robot|bot|ai|machine|computer|real person|human))"
            rf"{_END}",
        ),
        (
            "who",
            rf"^\W*(?:who (?:are|is) (?:you|this)|what(?:'?s| is) your name|who am i (?:talking|speaking)"
            rf" (?:to|with)|who'?s (?:this|speaking)|what should i call you){_END}",
        ),
        (
            "who",
            rf"^\W*(?:(?:can you |could you |please )*(?:tell me|say something) (?:a (?:little|bit) )?"
            rf"about (?:yourself|you)|introduce yourself|what are you){_END}",
        ),
        (
            "help",
            rf"^\W*(?:what can (?:you|u) (?:do|help(?: me)? with)|how can (?:you|u) help(?: me)?"
            rf"|what do you do|what can i ask(?: you)?(?: about)?|what (?:are|r) you able to (?:do|help with)"
            rf"|what do you know(?: about)?){_END}",
        ),
        (
            "thanks",
            rf"^\W*(?:thanks?(?: you)?(?: so much| very much| a lot| again)?|thank u|thx|ty"
            rf"|(?:i )?appreciate (?:it|that|you)|that helps|that'?s (?:very |really )?helpful"
            rf"|(?:you'?re|you are|that'?s|that was) (?:great|awesome|amazing|helpful|so helpful|very helpful|"
            rf"nice|kind|smart|the best|wonderful)){_END}",
        ),
        (
            "about_me",
            rf"^\W*(?:what(?:'?s| is| r| are)? (?:your|ur|u r|you r) "
            rf"(?:age|colou?r|fav(?:ou?rite)? \w+|gender|sex|birthday|"
            rf"height|weight|religion|nationality|hobby|hobbies|real name|salary|mood|zodiac"
            rf"(?: sign)?|star sign|family|wife|husband|girlfriend|boyfriend|pet)"
            rf"|how old (?:are|r) (?:you|u)|when (?:were|was) (?:you|u) born|where (?:do|r|are) (?:you|u) live"
            rf"|(?:are|r) (?:you|u) (?:married|single|male|female|a (?:boy|girl|man|woman|guy)"
            rf"|happy|sad|tired|bored|alive|sentient|conscious|in love|my friend|chatgpt|gpt|claude|gemini|siri|alexa)"
            rf"|do (?:you|u) (?:have (?:a family|feelings|emotions|friends|a body|kids|a boyfriend|a girlfriend|a life)"
            rf"|eat|sleep|dream|get tired|love me|like me|feel)|what (?:ai|model|llm|bot) (?:are|r) (?:you|u)"
            rf"|who (?:made|built|created|programmed|owns) (?:you|u)|(?:can|will) (?:you|u) (?:marry|date) me"
            rf"|what do (?:you|u) look like|what(?:'?s| is) (?:your|ur) favou?rite colou?r){_END}",
        ),
        ("nevermind", rf"^\W*(?:nvm|never ?mind|forget it|no worries|doesn'?t matter|it'?s fine|nothing){_END}"),
        ("sorry", rf"^\W*(?:sorry|my bad|oops|apologies|i'?m sorry)(?: about that| for that)?{_END}"),
        ("laugh", r"^\W*(?:lol+|lmao|haha+|hehe+|ha ha|rofl|😂|🤣)+\W*$"),
        ("surprise", r"^\W*(?:wow+|oh+|ohh+|omg|really|seriously|interesting|no way)\W*$"),
        (
            "confused",
            rf"^\W*(?:what\?+|huh\??|i don'?t (?:understand|get it)|i do not understand|what do you mean"
            rf"|that doesn'?t make sense|confus(?:ed|ing)|can you explain(?: that)?(?: again)?|come again){_END}",
        ),
        (
            "wrong",
            rf"^\W*(?:that'?s (?:wrong|not right|incorrect|not true|not what i asked)|you'?re wrong|you are wrong"
            rf"|you (?:didn'?t|did not) answer(?: my question)?|that (?:didn'?t|did not) answer(?: my question)?"
            rf"|not (?:helpful|what i asked)|wrong answer|i already (?:told|asked) you){_END}",
        ),
        (
            "praise",
            rf"^\W*(?:(?:your|ur|u r|you r|you'?re|the|this) ?(?:service|services|product|app|chat|chatbot|bot|"
            rf"assistant|team|website|site|work|help|support|business|shop|place|food|staff)? ?(?:is|are|r|was|were|"
            rf"looks|seems|sounds)? ?(?:really |very |so |super |pretty )?(?:good|great|amazing|awesome|excellent|"
            rf"nice|cool|fantastic|brilliant|impressive|helpful|useful|the best|perfect|wonderful|fast|smart)"
            rf"|(?:i |we )?(?:really )?(?:love|like) (?:it|this|that|you|your \w+|the \w+)"
            rf"|(?:good|great|nice|amazing|awesome|excellent) (?:job|work|service|stuff|product|bot|app|chat)"
            rf"|well done|keep it up|impressive|love it|so cool|10/10|five stars|5 stars){_END}",
        ),
        (
            "ok",
            rf"^\W*(?:ok(?:ay)?|alright|all right|got it|cool|great|perfect|awesome|sounds good|i see"
            rf"|understood|makes sense|good to know|nice){_END}",
        ),
        (
            "bye",
            r"^\W*(?:(?:ok(?:ay)?|alright|great|perfect|cool|thanks?(?: you)?|thank u|thx)[\s,.!]*)*"
            r"(?:bye|goodbye|good bye|bye bye|see (?:you|ya)(?: later| soon)?"
            r"|have a (?:good|great|nice) (?:day|one|night)"
            r"|take care|that'?s all|that'?s it|nothing else|no(?:pe)?,? (?:thanks?|thank you|that'?s all|i'?m good)"
            r"|i'?m (?:good|all set|done)(?:,? thanks?(?: you)?)?|all good)(?:[\s,.!]*(?:thanks?(?: you)?|bye))*\W*$",
        ),
        (
            "here",
            rf"^\W*(?:can (?:you|u) hear me|are (?:you|u) (?:there|still there)|is anyone there"
            rf"|anybody there|is someone there){_END}",
        ),
    ],
    "es": [
        ("how_are_you", r"^\W*¿?\s*(?:c[oó]mo|qu[eé] tal) (?:est[aá]s?|le va|te va|va todo)(?: usted)?\W*$"),
        (
            "robot",
            r"^\W*¿?\s*(?:es|eres|es usted) (?:un |una )?(?:robot|m[aá]quina|persona real|humano|grabaci[oó]n"
            r"|inteligencia artificial|ia)\W*$",
        ),
        ("who", r"^\W*¿?\s*(?:qui[eé]n (?:es|eres|habla)|c[oó]mo (?:se llama|te llamas))(?: usted)?\W*$"),
        ("help", r"^\W*¿?\s*(?:qu[eé] (?:puede|puedes) hacer|(?:en )?qu[eé] me (?:puede|puedes) ayudar)\W*$"),
        ("thanks", r"^\W*(?:muchas )?gracias(?: por (?:todo|su ayuda|tu ayuda))?\W*$"),
        (
            "about_me",
            r"^\W*¿?\s*(?:cu[aá]ntos a[ñn]os tienes|cu[aá]l es tu (?:edad|color(?: favorito)?|comida favorita)"
            r"|d[oó]nde vives|eres (?:hombre|mujer|casad[oa]|solter[oa]|chatgpt)|qui[eé]n te (?:hizo|cre[oó]))\W*$",
        ),
        ("nevermind", r"^\W*(?:olv[ií]delo|no importa|da igual|nada)\W*$"),
        ("sorry", r"^\W*(?:perd[oó]n|disculpe?|lo siento)\W*$"),
        ("confused", r"^\W*(?:¿?\s*qu[eé]\?+|no entiendo|no comprendo|¿?\s*c[oó]mo\?+)\W*$"),
        ("wrong", r"^\W*(?:eso (?:est[aá] mal|no es correcto)|no (?:me )?respondi[oó](?: mi pregunta)?)\W*$"),
        (
            "praise",
            r"^\W*(?:(?:su|tu|el|este) (?:servicio|atenci[oó]n|chat|asistente|equipo|trabajo) "
            r"(?:es |est[aá] )?(?:muy )?(?:bueno|buena|excelente|genial|incre[ií]ble|perfecto)"
            r"|excelente (?:servicio|trabajo|atenci[oó]n)"
            r"|buen trabajo|me encanta|me gusta(?: mucho)?)\W*$",
        ),
        ("ok", r"^\W*(?:perfecto|muy bien|vale|excelente|de acuerdo|entiendo|bueno)\W*$"),
        (
            "bye",
            r"^\W*(?:(?:ok|vale|gracias|muchas gracias)[\s,.!]*)*(?:adi[oó]s|hasta luego|hasta pronto|chao|chau"
            r"|eso es todo|nada m[aá]s|no,? gracias|que tenga (?:un )?buen d[ií]a)(?:[\s,.!]*gracias)*\W*$",
        ),
        ("here", r"^\W*¿?\s*(?:me (?:oye|escucha|oyes|escuchas)|(?:est[aá]s?) (?:ah[ií]))\W*$"),
    ],
}
_COMPILED = {lang: [(k, re.compile(p, re.I)) for k, p in rules] for lang, rules in _RULES.items()}

REPLIES = {
    "en": {
        "greeting": "Hi! Thanks for reaching out to {org}. How can I help you today?",
        "how_are_you": "I'm doing well, thank you for asking! How can I help you today?",
        "who": "I'm {org}'s virtual assistant. I can answer questions about our services, prices and hours, "
        "and pass you to our team whenever you'd like a person. What can I help you with?",
        "robot": "I'm {org}'s AI assistant, not a person, but I can answer most questions about {org} right away. "
        "If you'd rather talk to someone, just say so and I'll pass you to our team. What can I help with?",
        "help": "I can answer questions about {org}: our services, prices, hours and how things work. If I don't "
        "know something, I can pass you to our team. What would you like to know?",
        "thanks": "You're welcome! Is there anything else I can help you with?",
        "ok": "Great! What else can I help you with?",
        "praise": "Thank you, that's really kind of you to say! If there's anything I can help you with, just ask.",
        "about_me": "I'm {org}'s AI assistant, so I don't have personal things like that! 😊 I'm here to help with "
        "anything about {org}. What would you like to know?",
        "nevermind": "No problem! If you need anything, just ask.",
        "sorry": "No worries at all! How can I help?",
        "laugh": "😊 Anything I can help you with?",
        "surprise": "😊 Anything you'd like to know?",
        "confused": "Sorry, that wasn't clear. Could you tell me what you'd like to know, in your own words?",
        "wrong": "Sorry about that. Could you ask it again in other words? If you'd rather, I can pass it to our "
        "team.",
        "no": "No problem. If you think of anything, just ask.",
        "here": "Yes, I'm here! How can I help?",
        "bye": "Thanks for chatting with {org}! Have a great day.",
        "emoji": "😊 Anything else I can help you with?",
    },
    "es": {
        "greeting": "¡Hola! Gracias por comunicarse con {org}. ¿En qué puedo ayudarle hoy?",
        "how_are_you": "Muy bien, ¡gracias por preguntar! ¿En qué puedo ayudarle hoy?",
        "who": "Soy el asistente virtual de {org}. Puedo responder preguntas sobre nuestros servicios, precios y "
        "horarios, y comunicarle con nuestro equipo cuando prefiera hablar con una persona. ¿En qué puedo ayudarle?",
        "robot": "Soy el asistente de inteligencia artificial de {org}, no una persona, pero puedo responder la "
        "mayoría de las preguntas al instante. Si prefiere hablar con alguien, dígamelo y le comunico con nuestro "
        "equipo. ¿En qué puedo ayudarle?",
        "help": "Puedo responder preguntas sobre {org}: servicios, precios, horarios y cómo funcionan las cosas. Si "
        "no sé algo, puedo comunicarle con nuestro equipo. ¿Qué le gustaría saber?",
        "thanks": "¡De nada! ¿Hay algo más en que pueda ayudarle?",
        "ok": "¡Perfecto! ¿En qué más puedo ayudarle?",
        "praise": "¡Muchas gracias, es muy amable! Si hay algo en que pueda ayudarle, solo pregunte.",
        "about_me": "Soy el asistente de IA de {org}, así que no tengo cosas personales como esa. 😊 Estoy aquí para "
        "ayudarle con todo lo relacionado con {org}. ¿Qué le gustaría saber?",
        "nevermind": "¡No hay problema! Si necesita algo, solo pregunte.",
        "sorry": "¡No se preocupe! ¿En qué puedo ayudarle?",
        "laugh": "😊 ¿En qué puedo ayudarle?",
        "surprise": "😊 ¿Hay algo que le gustaría saber?",
        "confused": "Perdón, no fue claro. ¿Me puede decir con sus palabras qué le gustaría saber?",
        "wrong": "Perdón. ¿Puede hacer la pregunta de otra forma? Si prefiere, se la paso a nuestro equipo.",
        "no": "No hay problema. Si se le ocurre algo, solo pregunte.",
        "here": "Sí, aquí estoy. ¿En qué puedo ayudarle?",
        "bye": "¡Gracias por escribir a {org}! Que tenga un buen día.",
        "emoji": "😊 ¿Algo más en que pueda ayudarle?",
    },
}


def strip_greeting(text: str) -> str:
    """ "Hi, how much is HBO?" → "how much is HBO?". "Hello" → "". Anything else unchanged."""
    text = (text or "").strip()
    m = _LEAD.match(text)
    return text[m.end() :].strip() if m else text


def kind(text: str, lang: str = "en") -> str:
    """What kind of small talk the whole message is ("how_are_you", "greeting", ...), or "" for a real
    question (answered from the documents)."""
    text = (text or "").strip()
    if text and not re.search(r"\w", text) and re.search(r"[^\s?!.,¿¡]", text):
        return "emoji"  # only emoji or symbols, like 👍 or 🙏
    rest = strip_greeting(text)
    if text and not rest.strip(" ?!.,¿¡"):
        return "greeting"
    langs = [lang] + (["en"] if lang != "en" else [])
    for lg in langs:
        for k, rx in _COMPILED.get(lg, []):
            if rx.match(rest):
                return k
    return ""


def reply(org: Organization, text: str, lang: str = "en") -> str | None:
    """The receptionist's reply if the whole message is small talk, else None."""
    k = kind(text, lang)
    if not k:
        return None
    return REPLIES.get(lang, REPLIES["en"])[k].format(org=org.name)
