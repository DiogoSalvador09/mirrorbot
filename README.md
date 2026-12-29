<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
  <img src="assets/banner-light.svg" width="100%" alt="Mirrorbot. The Discord bot that learns your group and becomes one of you.">
</picture>

<br><br>

![Python](https://img.shields.io/badge/Python-3.11%2B-111111?style=flat-square&logo=python&logoColor=white)
![Discord](https://img.shields.io/badge/for-Discord-111111?style=flat-square&logo=discord&logoColor=white)
![MCP server](https://img.shields.io/badge/includes-MCP%20server-111111?style=flat-square)
![Licence: MIT](https://img.shields.io/badge/licence-MIT-111111?style=flat-square)

</div>

Mirrorbot reads the channels you choose, learns how your group writes, and joins the conversation in that style. One voice, built from the whole group.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/demo-dark.gif">
  <img src="assets/demo-light.gif" width="850" alt="Example conversation: the bot joins a group chat about a tent with a running joke, next to a plain chatbot's generic answer.">
</picture>

<sub>An invented example of what Mirrorbot is designed to do.</sub>

> [!NOTE]
> [Document search](docs-search) is ready to use today. The bot is built and being tested with real models, and its code will be added here next.

## What it does

<table>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/learn-dark.svg"><img src="assets/icons/learn-light.svg" width="40" alt=""></picture></td>
<td><b>Learns the group</b><br>Picks up message length, slang, emoji and running jokes from the whole server.</td>
</tr>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/become-dark.svg"><img src="assets/icons/become-light.svg" width="40" alt=""></picture></td>
<td><b>Becomes one of you</b><br>Replies in the group's own style instead of an assistant's.</td>
</tr>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/remember-dark.svg"><img src="assets/icons/remember-light.svg" width="40" alt=""></picture></td>
<td><b>Remembers</b><br>Brings back shared moments and running jokes when they fit.</td>
</tr>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/join-in-dark.svg"><img src="assets/icons/join-in-light.svg" width="40" alt=""></picture></td>
<td><b>Knows when to talk</b><br>Answers when spoken to, joins a live chat now and then, and stays quiet the rest of the time.</td>
</tr>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/improve-dark.svg"><img src="assets/icons/improve-light.svg" width="40" alt=""></picture></td>
<td><b>Improves</b><br>Uses reactions to learn which replies worked.</td>
</tr>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/local-dark.svg"><img src="assets/icons/local-light.svg" width="40" alt=""></picture></td>
<td><b>Any model you like</b><br>A free one on your own computer by default. Or bring your own key for GPT, Claude, Gemini, Grok, DeepSeek and others.</td>
</tr>
<tr>
<td width="64" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/icons/privacy-dark.svg"><img src="assets/icons/privacy-light.svg" width="40" alt=""></picture></td>
<td><b>Respects people</b><br>Admins choose the channels. Anyone can opt out and be deleted.</td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
  Chat([Group chat]) --> Learn[Learn the style]
  Learn --> Voice[(Group voice)]
  Chat --> Decide{Join in?}
  Decide -->|no| Quiet([Stay quiet])
  Decide -->|yes| Write[Write a reply]
  Voice --> Write
  Memory[(Shared memory)] --> Write
  Write --> Reply([Reply])
  Reply -->|reactions| Voice
```

1. **Measure.** Message length, casing, punctuation, emoji, laughter and slang are counted from real messages, not guessed.
2. **Describe.** A language model turns a sample of the chat into a short portrait of the group. It describes the group, never a person.
3. **Reply.** Each reply uses the portrait, a few real examples and any shared memory that fits.
4. **Adjust.** Replies that get good reactions become examples for the next ones. No model is trained on your messages.

## Privacy

- An admin chooses the channels, and the bot posts a notice before it starts learning.
- Anyone can leave with one command. Their messages are deleted, along with what was learned from them.
- Messages deleted on Discord are deleted from its memory.
- It keeps no profile of any member, and it says it is a bot when asked.

## Document search

[`docs-search`](docs-search) finds passages in a folder of documents by meaning. It runs on your own computer, needs no API key, and connects to Claude through MCP. It comes with tests, measured results and its limits.

```powershell
git clone https://github.com/DiogoSalvador09/mirrorbot
cd mirrorbot\docs-search
py -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\docs-search search --docs sample_docs "Can a guest bring a dog?"
```

## Licence

MIT. Built by [Diogo Salvador](https://github.com/DiogoSalvador09).

<sub>Mirrorbot is an independent project and is not affiliated with Discord.</sub>
