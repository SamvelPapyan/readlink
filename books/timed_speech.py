"""Generate PCM audio and word timestamps in an isolated eSpeak NG process."""
import base64
import ctypes as c
import io
import json
import sys
import wave


class EventId(c.Union):
    _fields_ = [("number", c.c_int), ("name", c.c_char_p), ("phoneme", c.c_char * 8)]


class Event(c.Structure):
    _fields_ = [
        ("type", c.c_int),
        ("unique_identifier", c.c_uint),
        ("text_position", c.c_int),
        ("length", c.c_int),
        ("audio_position", c.c_int),
        ("sample", c.c_int),
        ("user_data", c.c_void_p),
        ("id", EventId),
    ]


class Voice(c.Structure):
    _fields_ = [
        ("name", c.c_char_p),
        ("languages", c.c_char_p),
        ("identifier", c.c_char_p),
        ("gender", c.c_ubyte),
        ("age", c.c_ubyte),
        ("variant", c.c_ubyte),
        ("reserved", c.c_ubyte),
        ("score", c.c_int),
        ("spare", c.c_void_p),
    ]


Callback = c.CFUNCTYPE(c.c_int, c.POINTER(c.c_short), c.c_int, c.POINTER(Event))
AUDIO_OUTPUT_SYNCHRONOUS = 2
INITIALIZE_DONT_EXIT = 0x8000
CHARS_UTF8 = 1
POSITION_CHARACTER = 1
WORD_EVENT = 1
RATE_PARAMETER = 1


def synthesize(text, language, *, words_only=False):
    engine = c.CDLL("libespeak-ng.so.1")
    engine.espeak_Initialize.argtypes = (c.c_int, c.c_int, c.c_char_p, c.c_int)
    engine.espeak_SetSynthCallback.argtypes = (Callback,)
    engine.espeak_SetSynthCallback.restype = None
    engine.espeak_SetVoiceByProperties.argtypes = (c.POINTER(Voice),)
    engine.espeak_SetParameter.argtypes = (c.c_int, c.c_int, c.c_int)
    engine.espeak_Synth.argtypes = (
        c.c_char_p, c.c_size_t, c.c_uint, c.c_int, c.c_uint, c.c_uint,
        c.POINTER(c.c_uint), c.c_void_p,
    )
    rate = engine.espeak_Initialize(AUDIO_OUTPUT_SYNCHRONOUS, 0, None, INITIALIZE_DONT_EXIT)
    if rate <= 0 or engine.espeak_SetVoiceByProperties(c.byref(Voice(languages=language.encode()))) != 0:
        raise RuntimeError("Speech voice unavailable")
    engine.espeak_SetParameter(RATE_PARAMETER, 145, 0)

    pcm = bytearray()
    words = []
    # eSpeak counts Unicode characters from 1. DOM Range uses UTF-16 offsets from 0.
    offsets = [0]
    for char in text:
        offsets.append(offsets[-1] + (2 if ord(char) > 0xFFFF else 1))

    @Callback
    def receive(samples, sample_count, events):
        if not words_only and samples and sample_count:
            pcm.extend(c.string_at(samples, sample_count * c.sizeof(c.c_short)))
        if events:
            for event in events:
                if event.type == 0:
                    break
                if event.type == WORD_EVENT and 1 <= event.text_position <= len(text):
                    words.append([event.audio_position, offsets[event.text_position - 1]])
        return 0

    engine.espeak_SetSynthCallback(receive)
    utterance = text.encode("utf-8")
    result = engine.espeak_Synth(utterance, len(utterance) + 1, 0, POSITION_CHARACTER, 0, CHARS_UTF8, None, None)
    if result != 0 or (not words_only and not pcm):
        raise RuntimeError("Speech synthesis failed")
    words.sort(key=lambda word: word[0])
    if words_only:
        return words

    output = io.BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(pcm)
    return {
        "audio": base64.b64encode(output.getvalue()).decode("ascii"),
        "words": words,
    }


if __name__ == "__main__":
    text = sys.stdin.buffer.read().decode("utf-8")
    language = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else ""
    if mode == "--text-only":
        result = {"text": text}
    elif mode == "--transcript":
        result = {"text": text, "words": synthesize(text, language, words_only=True)}
    else:
        result = synthesize(text, language, words_only=mode == "--words-only")
    print(json.dumps(result))
