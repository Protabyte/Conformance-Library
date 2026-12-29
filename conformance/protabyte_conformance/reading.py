"""Exact request texts for the rules in PROFILE.md, "Invocation", "Reading JSON" and "Types".

They are made from cases of the capability. The profile says of each text that it means
the same request, so the answer is the same, that one field is wrong in a certain way,
that it asks for something that is not offered, or that it cannot be read, so there must
be no answer and a non-zero exit code. Many of them ask for something that is nearly what
is offered, because a reader that compares carelessly is wrong about those only. A fixture could not hold them: once a text has been
read, nothing shows any more whether it said 5, 5.0 or 5e0.
"""

import json
import re

UNSUPPORTED = {"kind": "unsupported"}
# The profile does not say what a request without a readable capability or version is. Both ways to give no answer are accepted.
NOT_ANSWERED = "unsupported, or a non-zero exit code"
INPUT = "input"  # exercises the requirement about inputs. The others exercise the profile itself.
READING = "profile"


def nearly(word):
    """{what: another text that a careless comparison takes for this one}. The profile compares exactly, so each of them is something else.

    One list for field names, allowed values, capability and version, because a reader that is careless about one is
    often careless about all. It cannot hold every such text: another spelling or a synonym is not in it.
    """
    letter = next(number for number, each in enumerate(word) if each.isalnum())
    first, changed = word[letter], lambda new: word[:letter] + new + word[letter + 1:]
    inside = len(word) // 2
    parts = [part for part in re.split(r"[._ -]", word) if part]
    like = {"a": "\u0430", "c": "\u0441", "e": "\u0435", "o": "\u043e", "p": "\u0440", "s": "\u0455", "i": "\u0456"}  # Cyrillic letters that look the same
    accents = {"a": "\u00e1", "e": "\u00e9", "i": "\u00ed", "o": "\u00f3", "u": "\u00fa", "n": "\u00f1"}
    swapped = lambda table: next((word.replace(old, new, 1) for old, new in table.items() if old in word), word)
    texts = {
        "in capitals": word.upper(), "with a capital first letter": changed(first.upper()), "with a capital last letter": word[:-1] + word[-1].upper(),
        "with a blank after it": word + " ", "with a blank before it": " " + word, "with blanks on both sides": f"  {word}  ", "with a tab after it": word + "\t", "with a line break after it": word + "\n", "with a line break before it": "\r\n" + word,
        "with a no-break space after it": word + "\u00a0", "with a wide space before it": "\u3000" + word,
        "in camel case": parts[0] + "".join(part.capitalize() for part in parts[1:]), "in one word": "".join(parts), "with blanks between its parts": " ".join(parts), "with hyphens between its parts": "-".join(parts), "with underscores between its parts": "_".join(parts),
        "with points between its parts": ".".join(parts), "with slashes between its parts": "/".join(parts), "with its separators doubled": re.sub(r"([._-])", r"\1\1", word), "without its first part": word[len(parts[0]) + 1:], "without its last part": word[: -len(parts[-1]) - 1],
        "with a wide first letter": changed(chr(ord(first) + 0xFEE0)), "with a long s": word.replace("s", "\u017f", 1), "with a Kelvin sign": word.replace("k", "\u212a", 1), "with a dotless i": word.replace("i", "\u0131", 1), "with a mathematical digit": re.sub("[0-9]", lambda digit: chr(0x1D7CE + int(digit[0])), word, count=1),
        "with an accent": swapped(accents), "with an accent as a character of its own": word[:letter + 1] + "\u0301" + word[letter + 1:], "with a letter that only looks the same": swapped(like),
        "with an invisible space after it": word + "\u200b", "with an invisible joiner inside": word[:inside] + "\u200d" + word[inside:], "with a soft hyphen inside": word[:inside] + "\u00ad" + word[inside:], "with a byte order mark before it": "\ufeff" + word, "with a mark for writing direction before it": "\u200e" + word,
        "with a null character after it": word + "\0", "with more after a null character": word + "\0x", "with a control character after it": word + "\u0007", "with a delete character after it": word + "\u007f",
        "with a letter more after it": word + "x", "with a letter more before it": "x" + word, "with a letter more on both sides": f"x{word}x", "without its last letter": word[:-1], "without its first letter": word[1:], "with a letter left out inside": word[:inside] + word[inside + 1:], "with two letters exchanged": word[:-2] + word[-1] + word[-2],
        "with more after a blank": word + " x", "with more after a line break": word + "\nx", "with more before a line break": "x\n" + word, "with a point after it": word + ".", "with a comma after it": word + ",", "with an underscore after it": word + "_", "with an underscore before it": "_" + word, "with a dollar sign before it": "$" + word, "with an at sign before it": "@" + word,
        "in quotes": f'"{word}"', "in brackets": f"[{word}]", "with the word input before it": "input." + word, "with an escape that stays an escape": changed(f"\\u{ord(first):04x}"), "with a percent escape": changed(f"%{ord(first):02x}"), "empty": "",
    }
    return _different(texts, word)


