"""Deterministic detection of personal data: column names and value patterns.

Nothing here calls a model or leaves the machine.
"""
import re
import unicodedata

CATEGORIES = ("email", "phone", "national_id", "card_number", "name", "address", "birth_date",
              "ip_address", "credential", "health", "free_text", "none")

ACTIONS = {
    "email": "tokenize",
    "national_id": "tokenize",
    "phone": "mask",
    "name": "mask",
    "ip_address": "mask",
    "address": "drop",
    "birth_date": "drop",
    "card_number": "drop",
    "credential": "drop",
    "health": "drop",
    "free_text": "drop",
}

NAME_HINTS = {
    "email": r"e?mail|correo",
    "phone": r"phone|telefono|telefone|celular|movil|mobile|whatsapp|msisdn|fono",
    "national_id": r"\brut\b|\brun\b|\bdni\b|\bcpf\b|\bcnpj\b|\bssn\b|\bnif\b|\bcurp\b|\brfc\b|cedula|passport|pasaporte|national id|documento|identificacion|tax id",
    "card_number": r"card ?(number|num|no)\b|tarjeta|\bpan\b|credit ?card|cartao",
    "name": r"\b(first|last|full|middle|given|family|sur) ?name\b|\bname\b|nombres?\b|apellidos?|sobrenome|\bnome\b",
    "address": r"address|direccion|domicilio|endereco|street|calle|zip ?code|postal|\bcep\b|comuna",
    "birth_date": r"birth|nacimiento|nascimento|\bdob\b",
    "ip_address": r"\bip\b|ip ?addr|remote ?addr",
    "credential": r"password|passwd|contrasena|senha|secret|token|api ?key|private ?key|\bpin\b|\bcvv\b",
    "health": r"diagnos|medical|medic[oa]|health|salud|saude|blood|sangre|allerg|alergi|disease|enfermedad|prescription|receta",
    "free_text": r"notes?\b|notas?\b|comments?\b|comentarios?|description|descripcion|observacion|message|mensaje|\bbody\b|\btext\b",
}

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")
IPV4 = re.compile(r"^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$")
PHONE = re.compile(r"^\+?[\d\s().-]{8,20}$")
RUT = re.compile(r"^(\d{1,2})\.?(\d{3})\.?(\d{3})-?([\dkK])$")
DIGITS = re.compile(r"\D")


def normalize(name):
    """Lowercase, no accents, words separated by spaces: `fullName` and `full_name` both become `full name`."""
    text = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def luhn(number):
    total = 0
    for index, char in enumerate(reversed(number)):
        digit = int(char)
        if index % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


def is_card(value):
    digits = DIGITS.sub("", value)
    return 13 <= len(digits) <= 19 and re.fullmatch(r"[\d\s-]+", value) is not None and luhn(digits)


def is_rut(value):
    """Chilean RUT, with its check digit."""
    match = RUT.match(value.strip())
    if not match:
        return False
    body, check = "".join(match.groups()[:3]), match.group(4).upper()
    total = sum(int(d) * (2 + i % 6) for i, d in enumerate(reversed(body)))
    expected = 11 - total % 11
    return check == {11: "0", 10: "K"}.get(expected, str(expected))


def is_cpf(value):
    """Brazilian CPF, with its two check digits."""
    if not re.fullmatch(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}", value.strip()):
        return False
    digits = [int(d) for d in DIGITS.sub("", value)]
    if len(set(digits)) == 1:
        return False
    for size in (9, 10):
        check = sum(d * (size + 1 - i) for i, d in enumerate(digits[:size])) * 10 % 11 % 10
        if check != digits[size]:
            return False
    return True


def is_phone(value):
    return PHONE.match(value.strip()) is not None and 8 <= len(DIGITS.sub("", value)) <= 15


VALUE_PATTERNS = (
    ("email", lambda v: EMAIL.match(v.strip()) is not None),
    ("card_number", is_card),
    ("national_id", lambda v: is_rut(v) or is_cpf(v)),
    ("ip_address", lambda v: IPV4.match(v.strip()) is not None),
    ("phone", is_phone),
)


def shape(value, limit=40):
    """The form of a value without its content: `Ana Diaz` becomes `Aaa Aaaa`, `+56 9 1234` becomes `+99 9 9999`."""
    out = []
    for char in str(value)[:limit]:
        if char.isdigit():
            out.append("9")
        elif char.isalpha():
            out.append("A" if char.isupper() else "a")
        else:
            out.append(char)
    return "".join(out)


NOT_A_PERSON = r"\b(product|producto|file|archivo|host|table|tabla|plan|event|evento|campaign|campana|company|empresa|city|ciudad|country|pais|bucket|topic|queue|cola|channel|canal|template|plantilla)\b"


def name_hint(column):
    """Category suggested by the column name alone, looking at its last part for nested fields."""
    words = normalize(column.split(".")[-1])
    for category, pattern in NAME_HINTS.items():
        if re.search(pattern, words):
            if category == "name" and re.search(NOT_A_PERSON, words):
                return None
            return category
    return None


def detect(column, values):
    """Returns (category, confidence, evidence) from the name and the sampled values, or None.

    `values` are the non-null samples. Evidence never quotes a value.
    """
    texts = [v for v in values if isinstance(v, str) and v.strip()]
    hint = name_hint(column)
    if texts:
        for category, matches in VALUE_PATTERNS:
            ratio = sum(1 for v in texts if matches(v)) / len(texts)
            if category == "phone" and hint != "phone" and ratio < 0.95:
                continue
            if ratio >= 0.8:
                evidence = f"{round(ratio * 100)}% of {len(texts)} sampled values match the {category} pattern"
                if hint == category:
                    evidence += ", and so does the column name"
                return category, "high", evidence
        average = sum(len(v) for v in texts) / len(texts)
        spaced = sum(1 for v in texts if v.count(" ") >= 4) / len(texts)
        if average >= 60 and spaced >= 0.5 and hint in (None, "free_text"):
            return "free_text", "medium", f"long text: {round(average)} characters on average in {len(texts)} sampled values"
    if hint:
        return hint, "medium", "the column name suggests it"
    return None


def action_for(category, source_type, is_text, is_key):
    """The action to propose, or (None, reason) when a person has to decide."""
    action = ACTIONS.get(category)
    if action is None:
        return None, None
    if is_key:
        return None, "it is part of the primary key, which cannot be protected"
    if action != "drop" and not is_text:
        return "drop", f"{action} only works on text columns"
    return action, None
