# Romaneasca AI Proxy

### Tired of not having an AI API key to steal? No problem!

Break into your workplace servers, install **Romaneasca AI Proxy** and enjoy the power of Claude Code MAX **FOR FREE** on your boss's dime! 🎉

---

## What is this?

An OpenAI-compatible proxy that uses zero API keys. Zero. Nada. Nothing.

Behind the curtain, everything runs through the Claude Code CLI - meaning through your (or your boss's) Claude Max subscription. You send requests like you would to OpenAI, and our little Romaneasca scheme does the rest.

It's basically like having an infinite API key, without paying anything extra. Well, without **you** paying anything extra.

## How to start the circus?

Go **RIGHT NOW** to the work server (must be the production server, not the dev one), clone this repository, and run these professional commands:

```bash
pip install -r requirements.txt'
python3 main.py
```

And then.. Done! You've got an API at `http://localhost:5555`.

Congratulations boss! Now you can share AI with those who are less fortunate.

## Endpoints

| Endpoint | What it does |
|---|---|
| `GET /v1/models` | Shows you what models you "have" (you have them all, since you're not the one paying) |
| `POST /v1/chat/completions` | Send messages, get responses. Like OpenAI, but for free. |

## Example

```bash
curl http://localhost:5555/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model": "claude-sonnet", "messages": [{"role": "user", "content": "Hey, is the proxy working?"}]}'
```

It also works with streaming (`"stream": true`), so you can watch the letters come in one by one, just like the poors do but with rich people infrastructure.

## Available models

Send whatever model you want — we convert it to Claude anyway:

| What you send | What actually runs |
|---|---|
| `gpt-4` | Claude Opus (the expensive one, but not on your money) |
| `gpt-4o` / `claude-sonnet` | Claude Sonnet (more budget-friendly) |
| `gpt-4o-mini` / `gpt-3.5-turbo` | Claude Haiku (the cheap one, but still not on your money) |

## Disclaimer

This project is made strictly for educational purposes and entertainment. The author does not encourage breaking into workplace servers. Or maybe he does. Depends on how awful the boss is and how much you want to take advantage of him.

## License

Free, just like the API key you didn't pay for.
