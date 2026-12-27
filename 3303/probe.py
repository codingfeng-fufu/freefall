import asyncio
import re

from test_guide import guide_brain

a = "inspect 4 5 10 8"
b = "inspect 40 20 30 22"
brain, recorder = guide_brain([f"{a}\n{b}\n{a}\n", f"{a}\n", 'say "OK"\n'])
try:
    result = asyncio.run(brain.run("Explain the fields"))
    assert result.status == "done"
    requests = brain.provider.calls
    counts = [call["images"] for call in requests]
    print("Inspections:", recorder.seen[:4])
    print("Images:", counts)
    context = requests[1]["messages"][1].content
    labels = re.findall(r"Image \d+ shows inspect \([^)]+\)", context)
    print("Labels:", labels)
    assert recorder.seen[:4] == [a, b, a, a]
    assert counts == [1, 3, 2] and len(labels) == 2
finally:
    brain.tasks.close()
