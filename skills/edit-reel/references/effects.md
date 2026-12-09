# Effects catalogue

Each effect has a plain name and a phrase the person can say. Time effects from the words (`.words.json`): the
second a key word starts. One effect per idea; a reel with an effect every second feels cheap.

| Say | Effect | Command |
|---|---|---|
| "zoom de golpe en *palabra*" / "punch in on *word*" | Instant punch-in on the face, held while the word lands | `reel.py fx zoom <video> -o <out> --at <s> [--dur 0.8] [--amount 1.25] [--face face.json]` |
| "que tiemble en el remate" / "shake on the punchline" | Short camera shake | `reel.py fx shake <video> -o <out> --at <s> [--dur 0.5] [--amount 18]` |
| "congela con disco rayado" / "freeze frame with a record scratch" | The frame freezes (the reel gets longer) with a scratch sound | `reel.py fx freeze <video> -o <out> --at <s> [--hold 1.2] [--sound scratch]` |
| "cámara lenta aquí" / "slow motion here" · "acelera esto" | One stretch at another speed | `reel.py fx speed <video> -o <out> --at <s> --dur <s> --factor 0.5` (or 2) |
| "antes y después" / "before and after" | Before on top, after below, labelled | `reel.py fx split <before> <after> -o <out> [--labels "ANTES,DESPUÉS"] [--dur 4]` |
| "texto que se escribe" / "typewriter text" | A fixed sentence typed letter by letter, then kept | `reel.py text <video> "…" -o <out> --typewriter 2` |
| "letras curvas" / "curvy letters" | Fixed sentence bulged like a fisheye lens | `reel.py text <video> "…" -o <out> --fisheye 0.25` (recipe `templates/recipe-serif-yellow.md`) |
| "acércate al botón / a esta parte de la pantalla" / "zoom into this part of the screen" | Smooth zoom into a box of a screen recording and back out (the tutorial zoom) | `reel.py fx focus <video> -o <out> --at <s> --box x,y,w,h [--dur 2.5]` |
| "mi cara en una burbuja" / "my face in a bubble" | Your face in a round bubble in a corner, over a screen or picture | `reel.py fx bubble <screen> <face> -o <out> [--corner bottom-right] [--tight 0.6]` |
| "pantalla arriba, yo abajo" / "screen on top, me below" | Split: screen recording on top, you below, with your sound | `reel.py fx stack <screen> <me> -o <out>` |
| "ponme delante de esta imagen/web" / "green screen without a green screen" | You cut out, in front of a picture, a webpage capture or a video | `reel.py fx backdrop <me> <picture or video> -o <out>` (module graphics) |
| "barra de progreso" / "progress bar" | A thin bar that fills until the end, above the app's bottom bar | `reel.py fx progress <video> -o <out> [--color F8C300]` |
| "un emoji en *palabra*" / "pop an emoji on *word*" | A 3D (or flat) emoji pops with a small bounce | `reel.py fx emoji <video> -o <out> --at <s> --emoji 💸 [--x --y --size] [--style 2D]` |
| "acércate despacio" / "slow push-in" | A slow, continuous push-in over a sentence (not a jump) | `reel.py fx pushin <video> -o <out> --at <s> [--dur 4] [--amount 1.08]` |
| "un destello al cambiar de tema" / "flash transition" | A quick white flash at a topic change (the rest keeps hard cuts) | `reel.py fx flash <video> -o <out> --at <s>` |
| "se rompió" / "glitch here" | A very short RGB-split glitch (red and blue slide apart), for one broken moment | `reel.py fx glitch <video> -o <out> --at <s> [--dur 0.35] [--amount 22]` |
| "en blanco y negro hasta el remate" / "black and white, then colour" | B&W (or blurred) until the reveal, then colour | `reel.py fx reveal <video> -o <out> --at <s> [--mode bw\|blur]` |
| "look de película" / "film look" | Soft grain and a vignette (aesthetic reels, not tutorials) | `reel.py fx film <video> -o <out>` |
| "mejora la imagen" / "que se vea más profesional" / "make it look better" | Less grain, light and colour fixed from what is measured, sharper, soft vignette; with a before / after picture. Run it on the footage **before** any text or captions | `reel.py fx enhance <video> -o <out> [--strength soft\|normal\|strong] [--compare antes-despues.jpg]` |
| "el estilo detrás de mí" / "behind me style" · "cámbiame el fondo y pon palabras grandes" | You cut out on a new background, words as you say them, the key word behind your head | `reel.py behind plan` + `render` (`references/behind.md`) |
| "las letras girando en mi cabeza" / "words circling my head" | The opening words travel round the head as they are said | `reel.py behind plan … --orbit` (`references/behind.md`) |
| "como en Matrix" / "code rain behind me" | Falling green code behind you, a glow round you, your own colour | scene `"background": "code-rain"` (`references/behind.md`) |
| "pantallas girando" / "my posts spinning around me" | Your own pictures circle you in 3D, behind and in front | `"screens"` in the layout (`references/behind.md`) |
| "túnel a toda velocidad" / "warp speed" | Light and your pictures rush in behind you | scene `"background": "warp"` (`references/behind.md`) |
| "rompe el fondo" / "shatter the background" | The backdrop breaks like glass into the next one | scene `"enter": "shatter"` (`references/behind.md`) |
| "texto detrás de mi cabeza" / "text behind my head" | One big word between the background and the person | `reel.py behind` with `--background keep`; custom graphics: `reel.py cutout` + layers (`references/graphics.md`) |
| "subtítulos palabra por palabra" / "word-by-word captions" | 1–2 words at a time, the spoken one in another colour | `reel.py captions … --words 2 --accent FFD400` |
| "fondo borroso" / "blurred background" (wide video) | The same video blurred behind, filling 9:16 | `ff fit <video> --aspect 9:16 --fit blur` |
| "acércame" / "punch in to chest-up" | A tighter frame from a wide shot | `references/pieces.md` (camera) |

Sounds that go with them (`reel.py sfx --list`): `whoosh` for things that slide in, `pop` for things that appear,
`scratch` with a freeze, `impact` with a zoom or shake on the punchline, `riser` before a reveal.

Drawn marks (a circle, an underline, an arrow drawn over what you point at) are best as a HyperFrames layer: its
blocks include marker highlights, circles and scribbles (`reel.py hf catalog`), timed to the word like any graphic.

**Enhance rule:** it polishes a shot, it does not rescue one. Show the before / after picture and let the person pick the strength. If the shot is dark or noisy, say that light from a window facing them will do more than any filter.

**Glitch rule:** one per reel, 0.2–0.5 s, only on a moment that is really "broken" (an error, a joke where the
video "fails"). Apply it to the clean cut **before** burning captions and the progress bar, or it doubles the
letters. As a transition between topics it cheapens the reel: use `flash` or a hard cut.

Left out on purpose, because they cheapen a talking or teaching reel: VHS and low-res looks, light leaks, 3D cube or spin transitions, cloning yourself, beat-synced speed ramps, an effect on every cut.

## Adding an effect
When the person shows a reel with an effect they want, study it (`reel.py study`, look frame by frame), build it
with ffmpeg-skill or a filter, try it on their footage, and when it works add a row here (or to a recipe) with
its phrase. The catalogue grows with what people ask for.
