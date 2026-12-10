---
name: oracle
description: When the same step has failed twice (a command, a test, a build), load this BEFORE a third attempt and ask a stronger model what is wrong.
mcp: oracle http://oracle.ai.svc.cluster.local:8080/mcp tools=ask
---
The oracle is a stronger model than you. It answers one question per call and remembers nothing between calls. Use it to get out of a loop, not to do your work.

## When to call it

After two failures on the same step, call `ask` before you try a third time. The same step means the same command, test or build failing for the same reason, even if you changed something small between the tries. Do not make a third attempt first. Do not call it for a first failure, or for something your other skills or a web search answer.

## How to call it

One skill_tool call: server `oracle`, tool `ask`, with three arguments.

- `question`: one or two sentences. What you are trying to do, and what you want to know. Example: "Why does this test fail after I set the env var, and what should I change?"
- `context`: the failing command and its raw output, pasted verbatim. Copy the text exactly as the sandbox returned it. Do not summarise it, do not describe it, do not fix its formatting. Add, below it, what you already tried and the lines of the file the error points at. The oracle sees only what you paste: it cannot see your machine, your files or this conversation.
- `caller`: your own name in lower case (`gwen`, `alice`). The hourly limit is counted per caller.

Keep `context` under 60,000 characters. A longer one is rejected, not cut: keep the command, the first error and the last 100 lines of output, and call again.

## What comes back

The result is plain text: the oracle's answer first, then a line `--- oracle-metadata ---` and one line of JSON (`model`, `cost`, `fusion_used`, `tools_used`, `status`, `duration_s`) saying what served it and what it cost. A call usually takes a few seconds. If `status` is not `completed`, the answer was cut short: say so when you report it.

Then do what the answer says, once, and read the result. If that fails too, you may ask once more with the new command and its new raw output. After two oracle answers on one problem have not fixed it, stop and tell Rick: what you tried, what the oracle said, and the last raw error.

## Limits

- You have 20 calls an hour. Each one costs Rick money. An error that starts with "rate limit" means you have used them: do not retry, work with what you have or tell Rick.
- If the call times out, the oracle was still working on a long answer and the call may still be billed. Do not send the same call again. Tell Rick that the oracle timed out and what you asked.
- Never paste a secret into `question` or `context`: no tokens, keys or passwords. Replace one with `<redacted>` before you paste. Everything you send leaves the lab.
- The answer is advice from a model that could not run anything. Check it against what your machine shows before you report it as fact.