def _different(texts, word):
    """Each text once, and never the word itself."""
    return {what: text for text, what in {text: what for what, text in reversed(texts.items()) if text != word}.items()}


def other_versions(version):
    """{what: a text that a careless or a tolerant comparison of versions takes for this one}"""
    major, minor, patch = version.split(".")
    texts = {
        "with a v before it": f"v{version}", "with a capital V before it": f"V{version}", "with an equals sign before it": f"={version}", "as a caret range": f"^{version}", "as a tilde range": f"~{version}", "as a lowest version": f">={version}", "as a range": f"[{version},)",
        "with only two numbers": f"{major}.{minor}", "with only one number": major, "with a fourth number": f"{version}.0", "with an x at the end": f"{major}.{minor}.x", "with a star at the end": f"{major}.{minor}.*", "with an x after the first number": f"{major}.x", "as a star": "*", "as latest": "latest",
        "with a leading zero": f"0{version}", "with a leading zero at the end": f"{major}.{minor}.0{patch}", "with a zero more at the end": f"{version}0", "of a pre-release": f"{version}-rc.1", "of a pre-release in short": f"{version}rc1", "with build details": f"{version}+1", "with an empty suffix": f"{version}-",
        "with another last number": f"{major}.{minor}.{int(patch) + 1}", "with another second number": f"{major}.{int(minor) + 1}.{patch}", "with another first number": f"{int(major) + 1}.{minor}.{patch}", "of the time before it": f"0.{minor}.{patch}", "with an epoch": f"0!{version}", "with commas": version.replace(".", ","), "with a plus sign": f"+{version}",
        "with signs before the later numbers": f"{major}.+{minor}.+{patch}", "with blanks around its points": f"{major} . {minor} . {patch}", "with digits of another script": version.replace(major, chr(0x0660 + int(major[0])), 1),
    }
    return _different({**nearly(version), **texts}, version)


