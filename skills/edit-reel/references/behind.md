# The "behind me" style

You cut out, a new background, words that appear as you say them and the key word BEHIND your head, big.
Say it like: "el estilo detrás de mí", "pon las palabras detrás de mí", "behind me style", "change my background and
put big words behind me", or show a reel that does it.

## Tell them first: film it standing, with nothing behind

This style needs it. In their words, short, before you start: "For this look, film standing in front of a plain wall,
with no chair and nothing right behind you, and clothes of a different colour than the wall. Otherwise bits of whatever
is behind you show around your arms. Can you film it like that?" If it was filmed seated or with things behind, say
plainly that it will not look clean and recommend filming it again; edit that take only if they still want to, and say
where it shows flaws (look between the arms and the body, frame by frame).

## Their look, not a house style

Before their first video, ask for **their** brand: text colour, one accent colour and the kind of letters (offer two or
three pairs, shown on a preview of their own frame; their logo colours or website are a good start). Save the answer in
`style.md` and use it in every layout (`color`, `accent`, `big_font`, `font`). The values `behind plan` writes are only
a neutral starting point: never keep them without showing them, so two creators do not end up with the same videos.

## Steps

0. **Frame chest-up before anything.** A 4K take can be cropped closer with no loss: get the face position
   (`reel.py face <take> --json`), scale the 1080x1920 picture by about 1.6 and crop 1080x1920 centred on the face,
   with the top of the head near y=200, at 30 fps. Chairs and legs leave the frame, and the cutout has less to get wrong.
1. **Finish the cut first** (takes chosen, pauses trimmed) and get its words: `reel.py words` or `transcribe` on the
   cut. Check spelling now: words are drawn exactly as written.
2. **Ask for the big words** (suggest 1 per sentence: a number, a result, the twist; two words said in a row, like
   "kung fu", can be one) and let the person choose.
3. `reel.py behind plan out/cut.words.json --big "1.200,seis" -o out/layout.json` prints what is on screen at each
   moment. Show that list in plain words and edit the JSON for what they change.
4. **Preview before rendering**: `reel.py behind render out/cut.mp4 out/layout.json -o out/preview.jpg
   --preview 0,3,6` and look at the sheet (add one moment per big word).
5. Render: same command without `--preview`, `-o out/cut_behind.mp4`. Then sounds, `reel.py level`, `reel.py review`
   and `reel.py face`.

The cutout is kept in `out/<video>.mattes/` and reused while the video does not change, so layout changes are quick.
On an M4 a 8 s clip takes about 30 s the first time. Up to 120 s per clip.

## Backgrounds (`--background`)

| Value | What you get | When |
|---|---|---|
| `blur` (default) | Their own room, out of focus and darker | Most reels: looks real, needs nothing |
| `keep` | The video untouched, the big word slips behind the head | A nice room **and** air above the head (they cannot be moved down; without room the big words go under the chin and it says so) |
| a picture or video file | That place instead of theirs | They bring the picture (or ask you to make one) |

A drawn or illustrated background looks fake next to a real person: prefer a real photo (a dim office or studio at
night with a warm lamp looks premium) or a plain colour. With a new background the person is tinted towards it
(`--light none` to stop) and moved down if the word needs room. No drop shadow is added: it reads as a smudge.

## The look that works

Plain wall, a top that contrasts with it, framed chest-up (crop a 4K take before this step), then a photo with:

```json
"halo": false, "background_blur": 5, "background_dim": 0.9
```

`halo` is the dark edge around the letters (on by default; off on calm backgrounds). `background_blur` and
`background_dim` push a photo back. Big words build up letter by
letter (`"big_entrance": "word"` to bring them in whole); the one at second 0 is whole, so the first frame reads.
On a pale background give captions that cross the body a box: `"caption_box": "1F5FD0", "caption_color": "FFFFFF"`.
**Look where the captions land**: a microphone or hands in front of the chest are common, and the default height
cannot know. Move them with `caption_y` (up to about 1490) and preview again.

Use only photos they may use (their own, or a free-licence site) and keep the source next to the file.

## Make a photo look like a real room

`"camera": true` in the layout (or in one scene) treats a photo backdrop as one shot taken by one lens, so it does not
read as a video-call background: the room is brought nearer and blurred like a lens (not a flat filter), the person
gets the room's warm side light (`"key_side": "left"` if the lamp is on the left), the pale edge of the old wall is
eaten and the same vignette and grain cover both. Leave `background_blur` out; `camera_zoom` (1.45) sets how near the
room comes. Use wide photos of a room with some depth, taken from standing height. Offer it whenever the background is
a photo, and check hands and caps frame by frame.

## The room stays still (unless they ask for movement)

A replaced background does not move: a room that drifts reads as fake. If they ask for movement, offer one of these and
show it: `"background_zoom": 0.08` (only the photo moves slowly), `"scene_punch": 0.05` (a small kick on each change of
backdrop) or `--push 0.04` (slow push-in on everything; it is the default only with `--background keep`).

## Changing the backdrop as they talk

Add `scenes` to the layout: each one starts at a second (use the start of a beat) and lasts until the next. A scene's
`background` is a plain colour (`"#1F4A45"`) or a picture (path next to the layout), and it can carry its own `color`,
`accent`, `caption_color`, `caption_box`, `halo`, `light`, `background_blur`, `background_dim`, `background_zoom`.
`--background` is used before the first scene.

```json
"scenes": [{"start": 0, "background": "office.jpg", "background_blur": 5, "background_dim": 0.82},
           {"start": 1.9, "background": "#A94F34", "color": "FFF3E0", "accent": "FFD36B", "light": "none"},
           {"start": 4.1, "background": "#1F4A45", "light": "none"}]
```

