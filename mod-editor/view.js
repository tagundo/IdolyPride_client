// SPDX-License-Identifier: AGPL-3.0-or-later
// Draws the character of the editor. An approximation of the game's drawing: colour picture, shade picture, outline.
import {SKIN_LINE, colorRule} from "./model.js";

const MOST = 8; // Colour changes at once; the shader holds this many.
const LAB = `
vec3 linear(vec3 c) { return mix(c / 12.92, pow((c + .055) / 1.055, vec3(2.4)), step(.04045, c)); }
vec3 gamma(vec3 c) { c = clamp(c, 0., 1.); return mix(c * 12.92, 1.055 * pow(c, vec3(1. / 2.4)) - .055, step(.0031308, c)); }
vec3 toLab(vec3 c) { c = linear(c); vec3 m = pow(max(vec3(dot(c, vec3(.4122214708, .5363325363, .0514459929)), dot(c, vec3(.2119034982, .6806995451, .1073969566)), dot(c, vec3(.0883024619, .2817188376, .6299787005))), 0.), vec3(1. / 3.));
  return vec3(dot(m, vec3(.2104542553, .793617785, -.0040720468)), dot(m, vec3(1.9779984951, -2.428592205, .4505937099)), dot(m, vec3(.0259040371, .7827717662, -.808675766))); }
vec3 toRgb(vec3 c) { vec3 m = vec3(c.x + .3963377774 * c.y + .2158037573 * c.z, c.x - .1055613458 * c.y - .0638541728 * c.z, c.x - .0894841775 * c.y - 1.291485548 * c.z); m = m * m * m;
  return gamma(vec3(dot(m, vec3(4.0767416621, -3.3077115913, .2309699292)), dot(m, vec3(-1.2684380046, 2.6097574011, -.3413193965)), dot(m, vec3(-.0041960863, -.7034186147, 1.707614701)))); }
uniform int count; uniform vec4 from[${MOST}], turn[${MOST}]; uniform vec4 tone[${MOST}]; uniform vec4 skin;
float notSkin(vec3 c) { vec2 d = c.yz - skin.xy; return max(smoothstep(.012, .03, length(d - clamp(dot(d, skin.zw) / dot(skin.zw, skin.zw), 0., 1.) * skin.zw)), 1. - smoothstep(.55, .68, c.x)); }
vec3 moved(int i, vec3 c, float base) { float share = base > .01 ? min(1.5, c.x / base) : 1.; vec4 t = turn[i]; return vec3(tone[i].x > .5 ? c.x * tone[i].y : 1. - (1. - c.x) * tone[i].y, c.y * t.x - c.z * t.y + t.z * share, c.y * t.y + c.z * t.x + t.w * share); }
void recolor(inout vec3 base, inout vec3 shade) { if (count == 0) return; vec3 b = toLab(base), s = toLab(shade); bool any = false;
  for (int i = 0; i < count; i++) { float d = distance(b.yz, from[i].yz) + tone[i].z * abs(b.x - from[i].x), w = (1. - smoothstep(from[i].w * .7, from[i].w * 1.15, d)) * (tone[i].w > .5 ? notSkin(b) : 1.); if (w <= 0.) continue; any = true; vec3 s1 = moved(i, s, b.x), b1 = moved(i, b, b.x); s = mix(s, s1, w); b = mix(b, b1, w); }
  if (any) { base = toRgb(b); shade = toRgb(s); } }`;
const VERTEX = `#version 300 es
layout(location=0) in vec3 position; layout(location=1) in vec3 normal; layout(location=2) in vec2 uv; uniform mat4 camera; uniform float outline; out vec3 n; out vec2 at;
void main() { n = normal; at = uv; gl_Position = camera * vec4(position + normalize(normal + 1e-5) * outline, 1.); }`;
const FRAGMENT = `#version 300 es
precision highp float; in vec3 n; in vec2 at; uniform sampler2D baseMap, shadeMap; uniform vec3 light; uniform float cut, outline, plain, tint; out vec4 color;${LAB}
void main() { vec4 b = texture(baseMap, at); if (cut > 0. && b.a < cut) discard; vec3 base = b.rgb, shade = texture(shadeMap, at).rgb;
  if (plain > .5) { color = vec4(base, 1.); return; } if (tint > .5) recolor(base, shade);
  if (outline > 0.) { color = vec4(shade * .45, 1.); return; }
  float lit = smoothstep(-.06, .1, dot(normalize(n), light)); color = vec4(mix(shade, base, lit), cut < 0. ? b.a : 1.); }`;

