// Dumps the six eVTOL layouts' PARAMETRIC geometry (bodies, rotors) as JSON for the Blender film, from eVTOL Sizer's own engine: the same
// runSizing, aircraftGeometry and buildMesh the app uses, with the app case from its
// tools/render3d.mjs. Run from this repo:
//   node tools/film/export-geometry.mjs <path to an eVTOLSizer checkout> <out dir>
import { writeFileSync, readFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const SIZER = resolve(process.argv[2] || '../eVTOLSizer');
const OUT = process.argv[3] || 'film-geometry'; mkdirSync(OUT, { recursive: true });
const load = p => import(pathToFileURL(SIZER + '/' + p).href);
const { runSizing } = await load('src/engine.js');
const { aircraftGeometry } = await load('src/engine/geometry.js');
const { buildMesh, PALETTE } = await load('src/engine/mesh.js');
const CFG = await load('src/engine/configuration.js');
// The app case, copied from eVTOL Sizer tools/render3d.mjs (appCase is not exported there).
const B = { payload:455, range:161, vCruise:67, cruiseAlt:1000, hoverHeight:15.24,
  reserveMinutes:20, LD:8.5, AR:9, eOsw:0.85, taper:0.45, tc:0.15, wingLoadingNm2:1371,
  clCruiseMax:0.9, clDesign:0.55, propDiam:2.37, twRatio:1.3, convTolExp:-6, etaHov:0.74,
  tipSpeed:167.64, etaSys:0.8, rateOfClimb:5.08, climbAngle:5, descentAngle:6,
  climbLDPenalty:0.13, deltaISA:0, sedCell:300, etaBat:0.9, socMin:0.19,
  ewf:0.5, weightModel:"buildup", autoPositionWing:true, targetSM:0.15, fusLen:7.2,
  fusDiam:1.65, vtGamma:45, vtCh:0.45, vtCv:0.032, vtAR:2.5 };

function appCase(key) {
  const d = CFG.CONFIG_DEFAULTS[key];
  const p = { ...B, configType: key, nPropHover: d.nRotors,
    /* SOLVED, not evaluated at a placeholder MTOW. The old call used a
       hardcoded 3175 kg while the aircraft converged elsewhere, leaving the
       disk loading up to 35% off its target - see configuration.js. */
    propDiam: (CFG.solveRotorDiameter(key, { ...B, configType: key, nPropHover: d.nRotors },
      runSizing)?.propDiam) ?? CFG.rotorDiameterFor(key, 3175, d.nRotors),
    vCruise: d.vCruise_ms ?? B.vCruise, LD: d.LD_target ?? B.LD,
    etaHov: d.etaHov ?? B.etaHov, tipSpeed: d.tipSpeed_ms ?? B.tipSpeed,
    twRatio: Math.max(1.30, CFG.oeiThrustMarginFor(key, d.nRotors) ?? 1.30),
    ...(d.wingLoadingNm2 ? { wingLoadingNm2: d.wingLoadingNm2 } : {}),
    ...(d.fusFineness ? { fusLen: +(d.fusFineness * (B.fusDiam ?? 1.65)).toFixed(2) } : {}),
    /* the capsule section, as App.jsx applies it -- without this the
       renderer drew a tube while the app drew a pod */
    ...(d.fusHeightRatio ? { fusHeight: +(d.fusHeightRatio * (B.fusDiam ?? 1.65)).toFixed(2) } : {}) };
  return { ...p, range: 100 + 0.76 * p.vCruise * 20 * 60 / 1000 };
}

const KEYS = ['liftcruise', 'tiltrotor', 'multicopter', 'hybrid', 'hybridPusher', 'sideBySide'];
for (const key of KEYS) {
  const cfg = appCase(key);
  const res = runSizing(cfg);
  const g = aircraftGeometry(cfg, res);
  const out = { key, mtow: res.MTOW, payload: cfg.payload, bodies: g.bodies };
  writeFileSync(`${OUT}/${key}.json`, JSON.stringify(out));
  const kinds = {}; for (const b of g.bodies) kinds[b.kind] = (kinds[b.kind] || 0) + 1;
  console.log(key, 'MTOW', Math.round(out.mtow), JSON.stringify(kinds));
}
