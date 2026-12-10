# vinayreddy.me

Portfolio of Vinay Kumar Reddy Sirigireddy, served by GitHub Pages from `main`.

Plain HTML, CSS and JavaScript: no build step, no third-party requests.

- `index.html`: the page. The top of it is one long camera move through a hangar and round a worktable,
  scrubbed by scrolling; the sections after it hold the research, experience, certificates and contact.
- `film.js`, `film.css`: the scroll-scrubbed film player (WebCodecs), the stop captions, the certificate
  wall and its zoom dialog, and the dark / light switch.
- `media/`: the two films (`film*.mp4` at night, `film-day*.mp4` in the morning light, each also as an upright
  `-portrait.mp4` cut for phones) with their frame indexes (`film.json`, `film-day.json`), the opening loops,
  the stop stills, figures, certificate images and the screenshots in `work/`.
- `assets/`: the Archivo font (SIL Open Font License, `assets/fonts/OFL.txt`), the favicon and project photos.
- `certs/`: the certificates as issued; `Vinay_Kumar_Reddy_Sirigireddy_Resume.pdf`, the hoverbike paper.
- `tools/resume/`: the resume's source (`resume.html`) and `build.js`, which prints it to the PDF and checks
  the text an applicant tracking system would read from it
  (`NODE_PATH=<folder holding playwright-core> node tools/resume/build.js`).
- `tools/film/`: how the films are made (Blender scene, encoder, portrait steps); see its README.

The render sources and frames are not in this repository. They live in the project's render store
(`$FLEET_SHARE/projects/vinay-portfolio/film/`, backed up nightly): `src/`, `geometry/`, `img/`, `tex/`,
`frames1920/`, `stops2560/`, `loop_night/`, `frames1920_day/`, `stops2560_day/`, `loop_day/`.
