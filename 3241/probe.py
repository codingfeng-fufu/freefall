from test_live import _openai_captions, _reply

full = "I did not send it."
finals = []
for audio in (False, True):
    for partial in ("I did send it.", "", full):
        kind = "response.output_audio_transcript" if audio else "response.output_text"
        ref = dict(response_id="current", item_id="reply", output_index=0, content_index=0)
        events = [dict(type="response.created", response=dict(id="current"))]
        if partial:
            for chunk in (partial[:6], partial[6:]):
                events.append(dict(type=kind + ".delta", delta=chunk, **ref))
        value = {"transcript": full} if audio else {"text": full}
        events.append(dict(type=kind + ".done", **ref, **value))
        reply = dict(id="current", status="completed", output=[_reply(full, audio=audio)])
        events.append(dict(type="response.done", response=reply))
        result = [text for text, final in _openai_captions(events, speak=audio) if final]
        print("Audio" if audio else "Text", repr(partial), "->", result)
        finals.append(result)
assert finals == [[full]] * 6