One change per idea, about every 1.5 to 3 seconds. Colours that work: deep green `#1F4A45`, terracotta `#A94F34`,
warm cream `#E9E5DC` (with dark text `1B1F27` and a caption box).

**Offer real places from the start**, not only colours: a mix of two photos of an elegant office (wood, shelves, a
city window) with two or three plain colours looks much richer than colours alone, and photos beat desks full of
screens. Ask for their own pictures, or ask permission to download free-licence ones and note where each came from.

## Effects to offer (pick one or two per reel, each once)

**Words that circle the head** ("las letras girando en mi cabeza", "words around my head"): the opening words travel on
a ring, in front over the forehead and faded behind, the one being said highlighted; then the big word lands.
`reel.py behind plan words.json --big "Matrix" --orbit -o layout.json` marks that beat `"orbit": true` and keeps the
real second of each word. It reads best with 3 to 6 words; said in under a second it flies by, so say so.

**Code rain** ("como en Matrix", "falling code behind me"): a scene with `"background": "code-rain"` puts falling
green code behind them, a glow round their outline and green words. **They keep their own colour: do not tint the
person.** Start it on the second the word that calls for it is said, and start another scene to leave it:

```json
"scenes": [{"start": 0, "background": "office.jpg", "background_blur": 6},
           {"start": 0.94, "background": "code-rain"},
           {"start": 3.03, "background": "studio.jpg", "background_blur": 6}]
```

`rain_color` changes the colour (`"3DFF7A"`); `rim` changes or removes (`false`) the glow, and works on any new
background. Use the rain only when what they say asks for it.

**Their pictures turning round them** ("pantallas girando", "my posts spinning around me"): small cards circle in 3D,
the far ones behind the person and the near ones in front, and at the end they are pulled into the chest with a flash.
Top level of the layout, with 4 to 8 upright pictures (paths next to the layout), 1.5 to 3 s:

```json
"screens": {"start": 2.5, "end": 4.4, "pictures": ["cover1.jpg", "cover2.jpg", "cover3.jpg", "cover4.jpg"]}
```

**Tunnel** ("túnel a toda velocidad", "warp speed", "load it into me"): a scene with `"background": "warp"`: light and
their pictures rush into the space behind them, faster until the next scene starts. `pictures` is optional.

**Breaking glass** ("rompe el fondo", "shatter the background"): `"enter": "shatter"` on a scene breaks whatever was
there before into pieces that fly out and show this one. It suits the last turn of the story.

```json
"scenes": [{"start": 0, "background": "office.jpg", "background_blur": 6},
           {"start": 6.7, "background": "warp", "pictures": ["cover1.jpg", "cover2.jpg"]},
           {"start": 8.2, "background": "studio.jpg", "background_blur": 6, "enter": "shatter"}]
```

**Pictures must be real and theirs** (covers of their reels, their photos, frames of their work). Ask for them; never
fill the cards with drawn mock-ups or other people's content. Add a sound on each turn and look at the frames: the
cards must not cover the face.

## Editing the layout

```json
{"color": "FFFFFF", "accent": "F4C44E", "big_font": "Bebas Neue", "font": "Instrument Serif",
 "beats": [{"start": 0.0, "end": 2.4, "top": [["I", 0.0], ["checked", 0.0]], "big": ["1,200", 0.0],
            "bottom": [["*pages*", 1.56]]}],
 "props": []}
```

A beat is what is on screen at once; each word has the second it appears. `*word*` paints it with the accent colour.
Fonts are names (the project's `fonts/`, else Google Fonts) or file paths.

## A chair, a guitar, a table

The cutout finds people only. Framed chest-up that is what you want. In a wider shot a chair disappears and they
seem to float: add it to `props`: rough polygons in the
1080x1920 frame, refined automatically on one frame of the range. Extract a frame, look at it, write the points:

```json
"props": [{"start": 0, "end": 5.0, "polygons": [[[175,800],[240,628],[700,650],[690,1300],[190,1370]]]}]
```

The camera and the object must hold still; give one entry per take (a chair moves between takes). Preview and adjust.

## When a stretch comes out wrong

Fast hands in front of a chair back are the hardest case: a finger can look soft or a bit of chair can show for a few
frames. Look at every frame of quick gestures (render, then make contact sheets with FFmpeg). To repair a stretch, copy
the `<video>.mattes` folder, paint or replace those grey images (white = person) and render with `--mattes <folder>`.
If it still shows, cut that gesture or film it again, and tell the person.

## Check with your eyes

- Every big word readable: hair over the bottom of an E turns it into an F. Shorter words and more air above the head
  help.
- Hair and fast hands: look at the frames around quick gestures.
- Nothing on the face. Words stay inside Instagram's safe area on their own.

## Filming for it

Camera still, room above the head (about a fifth of the frame), a plain wall behind, and clothes that contrast with
everything behind them. Standing, never in a chair: a dark chair back behind a dark top is what the cutout gets wrong
(little shapes that move by the shoulders and elbows). If it is already filmed like that and the take is 4K, crop
closer until the chair is out of the frame; the edges below the chin are also smoothed on their own.

## Cutout quality

On a Mac it uses Apple's Vision framework (needs the Swift compiler that comes with Xcode Command Line Tools), the
best on hair. On macOS 14+ it combines Apple's person and subject cutouts, which removes the chair behind them. Elsewhere, or with `--engine hyperframes`, it uses the `graphics` module's model: usable, rougher on
hair and slower, and **it keeps a chair back** as part of the person (seen on a real take). Say so before promising
the look; on Windows ask them to film standing, with no chair and nothing right behind them.
