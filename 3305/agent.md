# Development log for Freefall issue #3305

## User instruction

The complete change request for this round was shared across the three fixes. Codex selected the individual issues. The following is the user's original message.

```text
再修复一些
```

## Codex implementation notes

The starting point was the public [issue report](https://github.com/walidboulanouar/freefall/issues/3305) by jiangjiangshishi123. The author also submitted the earlier [PR #3307](https://github.com/walidboulanouar/freefall/pull/3307). I implemented this change independently on upstream `9c899c04a16f013cac4e5ec325580dcf4c4253e4`.

I reproduced stale task starts in a single Session with synthetic audio, a temporary installation, a stand-in recognizer and mocked downloads. The installer and removal paths are real. When upstream added a separate speech helper, I adapted the patch to reuse _unload and tested closing the old worker on repair and removal. I also simulated same-size replacements with preserved modification time during both load and recognition.

I ran the same regression test on the base with the updated test file and on `314f4c0e5676a97fc5447acf79afedbbb67ce1f6`. The recording captures both runs. For the expanded test selection, I used Windows and Python 3.12.16 and 3.13.1. The results are in [the test log](results.txt).