def requests(capability):
    """{name: (bytes, expected outcome, None if the text must be refused, or NOT_ANSWERED, INPUT or READING)}"""
    fields = {field["name"]: field for field in capability.specification["inputs"]}
    own = [key for key in capability.required if capability.set_of(key).origin != "operator" and key in capability.expected]
    original = [key for key in own if capability.set_of(key).origin == "capability"]
    outcome = lambda key: capability.expected[key]["outcome"]
    given = lambda key: capability.cases[key]["input"]

    def whole(data):
        return {"protocol": "protabyte.invoke/v0.1", "capability": capability.specification["id"], "version": capability.specification["version"], "input": data}

    def with_number(key, name, written):
        """The request of this case, with another way to write the number in one field."""
        text, member = json.dumps(whole(given(key))), f'"{name}": {given(key)[name]}'
        assert text.count(member + ",") + text.count(member + "}") == 1
        return text.replace(member + ",", f'"{name}": {written},').replace(member + "}", f'"{name}": {written}' + "}")

    base = next(key for key in original if outcome(key)["kind"] == "output")
    data, answer = given(base), outcome(base)
    text = json.dumps(whole(data))
    first = next(name for name in data if fields[name]["type"] == "int" and data[name] is not None)
    member = f'"{first}": {data[first]}'
    assert text.count(member) == 1 and text.count("invoke") == 1

    escaped = lambda word: '"' + "".join(f"\\u{ord(letter):04x}" for letter in word) + '"'
    beside = lambda more: text.replace(member, f"{member}, {more}")
    nested = lambda levels: beside(f'"zz": {"[" * levels}{"]" * levels}')
    wrong = lambda code, name: {"kind": "error", "code": code, "field": name}
    made = {
        "space around and inside": ("\r\n\t " + json.dumps(whole(data), indent=3) + " \r\n", answer),
        "no space at all": (json.dumps(whole(data), separators=(",", ":")), answer),
        "members in another order": (json.dumps({"input": dict(reversed(data.items())), "version": whole(data)["version"], "capability": whole(data)["capability"], "protocol": whole(data)["protocol"]}), answer),
        "a name written with escapes": (text.replace(f'"{first}"', escaped(first)), answer),
        "another version": (json.dumps({**whole(data), "version": "999.0.0"}), UNSUPPORTED),
        "another capability": (json.dumps({**whole(data), "capability": whole(data)["capability"] + "-other"}), UNSUPPORTED),
        "65 levels": (nested(63), None),
        "65 levels of objects": (beside('"zz": ' + '{"a": ' * 62 + "{}" + "}" * 62), None),
        "a repeated name": (text.replace(member, f"{member}, {member}"), None),
        "a repeated name with another value": (text.replace(member, f"{member}, \"{first}\": null"), None),
        "a repeated name written with escapes": (text.replace(member, f"{member}, {escaped(first)}: {data[first]}"), None),
        "a repeated name that is not declared": (beside('"zz": 1, "zz": 1'), None),
        "a repeated name further inside": (beside('"zz": {"a": 1, "a": 2}'), None),
        "two inputs": (text[:-1] + ', "input": ' + json.dumps(data) + "}", None),
        "a byte order mark": ("\ufeff" + text, None),
        "half a surrogate pair": (text.replace("invoke", "\\ud800"), None),
        "the other half of a surrogate pair": (text.replace("invoke", "\\udc00x"), None),
        "the last first half of a surrogate pair": (text.replace("invoke", "\\udbff"), None),
        "the last second half of a surrogate pair": (text.replace("invoke", "\\udfff"), None),
        "a surrogate pair the wrong way round": (text.replace("invoke", "\\ude00\\ud83d"), None),
        "half a surrogate pair in a name": (beside('"\\ud800": 1'), None),
        "bytes that are not UTF-8": (text.replace("invoke", "\udcff"), None),
        "UTF-16": (text.encode("utf-16-le"), None),
        "a comma too many": (text[:-1] + ",}", None),
        "a comma too many inside": (json.dumps(whole(data))[:-2] + ",}}", None),
        "a comma too few": (text.replace(', "input"', ' "input"'), None),
        "a comment": (text + " // comment", None),
        "a comment inside": (text.replace(member, f"/* comment */ {member}"), None),
        "single quotes": (text.replace(f'"{first}"', f"'{first}'"), None),
        "a name without quotes": (text.replace(f'"{first}"', first), None),
        "a line break inside a text": (text.replace("invoke", "in\nvoke"), None),
        "an escape that JSON does not have": (text.replace("invoke", "\\x41"), None),
        "a space that JSON does not have": ("\u00a0" + text, None),
        "two documents": (text + text, None),
        "cut short": (text[:-2], None),
        "nothing": ("", None),
        "a list around it": (f"[{text}]", None),
        "no input": (json.dumps({k: v for k, v in whole(data).items() if k != "input"}), None),
        "Input with a capital": (json.dumps({("Input" if k == "input" else k): v for k, v in whole(data).items()}), None),
        "input that is a list": (json.dumps(whole([data])), None),
        "input that is null": (json.dumps(whole(None)), None),
        "input that is a text": (json.dumps(whole(json.dumps(data))), None),
        "64 levels": (nested(62), wrong("unknown_field", "zz"), INPUT),
        "an undeclared name written with escapes": (beside(f"{escaped(first.upper())}: 1"), wrong("unknown_field", first.upper()), INPUT),
        "an undeclared name outside the basic plane": (beside('"\\ud83d\\ude00": 1'), wrong("unknown_field", "\U0001f600"), INPUT),
        "an integer of 5000 digits": (text.replace(member, f'"{first}": {"9" * 5000}'), wrong("out_of_range", first), INPUT),
        "a negative integer of 5000 digits": (text.replace(member, f'"{first}": -{"9" * 5000}'), wrong("out_of_range", first), INPUT),
        "an exponent that is too large for any number type": (text.replace(member, f'"{first}": 1e400'), wrong("wrong_type", first), INPUT),
    }
    for what, written in (("a number that is not JSON", "NaN"), ("infinity", "Infinity"), ("negative infinity", "-Infinity"), ("a leading zero", f"0{data[first]}"), ("a plus sign", f"+{data[first]}"),
                          ("a number that ends with a point", f"{data[first]}."), ("a number that starts with a point", ".5"), ("a hexadecimal number", "0x10"), ("a number with underscores", "1_000")):
        made[what] = text.replace(member, f'"{first}": {written}'), None
    # Capability and version are compared exactly as well. What the case would have got there is an answer for something else.
    asked = whole(data)
    for what, other in nearly(asked["capability"]).items():
        made[f"the capability {what}"] = json.dumps({**asked, "capability": other}), UNSUPPORTED
    for what, other in other_versions(asked["version"]).items():
        made[f"the version {what}"] = json.dumps({**asked, "version": other}), UNSUPPORTED
    for member in ("capability", "version"):
        made[f"no {member}"] = json.dumps({name: value for name, value in asked.items() if name != member}), NOT_ANSWERED
        made[f"another name for {member}"] = json.dumps({(name.capitalize() if name == member else name): value for name, value in asked.items()}), NOT_ANSWERED
        for what, other in {"null": None, "true": True, "a list": [asked[member]], "an object": {"id": asked[member], "name": asked[member]}, "a number": 1, "a number with a point": 1.0}.items():
            made[f"a {member} that is {what}"] = json.dumps({**asked, member: other}), NOT_ANSWERED
    for name, field in fields.items():
        key = next((key for key in own if outcome(key)["kind"] == "output" and given(key).get(name) is not None), None)
        if field["type"] != "int" or key is None:
            continue
        value = given(key)[name]
        for what, written in ((f"{name} with an exponent", f"{value}e0"), (f"{name} with a capital exponent", f"{value}E+0"), (f"{name} that is whole only after its exponent", f"{value * 10}e-1"),
                              (f"{name} with a fraction of zero", f"{value}.0"), (f"{name} with a fraction that rounds away", f"{value}.00000000000000000001")):
            made[what] = with_number(key, name, written), wrong("wrong_type", name), INPUT
        # -0 is the integer 0, so it means the same where a case has 0, and is too small where 0 is.
        zero = next((key for key in own if given(key).get(name) == 0 and type(given(key)[name]) is int), None)
        if zero:
            made[f"{name} as minus zero"] = with_number(zero, name, "-0"), outcome(zero), INPUT
        elif field["min"] > 0:
            made[f"{name} as minus zero"] = with_number(key, name, "-0"), wrong("out_of_range", name), INPUT
    ready = lambda words: words if isinstance(words, bytes) else words.encode("utf-8", "surrogateescape")
    return {name: (ready(words), expected, *(clause or (READING,))) for name, (words, expected, *clause) in made.items()}
