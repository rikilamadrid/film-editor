# Motion design cards

Renderer reference: `references/motion-vocabulary.md`. Components: `references/motion-kit.md`.

## MO1 · Motion system per film (easing and cadence)
- **What:** one enter ease, one exit ease, one settle, one draw speed and one arrival gap per film (the style's `motion`
  block).
- **Defaults:**
  - enter `bezier(0.16,1,0.3,1)` (a fast start, long soft landing);
  - exit `bezier(0.7,0,0.84,0)`;
  - arrival gap 1.5–3 s;
  - draw 2.5 s for routes, 0.4–0.8 s for marks.
- **Why it works:** consistency reads as design; mixed presets read as templates.
- **Leave out when:** never mix bounce eases with documentary seriousness; `outBack` only for small settles (cards,
  badges).

## MO2 · Draw-on lines and routes
- **What:** a stroke grows by its length at constant screen speed, with an optional glowing head and an arrowhead riding
  the tip.
- **Build:** R `path` (`draw`, `start`, `arrow`), geo `routes`; S `pen-draw` with the exact draw duration from the cue
  sheet.
- **Timing:** chart lines 4.5–6 s, routes 2.5–6 s, annotation marks 0.3–0.8 s (WorstWar/Mistake [obs]).

## MO3 · Arrival and settle
- **What:** elements arrive with an ease-out and land with a small settle, on a beat (a music accent or the end of a VO
  phrase).
- **Build:** K components put `land` cues at the settle frame; S `tap`, `paper-land` or `pin`; snap to music accents
  with `music_analysis.py` beats when music leads.
- **Leave out when:** an arrival lands on every beat (MO3 is punctuation, not rhythm).

## MO4 · Creep push on held frames
- **What:** any graphic or photo held over 3 s moves slowly: a 5–15 % push over 8–12 s (WorstWar 0:37 [obs]).
- **Build:** the K default; R camera `zoom` or photo `scale`.
- **Leave out when:** a stillness is the point (a pause, ED7).

## MO5 · Stepped and handmade motion
- **What:** motion updated on twos or threes (`camera.step`), boiling lines (`boil`), and wobble, for a handmade
  journal or archive feel.
- **Use when:** field-notebook and travel-journal identities.
- **Leave out when:** combined with motion blur, or in clean-editorial films.

## MO6 · Continuity of graphics across cuts
- **What:** a graphic element survives a cut. The same map framing returns after footage, a label stays while the B-roll
  changes underneath (Melilla 0:36, a persistent quote line [obs]), or a colour carries from graphic to footage.
- **Build:** N: place the graphic on a track above the cuts; K `map_window` returns to the identical camera.
