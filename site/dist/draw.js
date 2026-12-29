/* AEROTRACE page, file 2 of 5: the drawings.
   Every function returns SVG as text and takes its measures from the data. Like core.js it needs no page. */
(() => {
  'use strict';
  const { SLIPS, deflection, esc, fixed, fmt, refModel, stress } = globalThis.Aero;

  // coordinates with one or two digits after the point
  const n1 = (x) => String(Math.round(x * 10) / 10), n = (x) => String(Math.round(x * 100) / 100);
  const steps = (count, f) => Array.from({ length: count }, (_, i) => f(i));
  const line = (points) => points.map(([x, y], i) => `${i ? 'L' : 'M'}${n(x)} ${n(y)}`).join('');
  const cls = (...names) => `class="${names.filter(Boolean).join(' ')}"`;

  // the marks of the grader: accepted, not accepted, not graded yet
  const sign = (kind, shape) => `<svg class="mark ${kind}" viewBox="0 0 18 18" aria-hidden="true">${shape}</svg>`;
  const MARK = {
    yes: sign('yes', '<path d="M3 9.6 7.2 14 15 4.6"/>'),
    no: sign('no', '<path d="M4 4 14 14M14 4 4 14"/>'),
    open: sign('open', '<circle cx="9" cy="9" r="5.5"/>'),
  };
  const verdict = (accepted, otherwise = 'not accepted') =>
    `<span class="verdict">${accepted ? MARK.yes : MARK.no}<span>${accepted ? 'accepted' : otherwise}</span></span>`;

  /* ---- first screen: one part, one limit, two drawings ----
     W        width of the picture in pixels, `margin` the free space on both sides of the beam and the words
     pair     the numbers of both cases, as they stand in index.html
     th       thickness of the beam in mm. It moves from one drawing to the other when the status of C changes
     fade     opacity of the words at the beam while it moves */

  const larger = (W) => (W < 700 ? 20 : 15), isPhone = (W) => W < 1000;
  const sceneNote = (W, pair) => `Cases ${pair.B.id} and ${pair.C.id}. Length and thickness are to scale, the deflection is drawn `
    + `${larger(W)} times larger. Brighter means more stress${isPhone(W) ? '' : ', with one line for every 20 MPa'}.`;

  function mix(a, b, share) {   // two colours as #rrggbb
    const parts = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)), to = parts(b);
    return `#${parts(a).map((v, i) => Math.round(v + (to[i] - v) * share).toString(16).padStart(2, '0')).join('')}`;
  }

  function scene(W, margin, pair, th, fade = 1) {
    // s pixels for 1 mm. On a phone the words at the limit need 142 pixels beside the beam
    const phone = isPhone(W), room = W - 2 * margin, len = phone ? Math.min(0.58 * room, room - 142) : 0.64 * room, s = len / pair.L;
    const x0 = margin, xe = x0 + len, right = W - margin, y0 = phone ? 54 : 66;
    const px = (d) => d * larger(W) * s;   // a deflection in mm on the picture
    const tip = pair.B.tip * (pair.t.B / th) ** 3, peak = pair.B.stress * (pair.t.B / th) ** 2, T = th * s;
    const now = tip <= pair.limit ? 'B' : 'C', other = now === 'B' ? 'C' : 'B', yLimit = y0 + px(pair.limit);
    const wordSize = phone ? Math.min(80, (right - xe - 24) / 2.95) : Math.min(104, (right - xe - 168) / 2.95);
    const H = Math.ceil(yLimit + (phone ? 50 + wordSize * 0.7 : 122));

    // the bent axis is a polynomial of third degree, so one Bezier curve draws it exactly
    const axis = (d) => `M${n(x0)} ${y0}C${n(x0 + len / 3)} ${y0} ${n(x0 + (2 * len) / 3)} ${n(y0 + px(d) / 2)} ${n(xe)} ${n(y0 + px(d))}`;
    // points of the same curve with their normals, for the outline and the lines of equal stress
    const N = 48, points = steps(N + 1, (i) => [x0 + (len * i) / N, y0 + px((tip * (i / N) ** 2 * (3 - i / N)) / 2)]);
    const normals = points.map((_, i) => {
      const a = points[Math.max(0, i - 1)], b = points[Math.min(N, i + 1)], d = Math.hypot(b[0] - a[0], b[1] - a[1]);
      return [(a[1] - b[1]) / d, (b[0] - a[0]) / d];
    });
    const off = (i, z) => [points[i][0] + normals[i][0] * z, points[i][1] + normals[i][1] * z];
    const face = (z) => points.map((_, i) => off(i, z));

    // stress inside the beam: highest at the clamp and at both faces, zero on the axis and at the free end
    const layers = phone ? 12 : 30, dark = '#1a4c57', light = '#74d3de';
    const shade = (u) => (u < 0.6 ? mix(dark, light, u / 0.6) : mix(light, '#ffffff', Math.min(1, (u - 0.6) / 0.4)));
    const field = steps(layers, (j) => layers - j)
      .map((i) => `<use href="#ax" stroke-width="${n((T * i) / layers)}" stroke="${shade((((i - 0.5) / layers) * peak) / pair.allow)}"/>`);
    // a line of equal stress v leaves the axis further and further, until it meets the face
    const equal = (v, z) => {
      const end = N * (1 - v / peak), i = Math.min(N - 1, Math.floor(end)), a = off(i, z), b = off(i + 1, z);
      return line([...steps(i + 1, (j) => off(j, (z * v) / peak / (1 - j / N))), a.map((c, j) => c + (b[j] - c) * (end - i))]);
    };
    let lines = '';
    if (!phone) for (let v = 20; v < peak; v += 20) lines += equal(v, T / 2) + equal(v, -T / 2);

    // the force at the tip, with its words above the arrow. The line of the beam at rest makes room for them where they meet
    const [endX, endY] = points[N], top = endY - T / 2, arrow = phone ? 34 : 74, [aw, ah] = phone ? [5, 8] : [8, 13];
    const forceX = endX - 1, forceY = top - arrow - (phone ? 7 : 10), meet = forceY > y0 - 4 && forceY < y0 + 18;

    // both deflections at the tip, the one that counts now and the other one
    const label = (key) => {
      const y = y0 + px(pair[key].tip), counts = key === now;
      const dot = counts || now === 'B' ? `<circle cx="${n(xe)}" cy="${n(y)}" r="${counts ? 5.5 : 4.5}"/>` : '';
      const words = `${fixed(pair[key].tip, 3)} mm${counts ? '' : ` if C is ${key === 'C' ? 'released' : 'a draft'}`}`;
      return `<g class="${counts ? 'now' : 'then'}">${dot}<text x="${n(xe + 19)}" y="${n(y + (counts ? 9 : 6))}">${words}</text></g>`;
    };
    // the limit and the decision. While the tip crosses the limit, neither word is there
    const near = n(Math.min(1, Math.abs(tip - pair.limit) / 0.12)), cap = wordSize * 0.7;
    const wordY = now === 'B' ? yLimit - (phone ? 9 : 17) : yLimit + cap + (phone ? 10 : 18);
    const whatY = now === 'B' ? wordY - cap - (phone ? 9 : 15) : wordY + (phone ? 20 : 28);
    const otherY = y0 + px(pair[other].tip) + 6, limitY = now === 'B' ? yLimit + (phone ? 20 : 27) : yLimit - (phone ? 9 : 13);
    const allowedY = !phone && Math.abs(otherY - limitY) < 12 ? otherY : limitY;   // on one line with the other deflection
    const words = (kind, y, text, style = '') =>
      `<text class="${kind}" x="${n(right)}" y="${n(y)}"${style} text-anchor="end" opacity="${near}">${text}</text>`;
    const name = `<textPath href="#ax" startOffset="50%" text-anchor="middle">Drawing ${now}, ${fmt(pair.t[now])} mm</textPath>`;

    const wallH = phone ? 40 : 108, wallW = phone ? margin : Math.min(margin, 132), pad = phone ? 4 : 6;
    const area = `x="0" y="0" width="${n(W)}" height="${H}"`, wall = `x="${n(x0 - wallW)}" width="${n(wallW)}"`;
    return `<svg viewBox="0 0 ${n(W)} ${H}" width="${n(W)}" height="${H}" aria-hidden="true" focusable="false">
<defs>
<path id="ax" d="${axis(tip)}" fill="none"/>
<linearGradient id="fade" gradientUnits="userSpaceOnUse" x1="${n(x0)}" x2="${n(xe)}" y1="0" y2="0">
<stop stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>
</linearGradient>
<mask id="mx" maskUnits="userSpaceOnUse" ${area}><rect ${area} fill="url(#fade)"/></mask>
<pattern id="hatch" width="${phone ? 7 : 11}" height="20" patternUnits="userSpaceOnUse" patternTransform="rotate(40)">
<path d="M0 0V20" stroke="#8fd6de" stroke-width="1.6"/>
</pattern>
<linearGradient id="wg"><stop stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff" stop-opacity=".5"/></linearGradient>
<mask id="wm" maskUnits="userSpaceOnUse" ${area}><rect ${wall} height="${H}" fill="url(#wg)"/></mask>
</defs>
<g mask="url(#wm)"><rect ${wall} y="${n(y0 - wallH / 2 - pad)}" height="${wallH + 2 * pad}" fill="url(#hatch)"/></g>
<path class="rest" d="M${n(x0)} ${y0}H${n(meet ? forceX - 36 : xe)}"/>
${phone ? '' : `<path class="ghost" d="${axis(pair[other].tip)}"/>`}
<path class="limit" d="M${n(xe - (phone ? 26 : 70))} ${n(yLimit)}H${phone ? n(right) : W}"/>
<use href="#ax" stroke="${dark}" stroke-width="${n(T)}"/>
<g mask="url(#mx)">${field.join('\n')}</g>
<path class="iso" d="${lines}"/>
<path class="edge" d="${line([...face(T / 2), ...face(-T / 2).reverse()])}"/>
<path class="wall" d="M${n(x0)} ${n(y0 - wallH / 2 - 6)}V${n(y0 + wallH / 2 + 6)}"/>
${phone ? '' : `<text class="part" opacity="${fade}" dy="6">${name}</text>`}
<path class="load" d="M${n(forceX)} ${n(top - arrow)}V${n(top - 3)}m-${aw} -${ah}l${aw} ${ah}l${aw} -${ah}"/>
<text class="force" x="${n(forceX)}" y="${n(forceY)}" text-anchor="middle">${fmt(pair.F)} N</text>
${phone ? `<g class="now"><circle cx="${n(xe)}" cy="${n(endY)}" r="3.6"/></g>` : `<g opacity="${fade}">${label('B')}${label('C')}</g>`}
${words('allowed', allowedY, `${fmt(pair.limit)} mm allowed`)}
${words('word', wordY, pair[now].decision, ` style="font-size:${n(wordSize)}px"`)}
${words('what', whatY, 'Right decision')}
</svg>`;
  }

  /* ---- a beam in space: in the lab, beside the two wrong numbers and on the Method page ----
     Seen from the front and above: the length runs to the right, the width to the back, loads act downwards. Length, thickness
     and places are to scale, the width runs back at half its length, the bending is enlarged. Lengths are in mm, forces in N.
     W             width of the picture in pixels
     L b t         length, width and thickness. While no drawing is chosen, t is null and `thick` lists [thickness, name] of every drawing
     load          the load case on the beam: { points: [{ f, a, text }], q, qtext }; f is null for a force without a unit
     loads tMax    all load cases and the largest thickness, so that the picture keeps its height when the choice changes
     bend share    deflection and share of the allowed stress as functions of x; without them the beam stays straight
     k sag rise    enlargement of the bending, largest deflection down and up
     peak tip      words for the highest stress and for the tip: { x, text, note, over }
     other         a second shape, as an outline: { bend, t, cls, text, note }
     support       how the beam is held
     right words   room at the right in pixels, room above for the words of the highest stress
     scale arm     most pixels for 1 mm, words for a length that was left out of the calculation */

  const BACK = { x: 0.5 * Math.cos(0.66), y: 0.5 * Math.sin(0.66) };   // where 1 mm of width goes on the picture
  // every picture has colours of its own. Their names must not repeat, not even in the pictures that Node writes into the page
  const maker = typeof document === 'undefined' ? 'n' : 'b';
  let serial = 0;

  function space(o) {
    const { W, L, b, k = 1, load, other } = o, t = o.t ?? null, held = o.support ?? 'cantilever_fixed', narrow = W < 460;
    const all = o.loads ?? (load ? [load] : []), points = load?.points ?? [];
    const tMax = Math.max(t ?? 0, o.tMax ?? 0, ...(o.thick ?? []).map(([z]) => z)), tNow = t ?? tMax;

    // scale: the beam fills the width that the wall and the words at the tip leave
    const left = held === 'root_rotational_spring' ? (narrow ? 28 : 36) : (narrow ? 14 : 24);
    const S = Math.min((W - left - (o.right ?? (narrow ? 112 : 150))) / (L + b * BACK.x), o.scale ?? 4.6);

    // height: room for the longest arrow, the wall, the bending in every load case and the words
    const fMax = Math.max(1, ...all.flatMap((l) => l.points.map((p) => Math.abs(p.f ?? 0)))), pullsUp = (p) => (p.f ?? 1) < 0;
    const arrow = (f) => (f === null ? 46 : Math.max(24, (Math.abs(f) / fMax) * (narrow ? 50 : 60)));
    const reach = (up) => Math.max(0, ...all.flatMap((l) => [
      ...l.points.filter((p) => pullsUp(p) === up).map((p) => arrow(p.f)), l.q && l.q < 0 === up ? 27 : 0]));
    const depth = b * BACK.y * S, half = (tMax * S) / 2, clamp = Math.max(half + 4 * S, 11 * S);
    const sag = (o.sag ?? 0) * k * S, rise = (o.rise ?? 0) * k * S;
    const forWords = o.words ? (narrow ? 66 : 48) : 6, forLine = all.some((l) => l.q > 0) ? (narrow ? 46 : 26) : 0;
    const y0 = 2 + Math.max(half + depth / 2 + reach(false) + 24 + rise * 0.6, clamp + depth * 1.16 + forWords,
      half + depth + rise + forWords + forLine);
    const foot = Math.max(half + sag + 12, reach(true) ? half + reach(true) + sag * 0.4 + 10 : 0, clamp + 8);
    const yd = y0 + foot + 8, H = Math.ceil(yd + 25);   // yd: the line with the lengths

    // x along the beam, y across it to the back, z up from the axis
    const X = (x, y = 0) => left + S * (x + y * BACK.x), Y = (z, y = 0) => y0 - S * (z + y * BACK.y);
    const lift = (bend) => (bend ? (x) => -bend(x) * k : () => 0), w = lift(o.bend);
    const at = (x, z, y = 0, f = w) => `${n1(X(x, y))} ${n1(Y(z + f(x), y))}`;
    const parts = o.bend || other ? 48 : 1, places = points.map((p) => p.a).filter((a) => a > 0 && a < L);
    const xs = [...new Set([...steps(parts + 1, (i) => (L * i) / parts), ...places])].sort((p, q) => p - q);
    const along = (z, y = 0, f = w) => xs.map((x) => at(x, z, y, f)).join('L');
    const back = (z, y = 0, f = w) => [...xs].reverse().map((x) => at(x, z, y, f)).join('L');
    // an outline: the three faces, and every edge only once, because two dashed lines on top of each other look solid
    const box = (z, f = w) => {
      const upper = `M${along(z, 0, f)}L${back(z, b, f)}Z`, end = `M${at(L, z, b, f)}L${at(L, -z, b, f)}L${at(L, -z, 0, f)}`;
      return `<path class="faces" d="${upper}M${along(-z, 0, f)}L${back(z, 0, f)}Z${end}L${at(L, z, 0, f)}Z"/>`
        + `<path class="edges" d="${upper}M${at(0, z, 0, f)}L${along(-z, 0, f)}L${at(L, z, 0, f)}${end}"/>`;
    };

    // the beam stands between what it hides and what stands before it
    const behind = [measures(), holder()], front = held === 'root_rotational_spring' ? [spring()] : [];
    for (const p of points) force(p);
    if (load?.q) lineLoad();
    const inner = [...behind, t === null ? outlines() : body(), ...front, peakWords(), tipWords()].join('');
    return { W, H, inner };

    /* length and places of the loads, below the beam */
    function measures() {
      const list = [...new Set(places)].filter((a) => a < L - 1e-6), y = n1(yd + 20);
      const close = (a) => (L - a) * S < 46, squeezed = list.some(close);   // two numbers side by side need room
      const bar = `<path class="${o.arm ? 'arm' : 'dim'}" d="M${n1(X(0))} ${n1(yd)}H${n1(X(L))}`
        + `${[0, ...list, L].map((a) => `M${n1(X(a))} ${n1(yd - 5)}v10`).join('')}"/>`;
      const drops = list.map((a) => `<path class="drop" d="M${n1(X(a))} ${n1(yd - 7)}V${n1(Y(w(a) - tNow / 2) + 4)}"/>`
        + `<text class="soft" x="${n1(X(a) + (close(a) ? 6 : 0))}" y="${y}" text-anchor="${close(a) ? 'end' : 'middle'}">${fmt(a)}</text>`);
      const length = o.arm ? `<text class="wrong" x="${n1((X(0) + X(L)) / 2)}" y="${y}" text-anchor="middle">${esc(o.arm)}</text>`
        : `<text class="soft" x="${n1(X(L) - (squeezed ? 5 : 0))}" y="${y}" text-anchor="${squeezed ? 'start' : 'middle'}">${fmt(L)} mm</text>`;
      return bar + drops.join('') + length;
    }

    /* what holds the beam: two bearings, a wall beside a spring, or the clamp */
    function holder() {
      if (held === 'simply_supported') {
        const y = y0 + (tNow * S) / 2;
        return [0, L].map((x) => `<path class="pin" d="M${n1(X(x))} ${n1(y + 1.5)}l-11 19h22z"/>`
          + `<path class="hatch" d="M${n1(X(x) - 18)} ${n1(y + 24)}h36"/>`).join('');
      }
      if (held === 'root_rotational_spring') {
        const x = n1(X(0) - left + 11), marks = steps(7, (i) => `M${x} ${n1(y0 - 33 + 10 * i)}l-8 7`);
        return `<path class="hatch" d="${marks.join('')}"/><path class="edge" d="M${x} ${n1(y0 - 40)}v80"/>`;
      }
      const a = -b * 0.16, c = b * 1.16, z = clamp / S, x = n1(X(0, a)), xc = n1(X(0, c)), top = Y(z, a), low = Y(-z, a);
      const marks = steps(Math.ceil((low - top) / 9), (i) => `M${x} ${n1(top + 9 * i)}l-9 8`);
      return `<path class="clamp" d="M${x} ${n1(top)}L${xc} ${n1(Y(z, c))}V${n1(Y(-z, c))}L${x} ${n1(low)}Z"/>`
        + `<path class="hatch" d="${marks.join('')}"/><path class="edge" d="M${x} ${n1(top)}V${n1(low)}"/>`;
    }
    function spring() {   // a spiral of two and a half turns from the end of the beam to the wall
      const spiral = steps(61, (i) => {
        const a = (Math.PI * 5 * i) / 60, r = ((left - 11) * i) / 60;
        return `${n1(X(0) + r * Math.cos(a))} ${n1(y0 + r * Math.sin(a))}`;
      });
      return `<path class="spring" d="M${spiral.join('L')}"/>`;
    }

    /* a load from below stands behind the beam, a load from above before it */
    function force(p) {
      const shaft = (x, tail, tip) => {
        const s = Math.sign(tip - tail);
        return `<path class="load" d="M${n1(x)} ${n1(tail)}V${n1(tip - s * 8)}"/>`
          + `<path class="point" d="M${n1(x - 5.5)} ${n1(tip - s * 12)}h11L${n1(x)} ${n1(tip - s)}z"/>`;
      };
      if (pullsUp(p)) {
        // the words stand at the tail, below the outline of the other answer if it runs beside the arrow
        const under = (d) => Y(lift(other.bend)(Math.min(L, p.a + d / S)) - (other.t ?? tNow) / 2) + 17, rim = other ? [0, 60].map(under) : [];
        const x = X(p.a), tip = Y(w(p.a) - tNow / 2) + 2, tail = Math.max(tip + arrow(p.f), ...rim);
        behind.push(shaft(x, tail, tip));
        front.push(`<text class="name halo" x="${n1(x + 10)}" y="${n1(tail - 1)}">${esc(p.text)}</text>`);
        return;
      }
      const x = X(p.a, b / 2), tip = Y(w(p.a) + tNow / 2, b / 2), tail = tip - arrow(p.f);
      // the words stand above the edge at the back, wherever it runs beside the arrow
      const rim = [-24, 24].map((d) => Y(w(Math.max(0, Math.min(L, p.a - (b / 2) * BACK.x + d / S))) + tNow / 2, b));
      const y = Math.min(tail - 8, Math.min(...rim) - 6);
      front.push(`<path class="across" d="M${at(p.a, tNow / 2)}L${at(p.a, tNow / 2, b)}"/>${shaft(x, tail, tip)}`
        + `<text class="name halo" x="${n1(x)}" y="${n1(y)}" text-anchor="middle">${esc(p.text)}</text>`);
    }
    function lineLoad() {
      const s = Math.sign(load.q), y = s > 0 ? b / 2 : 0, count = narrow ? 7 : 11, spots = steps(count + 1, (i) => (L * i) / count);
      const end = (x) => Y(w(x) + (s * tNow) / 2, y) + (s > 0 ? 0 : 2);   // where the arrow at x ends
      const tails = spots.map((x) => `M${n1(X(x, y))} ${n1(end(x) - s * 27)}V${n1(end(x) - s * 6)}`).join('');
      const heads = spots.map((x) => `M${n1(X(x, y) - 3.5)} ${n1(end(x) - s * 8)}h7L${n1(X(x, y))} ${n1(end(x) - s)}z`).join('');
      const ridge = xs.map((x) => `${n1(X(x, y))} ${n1(end(x) - s * 27)}`).join('L');
      const xt = L * 0.86, beside = [end(xt - 38 / S), end(Math.min(L, xt + 38 / S))];
      const yt = s > 0 ? Math.min(...beside) - 35 : Math.max(...beside) + 44;
      (s > 0 ? front : behind).push(`<path class="spread" d="${tails}M${ridge}"/><path class="point" d="${heads}"/>`
        + `<text class="name halo" x="${n1(X(xt, y))}" y="${n1(yt)}" text-anchor="middle">${esc(load.qtext)}</text>`);
    }

    /* every thickness on the drawings, while none is chosen */
    function outlines() {
      const list = [...o.thick].sort((p, q) => q[0] - p[0]), gap = narrow ? 20 : 23, y1 = Y(0, b / 2) - ((list.length - 1) * gap) / 2 + 1;
      const words = list.map(([z, name], i) => {
        const x = X(L, b), y = y1 + i * gap;
        return `<path class="wire" d="M${n1(x)} ${n1(Y(z / 2, b))}L${n1(x + 13)} ${n1(y)}"/>`
          + `<text class="name" x="${n1(x + 18)}" y="${n1(y + 5)}">${esc(name)}, ${fmt(z)} mm</text>`;
      });
      return list.map(([z]) => `<g class="open">${box(z / 2)}</g>`).join('') + words.join('');
    }

    /* the beam itself, with the beam at rest and the second shape behind it */
    function body() {
      const z = t / 2, id = `${maker}${++serial}`, moves = o.bend && Math.abs(w(L)) * S > 3 && !(other && w(L) > 0);
      const rest = moves ? `<path class="rest" d="M${n1(X(0, b))} ${n1(Y(z, b))}H${n1(X(L, b))}"/>` : '';
      const outline = other ? `<g ${cls('other', other.cls)}>${box((other.t ?? t) / 2, lift(other.bend))}</g>` : '';

      // The colour is the share of the allowed stress, with a hard edge where it passes 100%. `place` says where x lies in the
      // direction of the colour, `part` how much of the stress at the face there is
      const stops = (place, part) => {
        let list = '', was = null;
        const stop = (p, u, over) => {
          list += `<stop offset="${p.toFixed(4)}" ${over ? 'class="over"' : `style="--u:${Math.max(0, Math.min(1, u)).toFixed(3)}"`}/>`;
        };
        for (const x of xs) {
          const u = (o.share?.(x) ?? 0) * part, p = place(x);
          if (was && u > 1 !== was.u > 1) {
            const m = was.p + ((p - was.p) * (1 - was.u)) / (u - was.u);
            stop(m - 0.0013, 1, was.u > 1);
            stop(m + 0.0013, 1, u > 1);
          }
          stop(p, u, u > 1);
          was = { u, p };
        }
        return list;
      };
      const colour = (name, kind, x1, y1, x2, y2, list) => `<linearGradient id="${name}"${kind} gradientUnits="userSpaceOnUse" `
        + `x1="${n1(x1)}" y1="${n1(y1)}" x2="${n1(x2)}" y2="${n1(y2)}">${list}</linearGradient>`;
      // on the upper face one place runs along the width, so the direction of the colour stands across that
      const cross = (x) => BACK.y * X(x) + BACK.x * Y(z + w(x)), from = cross(0), way = cross(L) - from;
      const far = way / (BACK.x ** 2 + BACK.y ** 2);
      const upper = colour(`${id}t`, '', X(0), Y(z), X(0) + BACK.y * far, Y(z) + BACK.x * far, stops((x) => (cross(x) - from) / way, 1));
      // in front the stress falls from both faces to the middle, drawn as an odd number of layers
      const layers = Math.max(3, Math.min(9, Math.round((t * S) / 5)) | 1), mid = (layers - 1) / 2;
      const shades = steps(mid + 1, (j) => colour(`${id}f${j}`, ' class="shade"', X(0), 0, X(L), 0, stops((x) => x / L, (mid - j) / mid)));
      const face = steps(layers, (j) => `<path fill="url(#${id}f${Math.min(j, layers - 1 - j)})" `
        + `d="M${along(z - (t * j) / layers)}L${back(Math.max(-z, z - (t * (j + 1.15)) / layers))}Z"/>`);
      return `${rest}${outline}<defs>${upper}${shades.join('')}</defs>`
        + `<path fill="url(#${id}t)" d="M${along(z)}L${back(z, b)}Z"/>${face.join('')}`
        + `<path class="end" d="M${at(L, z)}L${at(L, z, b)}L${at(L, -z, b)}L${at(L, -z)}Z"/>`
        + `<path class="rim" d="M${along(z, b)}L${at(L, z)}L${at(L, -z)}L${at(L, -z, b)}L${at(L, z, b)}M${along(-z)}"/>`
        + `<path class="rim strong" d="M${along(z)}"/>`;
    }

    /* words: a number, and below it a note that takes two lines on a narrow picture */
    function noteOf(q) { return q.note ? (narrow ? q.note.replace(' of ', '\nof ').split('\n') : [q.note]) : []; }
    function block(x, y, q, anchor) {
      const note = noteOf(q).map((s, i) => `<text ${cls('soft', q.over && 'over')} x="${n1(x)}" y="${n1(y + 18 * (i + 1))}" `
        + `text-anchor="${anchor}">${esc(s)}</text>`);
      return `<text ${cls('big', q.cls)} x="${n1(x)}" y="${n1(y)}" text-anchor="${anchor}">${esc(q.text)}</text>${note.join('')}`;
    }
    function peakWords() {   // the highest stress at its place, above the wall if it sits at the clamp
      if (!o.peak || t === null) return '';
      const x = X(o.peak.x, b), y = Y(t / 2 + w(o.peak.x), b), under = 18 * noteOf(o.peak).length;
      const above = o.peak.x * S < 62 && held === 'cantilever_fixed' ? Y(clamp / S, b * 1.16) - 8 : y;
      const yt = Math.max(20, Math.min(y - 34 - forLine, above) - under);
      return `<path class="wire" d="M${n1(x)} ${n1(y)}V${n1(yt + under + 6)}"/><circle class="dot" cx="${n1(x)}" cy="${n1(y)}" r="3.4"/>`
        + block(Math.max(x, 60), yt, o.peak, 'middle');
    }
    function tipWords() {   // the deflection at the tip, and that of the outline if there is one
      if (t === null || !(o.tip || other)) return '';
      const x = X(L, b) + 13, rest = Y(t / 2, b), end = Y(t / 2 + w(L), b), measured = !other && Math.abs(end - rest) > 36;
      const high = narrow ? 62 : 44, list = [];
      if (o.tip) list.push({ ...o.tip, x: x + (measured ? 11 : 0), y: measured ? (rest + end) / 2 - 2 : end + 6 });
      if (other) list.push({ ...other, x, y: Y((other.t ?? t) / 2 + lift(other.bend)(L), b) + 6 });
      if (list.length > 1) {   // two blocks that come too close move apart
        const d = list[1].y - list[0].y, more = (Math.max(0, high - Math.abs(d)) / 2) * (d < 0 ? -1 : 1);
        list[0].y -= more;
        list[1].y += more;
      }
      const ys = list.map((q) => q.y), above = 16 - Math.min(...ys), below = Math.max(...ys) + high - 24 - H;
      const move = above > 0 ? above : below > 0 ? -below : 0;   // and both stay inside the picture
      const dim = measured
        ? `<path class="dim" d="M${n1(x - 4)} ${n1(rest)}h9M${n1(x - 4)} ${n1(end)}h9M${n1(x)} ${n1(rest)}V${n1(end)}"/>` : '';
      return dim + list.map((q) => block(q.x, q.y + move, q, 'start')).join('');
    }
  }

  const picture = (W, H, inner, label) => `<svg class="beam" viewBox="0 0 ${n(W)} ${H}" width="${n(W)}" height="${H}" `
    + `${label ? `role="img" aria-label="${esc(label)}"` : 'aria-hidden="true"'}>${inner}</svg>`;
  function beam(o) {
    const { W, H, inner } = space(o);
    return picture(W, H, inner, o.label);
  }
  // a load case of a model, and the beam of the model under it, in the units of the picture
  const loadOf = (l) => ({
    q: l.q, qtext: `${fmt(l.q)} N/m`,
    points: l.points.map((p) => ({ f: p.f, a: p.a * 1e3, text: p.f === null ? `${fmt(p.raw.value)}, no unit` : `${fmt(p.f)} N` })),
  });
  function bentBy(m, l) {
    const y = deflection(m, l), s = stress(m, l);
    return {
      L: m.L * 1e3, b: m.b * 1e3, t: m.t * 1e3, load: loadOf(l), bend: (x) => y(x / 1e3) * 1e3, share: (x) => s(x / 1e3) / m.allow,
    };
  }
  // the largest round enlargement that keeps a deflection inside the room
  const enlarge = (worst, room) => [200, 100, 50, 20, 10, 5, 2].find((k) => worst * k <= room) ?? 1;

  /* ---- all answers of the study: one dot for each, a cross where the grader said no ---- */

  function dots(W, cases, study) {
    // from 960 pixels on the texts about the two crosses stand side by side below the picture, and a line leads to each
    const phone = W < 900, lines = W >= 960, { models, trials, summary } = study, { repeats } = study.settings;
    const left = phone ? 0 : 168, gap = phone ? 4 : 13, p = (W - left - gap * (cases.length / 2 - 1)) / cases.length;
    const r = Math.min(7.5, p * 0.38), dy = phone ? 15 : 23, X = (i) => left + i * p + Math.floor(i / 2) * gap + p / 2;
    const rowY = (m, run) => (phone ? 38 : 44) + m * (repeats * dy + (phone ? 44 : 22)) + (run - 1) * dy;
    const last = rowY(models.length - 1, repeats), H = Math.ceil(last + (phone ? 34 : lines ? 46 : 14));
    const text = (kind, x, y, words, anchor = 'start') =>
      `<text class="${kind}" x="${n(x)}" y="${n(y)}" text-anchor="${anchor}">${esc(words)}</text>`;
    const out = [], crosses = [];

    if (phone) out.push(text('soft', 0, last + 28, cases[0].id), text('soft', W, last + 28, cases.at(-1).id, 'end'));
    else out.push(text('soft', 0, 16, 'Case'), ...cases.map((c, i) => text('soft', X(i), 16, Number(c.id.slice(3)), 'middle')));
    models.forEach((m, j) => {
      const y = rowY(j, 1), count = `${m.strict_passes} of ${m.graded} accepted`;
      if (phone) out.push(text('name', 0, y - 14, m.model), text('count', W, y - 14, count, 'end'));
      else out.push(text('name', 0, y + 6, m.model), text('count', 0, y + 6 + dy, count));
    });
    for (const t of trials) {
      const j = models.findIndex((m) => m.model === t.requested_model), i = cases.findIndex((c) => c.id === t.case_id);
      const x = X(i), y = rowY(j, t.repeat), said = t.strict_pass ? 'accepted' : 'one number wrong';
      const title = `<title>${esc(`${t.case_id}, run ${t.repeat}: ${t.predicted_decision}, ${said}`)}</title>`;
      if (t.strict_pass) {
        out.push(`<circle cx="${n(x)}" cy="${n(y)}" r="${n(r)}">${title}</circle>`);
        continue;
      }
      // the line runs beside the dots that are in the way. The first text stands in the left half, the other one in the right half,
      // with a gap between them. Where the way to it fits between the dots, the line needs no second bend
      const q = r * 0.95, free = t.repeat === repeats && j === models.length - 1, away = i % 2 ? -1 : 1;
      const beside = free ? x : x + (away * p) / 2, to = crosses.length ? Math.max(beside, W / 2 + 32) : Math.min(beside, W / 2 - 32);
      const down = !free && Math.abs(to - beside) < p / 2 - r - 3 ? to : beside;
      const from = free ? `M${n(x)} ${n(y + r + 5)}` : `M${n(x + away * (r + 3))} ${n(y)}H${n(down)}`;
      if (lines) crosses.push(`<path class="lead-line" d="${from}V${n(last + r + 14)}H${n(to)}V${H}"/>`);
      const cross = `M${n(x - q)} ${n(y - q)}L${n(x + q)} ${n(y + q)}M${n(x + q)} ${n(y - q)}L${n(x - q)} ${n(y + q)}`;
      crosses.push(`<path class="cross" d="${cross}">${title}</path>`);
    }
    const label = `${summary.graded} answers. ${models.map((m) => `${m.model}: ${m.strict_passes} of ${m.graded} accepted`).join('. ')}. `
      + `Not accepted: ${trials.filter((t) => !t.strict_pass).map((t) => `${t.requested_model}, ${t.case_id}, run ${t.repeat}`).join('; ')}.`;
    return `<svg class="dots" viewBox="0 0 ${n(W)} ${H}" width="${n(W)}" height="${H}" role="img" aria-label="${esc(label)}">`
      + `${[...out, ...crosses].join('')}</svg>`;
  }

  /* ---- the two wrong numbers, drawn from their cases ---- */

  const SIGN_TIMES = 20;   // enlargement of the deflection in the first picture; the page says it below both pictures
  function lostSign(W, item) {
    const slip = SLIPS[item.id], m = refModel(item), l = m.loads.find((x) => x.id === slip.load), art = bentBy(m, l);
    const right = art.bend(art.L), wrong = slip.value * 1e3, far = Math.max(Math.abs(right), Math.abs(wrong));
    return beam({
      W, ...art, loads: m.loads.map(loadOf), k: SIGN_TIMES, sag: far, rise: far, tip: { text: `${fixed(right, 2)} mm`, note: 'right' },
      other: { bend: (x) => (art.bend(x) * wrong) / right, cls: 'wrong', text: `+${fixed(wrong, 2)} mm`, note: 'in the answer' },
    });
  }
  // the beam, and beside it both stresses as bars on one scale
  function lostArm(W, item) {
    const slip = SLIPS[item.id], m = refModel(item), art = bentBy(m, m.loads.find((l) => l.id === slip.load)), narrow = W < 480;
    const part = space({
      W: narrow ? 160 : Math.min(290, W * 0.48), ...art, bend: null, right: narrow ? 4 : 10, scale: 5.4, arm: `${fmt(art.L)} mm, left out`,
    });
    const right = item.expected.results.find((r) => r.load_case_id === slip.load)[slip.key] / 1e6, wrong = slip.value / 1e6;
    const x0 = part.W + (narrow ? 9 : 40), long = (v) => ((W - x0) * v) / wrong, tall = narrow ? 134 : 116;
    const H = Math.max(part.H, tall + 6), y0 = Math.round((H - tall) / 2);
    const bar = (y, v, kind) => `<path ${cls('col', kind)} d="M${n1(x0)} ${y0 + y}h${n1(long(v))}v17H${n1(x0)}z"/>`;
    // the numbers stand outside, so that the line of the limit crosses only the bars. On a phone the longer note goes under its number
    const words = (y, v, kind, note, below) => `<text ${cls('big', kind)} x="${n1(x0)}" y="${y0 + y}">${fmt(v, 5)} MPa`
      + (below ? `</text><text class="soft" x="${n1(x0)}" y="${y0 + y + 19}">${note}</text>` : `<tspan class="soft" dx="8">${note}</tspan></text>`);
    const allow = m.allow / 1e6, xa = x0 + long(allow);
    return picture(W, H, part.inner + words(17, right, '', 'right') + bar(26, right, '') + bar(75, wrong, 'wrong')
      + words(115, wrong, 'wrong', 'in the answer', narrow)
      + `<path class="limit" d="M${n1(xa)} ${y0 + 22}V${y0 + 96}"/><text class="soft" x="${n1(xa + 8)}" y="${y0 + 63}">${fmt(allow)} MPa allowed</text>`);
  }

  /* ---- bending moment or deflection along the beam ----
     points     [[x in mm, value]]; with `down` positive values go down, as a deflection does
     mark       the largest value [x, value] with its words
     at value   the place that the visitor chose, and the value there */

  function plot({ w, h, points, down, mark, words, at, value, label }) {
    const [L, R, T, B] = [10, 10, 26, 28], ys = points.map((p) => p[1]), end = points.at(-1)[0];
    const top = Math.max(0, ...ys), low = Math.min(0, ...ys), span = top - low || 1;
    const X = (x) => L + (x / end) * (w - L - R), Y = (y) => T + ((down ? y - low : top - y) / span) * (h - T - B), zero = n(Y(0));
    const curve = line(points.map(([x, y]) => [X(x), Y(y)])), mx = X(mark[0]), my = Y(mark[1]);
    // the words keep clear of the curve and of both ends of the picture
    const above = my < Y(0), side = mx < w * 0.2 ? 'start' : mx > w * 0.8 ? 'end' : 'middle';
    const shift = above ? 0 : { start: 16, middle: 0, end: -16 }[side], drop = above ? -10 : side === 'middle' ? 20 : 4;
    return `<svg class="plot" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="${esc(label)}">`
      + `<path class="area" d="${curve}L${n(X(end))} ${zero}L${n(X(0))} ${zero}Z"/>`
      + `<path class="zero" d="M${L} ${zero}H${w - R}"/><path class="curve" d="${curve}"/>`
      + `<path class="cut" d="M${n(X(at))} ${T - 6}V${h - B + 6}"/><circle class="here" cx="${n(X(at))}" cy="${n(Y(value))}" r="4.5"/>`
      + `<circle cx="${n(mx)}" cy="${n(my)}" r="4.5"/>`
      + `<text class="peak" x="${n(mx + shift)}" y="${n(my + drop)}" text-anchor="${side}">${esc(words)}</text>`
      + `<text x="${L}" y="${h - 6}">clamp</text><text x="${w - R}" y="${h - 6}" text-anchor="end">${fmt(end)} mm</text></svg>`;
  }

  // a wrong tip deflection is an outline beside the beam, a wrong stress a bar beside the right one. Where there are fewer than 304
  // pixels, the whole picture gets smaller
  const slip = (W, item) => (SLIPS[item.id].key === 'tip_deflection_m' ? lostSign : lostArm)(Math.max(W, 304), item);

  globalThis.Draw = { n, line, steps, MARK, verdict, scene, sceneNote, beam, loadOf, bentBy, enlarge, dots, slip, SIGN_TIMES, plot };
})();