export class View {
  constructor(canvas) {
    this.canvas = canvas; const gl = this.gl = canvas.getContext("webgl2", {antialias: true, alpha: true, premultipliedAlpha: false, preserveDrawingBuffer: false}); if (!gl) throw new Error("webgl_unavailable");
    const program = this.program = gl.createProgram(); for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) { const shader = gl.createShader(type); gl.shaderSource(shader, source); gl.compileShader(shader); if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader)); gl.attachShader(program, shader); }
    gl.linkProgram(program); if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program)); gl.useProgram(program);
    this.at = name => gl.getUniformLocation(program, name); this.parts = []; this.textures = new Map(); this.rules = []; this.yaw = 0; this.pitch = 0; this.size = 1.75; this.target = [0, 0.82]; this.blank = this.#texture(new Uint8ClampedArray([255, 255, 255, 255]), 1, 1);
    gl.uniform1i(this.at("shadeMap"), 1); gl.enable(gl.DEPTH_TEST); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); this.#touch(); new ResizeObserver(() => this.draw()).observe(canvas);
  }

  #texture(pixels, width, height) { const gl = this.gl, texture = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, texture); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(pixels.buffer, pixels.byteOffset, pixels.length));
    gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); return texture; }

  /** Pixels of a texture of the model, once they are decoded. */
  setTexture(key, pixels, width, height) { const old = this.textures.get(key); if (old) this.gl.deleteTexture(old); this.textures.set(key, this.#texture(pixels, width, height)); this.draw(); }

  /** ``layer`` names a file of the character (body, head, face); ``meshes`` are its skinned meshes. */
  setLayer(layer, meshes, tint) {
    const gl = this.gl; for (const part of this.parts.filter(part => part.layer === layer)) { part.buffers.forEach(buffer => gl.deleteBuffer(buffer)); gl.deleteVertexArray(part.array); } this.parts = this.parts.filter(part => part.layer !== layer);
    for (const {positions, normals, uv, parts, materials} of meshes) { const array = gl.createVertexArray(), buffers = []; gl.bindVertexArray(array);
      [[positions, 3], [normals, 3], [uv ?? new Float32Array(positions.length / 3 * 2), 2]].forEach(([data, width], i) => { const buffer = gl.createBuffer(); buffers.push(buffer); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, width, gl.FLOAT, false, 0, 0); });
      const all = new Uint32Array(parts.reduce((sum, part) => sum + part.length, 0)), ranges = []; let at = 0; parts.forEach((part, i) => { all.set(part, at); ranges.push({at, count: part.length, material: materials[i] ?? {name: "", slots: {}}}); at += part.length; });
      const index = gl.createBuffer(); buffers.push(index); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, index); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, all, gl.STATIC_DRAW); gl.bindVertexArray(null); this.parts.push({layer, array, buffers, ranges, tint}); }
    this.draw();
  }

  /** New positions for a layer whose triangles stay the same. */
  moveLayer(layer, meshes) { const gl = this.gl; this.parts.filter(part => part.layer === layer).forEach((part, i) => [meshes[i].positions, meshes[i].normals].forEach((data, k) => { gl.bindBuffer(gl.ARRAY_BUFFER, part.buffers[k]); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); })); this.draw(); }

  setRules(colors) { this.rules = colors.slice(0, MOST).map(colorRule); this.draw(); }

  #camera(width, height) {
    const k = 2 / this.size, wide = k * height / width, depth = -.2, c = Math.cos(this.yaw), s = Math.sin(this.yaw), u = Math.cos(this.pitch), v = Math.sin(this.pitch), [x, y] = this.target;
    // The axes of the picture. Unity counts x to the other side, so it is mirrored here once.
    const right = [-c, 0, -s], up = [-s * v, u, c * v], near = [-s * u, -v, c * u], axes = [[right, wide, x], [up, k, -y * u], [near, depth, y * v]], matrix = new Array(16).fill(0); matrix[15] = 1;
    axes.forEach(([axis, scale, move], row) => { axis.forEach((value, column) => { matrix[column * 4 + row] = value * scale; }); matrix[12 + row] = move * scale; });
    const light = [0, 1, 2].map(i => .35 * -right[i] + .5 * up[i] + .8 * near[i]), size = Math.hypot(...light); return {matrix, light: light.map(value => value / size)};
  }

  draw() { if (!this.queued) { this.queued = true; requestAnimationFrame(() => { this.queued = false; this.render(); }); } }

  render(width, height, plain = false) {
    const gl = this.gl, canvas = this.canvas, scale = Math.min(2, devicePixelRatio || 1); if (!width) { width = Math.max(1, Math.round(canvas.clientWidth * scale)); height = Math.max(1, Math.round(canvas.clientHeight * scale)); if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; } }
    const {matrix, light} = this.#camera(width, height); gl.viewport(0, 0, width, height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.uniformMatrix4fv(this.at("camera"), false, matrix); gl.uniform3fv(this.at("light"), light); gl.uniform1i(this.at("count"), this.rules.length); gl.uniform1f(this.at("plain"), plain ? 1 : 0);
    if (this.rules.length) { gl.uniform4fv(this.at("from"), this.rules.flatMap(r => [...r.from, r.range])); gl.uniform4fv(this.at("turn"), this.rules.flatMap(r => [r.re, r.im, r.addA, r.addB])); gl.uniform4fv(this.at("tone"), this.rules.flatMap(r => [r.dark ? 1 : 0, r.scale, r.light, r.keepSkin ? 1 : 0])); gl.uniform4fv(this.at("skin"), SKIN_LINE); }
    const pass = (outline, wanted) => { gl.uniform1f(this.at("outline"), outline); for (const part of this.parts) { gl.bindVertexArray(part.array); gl.uniform1f(this.at("tint"), part.tint ? 1 : 0);
      for (const range of part.ranges) { const {slots, name} = range.material, kind = kindOf(name); if (kind !== wanted || !this.textures.has(slots._BaseMap)) continue; const base = this.textures.get(slots._BaseMap);
        gl.uniform1f(this.at("cut"), kind === "cut" ? .5 : kind === "glass" ? -1 : 0); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, this.textures.get(slots._ShadeMap) ?? base); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, base);
        gl.drawElements(gl.TRIANGLES, range.count, gl.UNSIGNED_INT, range.at * 4); } } };
    gl.disable(gl.BLEND); gl.disable(gl.CULL_FACE); pass(0, "solid"); pass(0, "cut"); if (plain) return;
    gl.enable(gl.CULL_FACE); gl.cullFace(gl.FRONT); gl.frontFace(gl.CW); pass(.0011, "solid"); gl.disable(gl.CULL_FACE); gl.enable(gl.BLEND); pass(0, "glass"); gl.disable(gl.BLEND);
  }

  /** The original colour under a point of the canvas, without light; null beside the character. */
  pick(x, y) {
    const gl = this.gl, box = this.canvas.getBoundingClientRect(), width = this.canvas.width, height = this.canvas.height, out = new Uint8Array(4); this.render(width, height, true);
    gl.readPixels(Math.floor((x - box.left) / box.width * width), Math.floor((1 - (y - box.top) / box.height) * height), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, out); this.render(); return out[3] ? [...out.subarray(0, 3)] : null;
  }

  #touch() {
    const canvas = this.canvas, points = new Map(); let moved = 0, far = 0; canvas.style.touchAction = "none";
    canvas.addEventListener("pointerdown", event => { canvas.setPointerCapture(event.pointerId); points.set(event.pointerId, event); if (points.size === 1) moved = 0; far = 0; });
    canvas.addEventListener("pointermove", event => { const old = points.get(event.pointerId); if (!old) return; const dx = event.clientX - old.clientX, dy = event.clientY - old.clientY, unit = this.size / canvas.clientHeight; moved += Math.abs(dx) + Math.abs(dy); points.set(event.pointerId, event);
      if (points.size === 1 && !event.shiftKey) { this.yaw += dx * .01; this.pitch = Math.max(-1.2, Math.min(1.2, this.pitch + dy * .006)); }
      else { this.target[0] -= dx * unit / points.size; this.target[1] += dy * unit / points.size; const [a, b] = points.values(); if (b) { const now = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); if (far) this.#zoom(far / now); far = now; } } this.draw(); });
    const end = event => { if (points.delete(event.pointerId) && event.type === "pointerup" && moved < 6 && !points.size) this.ontap?.(event.clientX, event.clientY); far = 0; }; canvas.addEventListener("pointerup", end); canvas.addEventListener("pointercancel", end);
    canvas.addEventListener("wheel", event => { event.preventDefault(); this.#zoom(Math.exp(event.deltaY * .001)); this.draw(); }, {passive: false});
  }
  #zoom(by) { this.size = Math.max(.15, Math.min(3, this.size * by)); this.target[1] = Math.max(-.1, Math.min(1.8, this.target[1])); this.target[0] = Math.max(-.8, Math.min(.8, this.target[0])); }
}

const kindOf = name => /^m_(ehl|rge|flp|fcp)/.test(name) ? "hidden" : /^m_ebs/.test(name) ? "glass" : /co$|alp/.test(name) ? "cut" : "solid";
