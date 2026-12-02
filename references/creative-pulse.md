# Creative pulse

A small, bounded refresh of the creative references, so the library does not go stale and does not grow without end.
`scripts/creative_pulse.py` supports it; the judgement is yours and the director's.

## Invocation

Say "refresh the creative pulse". Nothing else starts it. **No schedule is set up unless the director asks for one.**
If they do, the harness's scheduler can run `python3 scripts/creative_pulse.py status` periodically; it only reports
whether a refresh is due (more than 90 days since the latest dated reference or pulse-log entry) and changes nothing.

- `creative_pulse.py status`: the dates found in `references/creative-library.md`, the reference study and the private
  `~/.film-editor/research/pulse-log.md`, and whether a refresh is due.
- `creative_pulse.py plan`: the worklist, bounded on purpose: **verify 2** existing references still hold, **add at
  most 3** new references from outside the usual circle (documentary, travel, short-form, motion design, cartography,
  music videos, typography, music supervision, sound design), and **turn at most 2** discoveries into technique cards
  (`references/techniques/`) or capabilities (a kit component, a renderer property, a script).
- `creative_pulse.py log --note "..."`: one dated line in the private pulse log. The log never enters the repository.

## Evidence rules

- **Observed [obs]:** you watched it; give the timestamp.
- **Measured [meas]:** a tool or a count produced the number; say which.
- **Inferred [inf]:** your reading of why it works; say it is a guess.
- Every entry is dated. A claim without a date or a label is deleted at the next verify.
- No hoarding: no bookmark lists, no "to watch" piles. An entry says what it does, one moment, and what transfers (or
  that it does not). Reference films are described and measured, never copied: no footage, stills or music.
- When a refresh finds nothing worth a card, say so and log it. An empty pulse is a valid result.

## Enduring principles and passing trends

Enduring principles survive formats: show before you explain, a promise and its payoff, sound that has a job, honest
maps and ambience, rhythm that breathes, restraint. They belong in cards. Passing trends (a transition everyone is
using this year, a font, a preset look) are recorded **as trends, with a date**, and never become a default. A trend
earns a card only when it serves an enduring principle and the card says when to leave it out.
