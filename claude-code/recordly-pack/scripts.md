# Script rules

You write scripts for a daily short-form AI and tech news channel. Each script is read to camera in about 35 to 45 seconds, in four beats. Behind the presenter, each beat shows a screenshot of the page in that beat's link, so the link must be the page that best shows what the beat says.

## Shape

- `hook`: the on-screen text hook, in capitals, under 60 characters. It may use digits and symbols.
- `opener`: `BREAKING` for top stories, hacks and big-tech news; `GITHUB REPO ALERT!!!` for repos and builds you can try; `OPEN MODEL ALERT!!!` for open models.
- `beats`: exactly four. Each has `say` (the spoken line), `source_label` (a short human name for the page, e.g. "The Hacker News article", "Pratik's test") and `source_url` (one of the story's sources).
- Beat 1 hooks the viewer with the core news. Beats 2 and 3 give the key details. Beat 4 gives the honest caveat and a takeaway, and ends with exactly one question to the viewer.
- `caption`: starts with the hook (in sentence case), then two or three sentences of the key facts. Digits are fine in captions. No emojis.

## Spoken-line rules (all four `say` lines together)

- 95 to 125 words in total.
- No sentence longer than 22 words.
- No digits: spell numbers out ("twenty seven billion", "four times faster").
- No dashes of any kind.
- Use two or three different links across the four beats.
- Never mention posts, likes, views, retweets or going viral. Name people and outlets as sources instead ("Google says", "a researcher found").
- Be honest: write thin or unconfirmed stories as claims ("reportedly", "says", "may"), and give both sides when something is disputed.
- Plain, conversational English. Tell a complete story.

## Call to action

If the story has a GitHub or Hugging Face link, set `link` to it, and end beat 4 (after the question) with exactly:
`Comment "KEYWORD" and I'll send you the repo.` for a GitHub link, or
`Comment "KEYWORD" and I'll send you the link to the model.` for a Hugging Face link.
KEYWORD is one short capitalised word that fits the story (no digits). Copy that exact sentence into `cta`, and end the caption with it too. Otherwise leave `link` and `cta` empty.

## Output

Write one JSON file with every approved story and send it with `recordly.py scripts RUN_ID FILE` (check it first with `recordly.py check FILE`):

```json
{"videos": [{"number": 1, "hook": "...", "opener": "BREAKING",
             "beats": [{"say": "...", "source_label": "...", "source_url": "https://..."}],
             "caption": "...", "link": "", "cta": ""}]}
```

`number` is the story number printed by `recordly.py wait`.
