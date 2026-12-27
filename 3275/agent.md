# Development log for Freefall issue #3275

## User instruction

The complete change request for this round was shared across the three fixes. Codex selected the individual issues. The following is the user's original message.

```text
再做几个
```

## Codex implementation notes

The starting point was the public [issue report](https://github.com/walidboulanouar/freefall/issues/3275) by jiangjiangshishi123. The author also submitted the earlier [PR #3276](https://github.com/walidboulanouar/freefall/pull/3276). I implemented this change independently on upstream `f5e19abac1d4d8f6868625b83ff0ccc30ab6e65d`.

I followed the automatic speech selection from serve_notes through make_stt and inspected the outgoing request under an HTTP mock. I split the configured URL, removed a terminal /v1 only from the path and rebuilt the ASR URL. I also preserved the trailing slash of a query value in the shared configuration reader. I added cases covering the root, /v1 with or without a trailing slash, gateway prefixes, similar-looking segments and query strings. The fixture checks one authorized upload and the WAV body.

I ran the same regression test on the base with the updated test file and on `e3cc68cf8af84a5d37f722b910b7b74625bcb6fd`. The recording captures both runs. For the expanded test selection, I used Windows and Python 3.12.16 and 3.13.1. The results are in [the test log](results.txt).
