// SPDX-License-Identifier: AGPL-3.0-or-later
// Draws the character of the editor with the shaders and the light of the game's dressing room (look.js).
// Without those files a simple shading takes their place.
import {SKIN_LINE, colorRule} from "./model.js";

const MOST = 8, SAMPLES = 4, ANGLE = 24; // Colour changes at once; smoothing; the angle of the camera in degrees.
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
const HEAD = "#version 300 es\nprecision highp float; in vec2 at; uniform sampler2D baseMap, shadeMap; out vec4 color;";
const LINEAR = "vec3 light(vec3 c) { return mix(c / 12.92, pow((c + .055) / 1.055, vec3(2.4)), step(.04045, c)); } vec3 shown(vec3 c) { c = clamp(c, 0., 1.); return mix(c * 12.92, 1.055 * pow(c, vec3(1. / 2.4)) - .055, step(.0031308, c)); }";
const SCREEN = `#version 300 es
out vec2 at; void main() { at = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.; gl_Position = vec4(at * 2. - 1., 0., 1.); }`;
/** New colours for a picture: the same picture with the changes of the page. ``part`` 0 is the lit side, 1 the shade. */
const PAINT = `${HEAD} uniform float part; ${LINEAR} ${LAB}
void main() { vec4 b = texture(baseMap, at), s = texture(shadeMap, at); vec3 base = shown(b.rgb), shade = shown(s.rgb); recolor(base, shade); color = part < .5 ? vec4(light(base), b.a) : vec4(light(shade), s.a); }`;
/** The last step of the dressing room: a little more colour, then the values of the screen. */
const MARK_VERTEX = `#version 300 es
layout(location=0) in vec3 position; uniform mat4 camera; void main() { gl_Position = camera * vec4(position, 1.); gl_Position.z -= .0006 * gl_Position.w; }`;
const MARK = `#version 300 es
precision mediump float; uniform vec4 ink; out vec4 color; void main() { color = ink; }`;
const FINISH = `${HEAD} ${LINEAR} void main() { vec4 c = texture(baseMap, at); float grey = dot(c.rgb, vec3(.2126729, .7151522, .072175)); color = vec4(shown(max(vec3(0.), grey + (c.rgb - grey) * 1.1)), 1.); }`;
const SIMPLE_VERTEX = `#version 300 es
layout(location=0) in vec3 position; layout(location=1) in vec3 normal; layout(location=2) in vec2 uv; uniform mat4 camera; uniform float outline; out vec3 n; out vec2 at;
void main() { n = normal; at = uv; gl_Position = camera * vec4(position + normalize(normal + 1e-5) * outline, 1.); }`;
const SIMPLE = `${HEAD} in vec3 n; uniform vec3 light; uniform float cut, outline, plain;
void main() { vec4 b = texture(baseMap, at); if (cut > 0. && b.a < cut) discard; if (plain > .5) { color = vec4(b.rgb, 1.); return; } vec3 shade = texture(shadeMap, at).rgb; color = outline > 0. ? vec4(shade * .2, 1.) : vec4(mix(shade, b.rgb, smoothstep(-.06, .1, dot(normalize(n), light))), cut < 0. ? b.a : 1.); }`;
/** Puts the points of a mesh on its bones, on the graphics chip. */
const BONES = `#version 300 es
precision highp float; precision highp sampler2D; layout(location=0) in vec3 position; layout(location=1) in vec3 normal; layout(location=2) in vec4 tangent; layout(location=3) in vec4 weight; layout(location=4) in vec4 joint;
uniform sampler2D bones; out vec3 place, way; out vec4 along; mat4 bone(float number) { int row = int(number + .5); return mat4(texelFetch(bones, ivec2(0, row), 0), texelFetch(bones, ivec2(1, row), 0), texelFetch(bones, ivec2(2, row), 0), texelFetch(bones, ivec2(3, row), 0)); }
void main() { mat4 m = bone(joint.x) * weight.x + bone(joint.y) * weight.y + bone(joint.z) * weight.z + bone(joint.w) * weight.w; place = (m * vec4(position, 1.)).xyz; way = mat3(m) * normal; along = vec4(mat3(m) * tangent.xyz, tangent.w); gl_Position = vec4(0., 0., 0., 1.); gl_PointSize = 1.; }`;
const EMPTY = "#version 300 es\nprecision highp float; out vec4 color; void main() { color = vec4(0.); }";
const simpleKind = name => /^m_(ehl|rge|flp|fcp)/.test(name) ? "hidden" : /^m_ebs/.test(name) ? "glass" : /co$|alp/.test(name) ? "cut" : "solid";
const multiply = (a, b) => { const out = new Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3]; return out; };

const slack = event => event.pointerType === "mouse" ? 5 : 16; // Pixels that a tap may move.
export class View {
  constructor(canvas) {
    this.canvas = canvas; const gl = this.gl = canvas.getContext("webgl2", {antialias: false, alpha: false, depth: false}); if (!gl) throw new Error("webgl_unavailable");
    this.paint = this.#build(SCREEN, PAINT); this.finish = this.#build(SCREEN, FINISH); this.simple = this.#build(SIMPLE_VERTEX, SIMPLE); this.marking = this.#build(MARK_VERTEX, MARK); this.nothing = gl.createVertexArray(); this.bones = this.#build(BONES, EMPTY, ["place", "way", "along"]); this.feedback = gl.createTransformFeedback();
    this.parts = []; this.textures = new Map(); this.painted = new Map(); this.rules = []; this.head = {}; this.yaw = 0; this.pitch = 0; this.size = 1.75; this.target = [0, .82, 0]; this.follow = [0, 0, 0]; this.back = [.9, .91, .95]; this.look = null; this.order = null; this.marks = null; this.tool = null;
    this.blank = this.#texture(new Uint8Array([255, 255, 255, 255]), 1, 1, true); this.#touch(); new ResizeObserver(() => this.draw()).observe(canvas);
  }

  #build(vertex, fragment, results) {
    const gl = this.gl, program = gl.createProgram(); for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) { const shader = gl.createShader(type); gl.shaderSource(shader, source); gl.compileShader(shader); if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader)); gl.attachShader(program, shader); }
    if (results) gl.transformFeedbackVaryings(program, results, gl.SEPARATE_ATTRIBS); gl.linkProgram(program); if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program)); gl.useProgram(program); const places = new Map(), at = name => { if (!places.has(name)) places.set(name, gl.getUniformLocation(program, name)); return places.get(name); }; gl.uniform1i(at("baseMap"), 0); gl.uniform1i(at("shadeMap"), 1); return {program, at};
  }

  #texture(pixels, width, height, srgb) {
    const gl = this.gl, texture = gl.createTexture(); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, texture); gl.texImage2D(gl.TEXTURE_2D, 0, srgb ? gl.SRGB8_ALPHA8 : gl.RGBA, width, height, 0, gl.RGBA, gl.UNSIGNED_BYTE, pixels && new Uint8Array(pixels.buffer, pixels.byteOffset, pixels.length));
    gl.generateMipmap(gl.TEXTURE_2D); for (const [key, value] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, key, value); return texture;
  }

  /** The shaders of the game, from look.js. When one does not run here, the simple shading stays. */
  setLook(look) { this.look = look; this.order = null; this.draw(); }

  /** Pixels of a texture of the model, once they are decoded. */
  setTexture(key, pixels, width, height) { const old = this.textures.get(key); if (old) this.gl.deleteTexture(old); this.textures.set(key, this.#texture(pixels, width, height, key.srgb !== false)); this.stale = true; this.draw(); }

  /** A part of a picture that was painted on: ``box`` is [left, low, right, high] in texels. */
  patch(key, pixels, [left, low, right, high]) {
    const gl = this.gl, texture = this.textures.get(key); if (!texture) return; gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, texture); for (const [name, value] of [[gl.UNPACK_ROW_LENGTH, key.width], [gl.UNPACK_SKIP_PIXELS, left], [gl.UNPACK_SKIP_ROWS, low]]) gl.pixelStorei(name, value);
    gl.texSubImage2D(gl.TEXTURE_2D, 0, left, low, right - left + 1, high - low + 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(pixels.buffer, pixels.byteOffset, pixels.length)); for (const name of [gl.UNPACK_ROW_LENGTH, gl.UNPACK_SKIP_PIXELS, gl.UNPACK_SKIP_ROWS]) gl.pixelStorei(name, 0); gl.generateMipmap(gl.TEXTURE_2D); this.stale = true; this.draw();
  }

  /** Gives back the room of pictures that no layer uses any more. */
  forget() { const used = new Set(this.parts.flatMap(part => part.ranges.flatMap(({material}) => Object.values(material.slots)))); for (const [key, texture] of this.textures) if (!used.has(key)) { this.gl.deleteTexture(texture); this.textures.delete(key); } }

  /** ``layer`` names a file of the character (body, head, face); ``meshes`` are its meshes as they were made. */
  setLayer(layer, meshes, tint) {
    const gl = this.gl; for (const part of this.parts.filter(part => part.layer === layer)) { [...part.buffers, ...part.source].forEach(buffer => gl.deleteBuffer(buffer)); gl.deleteVertexArray(part.array); gl.deleteVertexArray(part.input); gl.deleteTexture(part.matrices); } this.parts = this.parts.filter(part => part.layer !== layer);
    const fill = (rows, usage) => { const array = gl.createVertexArray(); gl.bindVertexArray(array); return [array, rows.map(([data, width], i) => { const buffer = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, data, usage(i)); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, width, gl.FLOAT, false, 0, 0); return buffer; })]; };
    for (const {count, positions, normals, tangents, colors, uv, uv1, weights, joints, parts, materials} of meshes) { const along = tangents ?? new Float32Array(count * 4), first = () => { const one = new Float32Array(count * 4); for (let i = 0; i < count; i++) one[i * 4] = 1; return one; };
      const [input, source] = fill([[positions, 3], [normals ?? new Float32Array(count * 3), 3], [along, 4], [weights ?? first(), 4], [joints ?? new Float32Array(count * 4), 4]], i => i > 2 ? gl.STATIC_DRAW : gl.DYNAMIC_DRAW);
      const [array, buffers] = fill([[positions, 3], [normals ?? new Float32Array(count * 3), 3], [uv ?? new Float32Array(count * 2), 2], [uv1 ?? new Float32Array(count * 2), 2], [colors ?? new Float32Array(count * 4).fill(1), 4], [along, 4]], i => i < 2 || i > 4 ? gl.DYNAMIC_COPY : gl.STATIC_DRAW);
      const all = new Uint32Array(parts.reduce((sum, part) => sum + part.length, 0)), ranges = []; let at = 0; parts.forEach((part, i) => { all.set(part, at); if (materials[i]) ranges.push({at, count: part.length, material: materials[i]}); at += part.length; });
      const index = gl.createBuffer(); buffers.push(index); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, index); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, all, gl.STATIC_DRAW); gl.bindVertexArray(null); gl.bindBuffer(gl.ARRAY_BUFFER, null); this.parts.push({layer, count, index: all, array, buffers, input, source, matrices: gl.createTexture(), ranges, tint}); }
    this.order = null; this.stale = true; this.draw();
  }

  /** New points for a layer whose triangles stay the same, and where they face. ``meshes``: {positions, normals, tangents} each; what is missing stays. */
  moveLayer(layer, meshes) { const gl = this.gl; this.parts.filter(part => part.layer === layer).forEach((part, i) => { if (meshes[i]) [meshes[i].positions, meshes[i].normals, meshes[i].tangents].forEach((data, k) => { if (!data) return; gl.bindBuffer(gl.ARRAY_BUFFER, part.source[k]); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); }); }); gl.bindBuffer(gl.ARRAY_BUFFER, null); }

  /** New bones for the points of a layer. */
  holdLayer(layer, meshes) { const gl = this.gl; this.parts.filter(part => part.layer === layer).forEach((part, i) => { if (meshes[i]) [meshes[i].weights, meshes[i].joints].forEach((data, k) => { if (!data) return; gl.bindBuffer(gl.ARRAY_BUFFER, part.source[3 + k]); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data); }); }); gl.bindBuffer(gl.ARRAY_BUFFER, null); }

  /** New outline colours for the points of a layer. */
  setLines(layer, colors) { const gl = this.gl; this.parts.filter(part => part.layer === layer).forEach((part, i) => { if (!colors[i]) return; gl.bindBuffer(gl.ARRAY_BUFFER, part.buffers[4]); gl.bufferSubData(gl.ARRAY_BUFFER, 0, colors[i]); }); gl.bindBuffer(gl.ARRAY_BUFFER, null); this.draw(); }

  /** Other triangles for a layer, as many as before; one without size is not seen. ``meshes``: the lists of each mesh. */
  setTriangles(layer, meshes) { const gl = this.gl; this.parts.filter(part => part.layer === layer).forEach((part, i) => { let at = 0; for (const list of meshes[i]) { part.index.set(list, at); at += list.length; } gl.bindBuffer(gl.COPY_WRITE_BUFFER, part.buffers[part.buffers.length - 1]); gl.bufferSubData(gl.COPY_WRITE_BUFFER, 0, part.index); }); gl.bindBuffer(gl.COPY_WRITE_BUFFER, null); this.draw(); }

  /** Triangles to show in colour over the model: ``rows``, each {layer, mesh, list: their numbers, ink: [r, g, b, a], through: also behind others}; ``index`` gives the corners of a mesh. */
  setMarks(rows, index) {
    const gl = this.gl; for (const {array, faces, lines} of this.marks ?? []) { gl.deleteVertexArray(array); gl.deleteBuffer(faces); gl.deleteBuffer(lines); } this.marks = rows?.length ? rows.filter(row => row.list.length).map(({layer, mesh, list, ink, through, wire}) => { const part = this.parts.filter(item => item.layer === layer)[mesh], corners = index(mesh), faces = new Uint32Array(list.length * 3), lines = new Uint32Array(list.length * 6);
      list.forEach((t, i) => { const [a, b, c] = corners.subarray(t * 3, t * 3 + 3); faces.set([a, b, c], i * 3); lines.set([a, b, b, c, c, a], i * 6); }); const array = gl.createVertexArray(), put = data => { const buffer = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffer); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, data, gl.STATIC_DRAW); return buffer; };
      gl.bindVertexArray(array); gl.bindBuffer(gl.ARRAY_BUFFER, part.buffers[0]); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0); const row = {array, faces: put(faces), lines: put(lines), count: list.length, ink, through, wire}; gl.bindVertexArray(null); gl.bindBuffer(gl.ARRAY_BUFFER, null); return row; }) : null; this.draw();
  }
  #drawMarks(camera) {
    const gl = this.gl, {program, at} = this.marking; gl.useProgram(program); gl.uniformMatrix4fv(at("camera"), false, camera.both); gl.enable(gl.DEPTH_TEST); gl.depthMask(false); gl.colorMask(true, true, true, true); gl.disable(gl.STENCIL_TEST); gl.disable(gl.CULL_FACE); gl.disable(gl.POLYGON_OFFSET_FILL); gl.enable(gl.BLEND); gl.blendEquation(gl.FUNC_ADD); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    for (const {array, faces, lines, count, ink: [r, g, b, a], through, wire} of this.marks) { gl.bindVertexArray(array); if (wire) { gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lines); gl.depthFunc(gl.LEQUAL); gl.uniform4f(at("ink"), r, g, b, a); gl.drawElements(gl.LINES, count * 6, gl.UNSIGNED_INT, 0); continue; } gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, faces); if (through) { gl.depthFunc(gl.GREATER); gl.uniform4f(at("ink"), r, g, b, a * .3); gl.drawElements(gl.TRIANGLES, count * 3, gl.UNSIGNED_INT, 0); } gl.depthFunc(gl.LEQUAL); gl.uniform4f(at("ink"), r, g, b, a); gl.drawElements(gl.TRIANGLES, count * 3, gl.UNSIGNED_INT, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, lines); gl.uniform4f(at("ink"), r * .35, g * .35, b * .35, Math.min(1, a * 1.5)); gl.drawElements(gl.LINES, count * 6, gl.UNSIGNED_INT, 0); }
    gl.bindVertexArray(null); gl.disable(gl.BLEND); gl.depthMask(true); gl.depthFunc(gl.LESS);
  }

  /** The points of every mesh as they stand now, with the matrix of the picture: what cut.js needs to find triangles. ``index``: other corners for a layer. */
  standing(index = {}) {
    const gl = this.gl, box = this.canvas.getBoundingClientRect(), order = new Map(); gl.bindVertexArray(null); const rows = this.parts.map(part => { const mesh = order.get(part.layer) ?? 0; order.set(part.layer, mesh + 1); const points = new Float32Array(part.count * 3); gl.bindBuffer(gl.ARRAY_BUFFER, part.buffers[0]); gl.getBufferSubData(gl.ARRAY_BUFFER, 0, points); return {layer: part.layer, mesh, points, index: index[part.layer]?.(mesh) ?? part.index}; });
    gl.bindBuffer(gl.ARRAY_BUFFER, null); const width = Math.max(1, Math.round(box.width)), height = Math.max(1, Math.round(box.height)); return {rows, matrix: this.#camera(width, height).both, width, height, left: box.left, top: box.top, key: [this.yaw, this.pitch, this.size, ...this.target, ...this.follow, width, height].join()};
  }

  /** Puts a layer on its bones: 16 numbers for each bone of each mesh. */
  poseLayer(layer, matrices) {
    const gl = this.gl, {program, at} = this.bones; gl.useProgram(program); gl.uniform1i(at("bones"), 0); gl.activeTexture(gl.TEXTURE0); gl.enable(gl.RASTERIZER_DISCARD); gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, this.feedback);
    this.parts.filter(part => part.layer === layer).forEach((part, i) => { gl.bindTexture(gl.TEXTURE_2D, part.matrices); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, 4, matrices[i].length / 16, 0, gl.RGBA, gl.FLOAT, matrices[i]); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      gl.bindVertexArray(part.input); [part.buffers[0], part.buffers[1], part.buffers[5]].forEach((buffer, k) => gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, k, buffer)); gl.beginTransformFeedback(gl.POINTS); gl.drawArrays(gl.POINTS, 0, part.count); gl.endTransformFeedback(); });
    for (let k = 0; k < 3; k++) gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, k, null); gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null); gl.bindVertexArray(null); gl.disable(gl.RASTERIZER_DISCARD); this.draw();
  }

  /** Where the head looks and where its top is: the game lets the eyebrows show through the hair from the front. */
  setHead(forward, up) { this.head = {_HeadDirection: [...forward, 1], _HeadUpDirection: [...up, 1]}; }

  setRules(colors) { this.rules = colors.slice(0, MOST).map(colorRule); this.stale = true; this.draw(); }

  /** Makes the changed pictures on the graphics chip, so that a colour can be dragged. */
  #repaint() {
    const gl = this.gl, done = new Set(), clean = () => { for (const [key, texture] of this.painted) if (!done.has(key)) { gl.deleteTexture(texture); this.painted.delete(key); } }; this.stale = false; if (!this.rules.length) return clean();
    const {program, at} = this.paint, frame = this.frame ??= gl.createFramebuffer(); gl.useProgram(program); gl.bindVertexArray(this.nothing); for (const state of [gl.DEPTH_TEST, gl.BLEND, gl.STENCIL_TEST, gl.CULL_FACE, gl.SCISSOR_TEST]) gl.disable(state); gl.colorMask(true, true, true, true); gl.uniform1i(at("count"), this.rules.length);
    gl.uniform4fv(at("from"), this.rules.flatMap(r => [...r.from, r.range])); gl.uniform4fv(at("turn"), this.rules.flatMap(r => [r.re, r.im, r.addA, r.addB])); gl.uniform4fv(at("tone"), this.rules.flatMap(r => [r.dark ? 1 : 0, r.scale, r.light, r.keepSkin ? 1 : 0])); gl.uniform4fv(at("skin"), SKIN_LINE);
    for (const {tint, ranges} of this.parts) if (tint) for (const {material: {slots}} of ranges) [slots._BaseMap, slots._ShadeMap].forEach((key, i) => { const base = this.textures.get(slots._BaseMap), own = this.textures.get(key); if (!base || !own || done.has(key)) return; done.add(key);
      const target = this.painted.get(key) ?? this.#texture(null, key.width, key.height, true); gl.bindFramebuffer(gl.FRAMEBUFFER, frame); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, target, 0); gl.viewport(0, 0, key.width, key.height); gl.uniform1f(at("part"), i);
      gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, i ? own : base); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, base); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.bindTexture(gl.TEXTURE_2D, target); gl.generateMipmap(gl.TEXTURE_2D); this.painted.set(key, target); }); clean();
  }

  #camera(width, height) {
    const c = Math.cos(this.yaw), s = Math.sin(this.yaw), u = Math.cos(this.pitch), v = Math.sin(this.pitch), far = this.size / 2 / Math.tan(ANGLE / 2 * Math.PI / 180), dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    // The axes of the picture. Unity counts x to the other side than WebGL, which these axes already contain.
    const right = [-c, 0, -s], up = [-s * v, u, c * v], near = [-s * u, v * -1, c * u], position = this.target.map((value, i) => value + this.follow[i] + near[i] * far), view = new Array(16).fill(0); view[15] = 1;
    [right, up, near].forEach((axis, row) => { axis.forEach((value, column) => { view[column * 4 + row] = value; }); view[12 + row] = -dot(axis, position); });
    const k = 1 / Math.tan(ANGLE / 2 * Math.PI / 180), first = Math.max(.02, far - 3), last = far + 3, projection = [k * height / width, 0, 0, 0, 0, k, 0, 0, 0, 0, (last + first) / (first - last), -1, 0, 0, 2 * last * first / (first - last), 0];
    const light = [0, 1, 2].map(i => .35 * -right[i] + .5 * up[i] + .8 * near[i]), size = Math.hypot(...light); return {right, up, view, both: multiply(projection, view), position, angle: ANGLE, light: light.map(value => value / size)};
  }

  /** Where a point of the scene is on the canvas, in the pixels of the page from its left and top. */
  where([x, y, z]) { const {clientWidth: width, clientHeight: height} = this.canvas, m = this.#camera(width, height).both, w = m[3] * x + m[7] * y + m[11] * z + m[15]; return [(1 + (m[0] * x + m[4] * y + m[8] * z + m[12]) / w) / 2 * width, (1 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / w) / 2 * height]; }

  /** Calls ``frame`` with the seconds since the last picture before each new one; ``null`` stops. */
  play(frame) { this.frameOf = frame; this.last = 0; if (frame && !this.running) { this.running = true; const next = now => { if (!this.frameOf || !this.canvas.isConnected) { this.running = false; if (this.canvas.isConnected) this.render(); return; } const by = this.last ? Math.min(.1, (now - this.last) / 1000) : 0; this.last = now; this.frameOf(by); this.render(); requestAnimationFrame(next); }; requestAnimationFrame(next); } }

  draw() { if (!this.queued && !this.running) { this.queued = true; requestAnimationFrame(() => { this.queued = false; this.render(); }); } }

  #targets(width, height) {
    const gl = this.gl; if (this.stage?.width === width && this.stage.height === height) return this.stage; if (this.stage) { gl.deleteRenderbuffer(this.stage.color); gl.deleteRenderbuffer(this.stage.depth); gl.deleteTexture(this.stage.flat); gl.deleteFramebuffer(this.stage.frame); gl.deleteFramebuffer(this.stage.out); }
    const stage = {width, height, color: gl.createRenderbuffer(), depth: gl.createRenderbuffer(), flat: gl.createTexture(), frame: gl.createFramebuffer(), out: gl.createFramebuffer()}, samples = Math.min(SAMPLES, gl.getParameter(gl.MAX_SAMPLES));
    gl.bindRenderbuffer(gl.RENDERBUFFER, stage.color); gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, gl.SRGB8_ALPHA8, width, height); gl.bindRenderbuffer(gl.RENDERBUFFER, stage.depth); gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, gl.DEPTH24_STENCIL8, width, height);
    gl.bindFramebuffer(gl.FRAMEBUFFER, stage.frame); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, stage.color); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER, stage.depth);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, stage.flat); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.SRGB8_ALPHA8, width, height); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.bindFramebuffer(gl.FRAMEBUFFER, stage.out); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, stage.flat, 0); return this.stage = stage;
  }

  render() {
    const gl = this.gl, canvas = this.canvas, scale = Math.min(2, devicePixelRatio || 1), width = Math.max(1, Math.round(canvas.clientWidth * scale)), height = Math.max(1, Math.round(canvas.clientHeight * scale)); if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    this.#scene(width, height); gl.bindFramebuffer(gl.FRAMEBUFFER, null); this.#finish();
  }

  /** Draws everything into a texture of its own. */
  #scene(width, height) {
    if (this.stale) this.#repaint();
    const gl = this.gl, stage = this.#targets(width, height), camera = this.#camera(width, height); gl.bindFramebuffer(gl.FRAMEBUFFER, stage.frame); gl.viewport(0, 0, width, height); gl.clearColor(...this.back.map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4), 1); gl.clearStencil(0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    const textureOf = (material, name, part) => { const key = material.slots[name]; return key && ((part.tint && this.painted.get(key)) || this.textures.get(key)); };
    if (this.look) try { this.order ??= this.look.plan(this.parts); this.look.draw(this.order, camera, textureOf, this.head); } catch (error) { console.error(error); this.look = null; this.onplain?.(error); return this.#scene(width, height); } // A graphics chip that refuses a shader still gets a picture.
    else this.#simple(camera, textureOf, false);
    if (this.marks) this.#drawMarks(camera);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, stage.frame); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, stage.out); gl.blitFramebuffer(0, 0, width, height, 0, 0, width, height, gl.COLOR_BUFFER_BIT, gl.NEAREST); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }
  /** Brings that texture to the picture that is bound. */
  #finish() {
    const gl = this.gl, stage = this.stage; gl.useProgram(this.finish.program); gl.disable(gl.DEPTH_TEST); gl.bindVertexArray(this.nothing); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, stage.flat); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.bindVertexArray(null);
  }

  #simple(camera, textureOf, plain) {
    const gl = this.gl, {program, at} = this.simple; gl.useProgram(program); gl.enable(gl.DEPTH_TEST); gl.uniformMatrix4fv(at("camera"), false, camera.both); gl.uniform3fv(at("light"), camera.light); gl.uniform1f(at("plain"), plain ? 1 : 0); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const pass = (outline, wanted) => { gl.uniform1f(at("outline"), outline); for (const part of this.parts) for (const range of part.ranges) { const {material} = range, kind = simpleKind(material.name), base = textureOf(material, "_BaseMap", part); if (kind !== wanted || !base) continue;
      gl.bindVertexArray(part.array); gl.uniform1f(at("cut"), kind === "cut" ? .5 : kind === "glass" ? -1 : 0); gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, textureOf(material, "_ShadeMap", part) ?? base); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, base); gl.drawElements(gl.TRIANGLES, range.count, gl.UNSIGNED_INT, range.at * 4); } };
    pass(0, "solid"); pass(0, "cut"); if (!plain) { gl.enable(gl.CULL_FACE); gl.cullFace(gl.FRONT); gl.frontFace(gl.CW); pass(.0011, "solid"); gl.disable(gl.CULL_FACE); gl.enable(gl.BLEND); pass(0, "glass"); gl.disable(gl.BLEND); } gl.bindVertexArray(null);
  }

  /** Draws the pictures of the model without light into a buffer that ``read`` may look at. */
  #flat(width, height, read) {
    const gl = this.gl, frame = gl.createFramebuffer(), color = gl.createRenderbuffer(), depth = gl.createRenderbuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame); [[color, gl.SRGB8_ALPHA8, gl.COLOR_ATTACHMENT0], [depth, gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]].forEach(([buffer, format, place]) => { gl.bindRenderbuffer(gl.RENDERBUFFER, buffer); gl.renderbufferStorage(gl.RENDERBUFFER, format, width, height); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, buffer); });
    gl.viewport(0, 0, width, height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); this.#simple(this.#camera(width, height), (material, name) => this.textures.get(material.slots[name]), true); read(); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.deleteFramebuffer(frame); gl.deleteRenderbuffer(color); gl.deleteRenderbuffer(depth);
  }

  /** The original colour under a point of the canvas, without light; null beside the character. */
  pick(x, y) {
    const gl = this.gl, box = this.canvas.getBoundingClientRect(), {width, height} = this.canvas, out = new Uint8Array(4);
    this.#flat(width, height, () => gl.readPixels(Math.floor((x - box.left) / box.width * width), Math.floor((1 - (y - box.top) / box.height) * height), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, out)); return out[3] ? [...out.subarray(0, 3)] : null;
  }

  /** Some layers alone, from the front, filling a square of ``edge`` pixels up to ``margin`` (a share of it). ``box`` tells where something is on a picture. RGBA from the top, clear beside the layers. */
  shot(layers, edge, margin, box) {
    const gl = this.gl, {parts, order, yaw, pitch, size, target, follow, back, marks} = this, shoot = width => { const mask = new Uint8Array(width * width * 4), top = new Uint8Array(width * width * 4); this.#flat(width, width, () => gl.readPixels(0, 0, width, width, gl.RGBA, gl.UNSIGNED_BYTE, mask)); return {mask, top}; };
    const turn = pixels => { const line = Math.sqrt(pixels.length / 4) * 4, out = new Uint8Array(pixels.length); for (let y = 0; y < pixels.length / line; y++) out.set(pixels.subarray(y * line, (y + 1) * line), pixels.length - (y + 1) * line); return out; };
    try { Object.assign(this, {parts: parts.filter(part => layers.includes(part.layer)), order: null, marks: null, yaw: 0, pitch: 0, size: 2, target: [0, .8, 0], follow: [0, 0, 0], back: [.15, .13, .17]}); const small = 256;
      for (let i = 0; i < 3; i++) { const found = box(turn(shoot(small).mask), small); if (!found) return null; const [left, high, end, low] = found, unit = this.size / small; this.target = [this.target[0] - ((left + end) / 2 - small / 2) * unit, this.target[1] - ((high + low) / 2 - small / 2) * unit, 0]; this.size *= Math.max(end - left, low - high) / small / (1 - 2 * margin); }
      const {mask, top} = shoot(edge); this.#scene(edge, edge); const frame = gl.createFramebuffer(), color = gl.createRenderbuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, frame); gl.bindRenderbuffer(gl.RENDERBUFFER, color); gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA8, edge, edge); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, color); gl.viewport(0, 0, edge, edge); this.#finish(); gl.readPixels(0, 0, edge, edge, gl.RGBA, gl.UNSIGNED_BYTE, top); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.deleteFramebuffer(frame); gl.deleteRenderbuffer(color);
      for (let i = 3; i < top.length; i += 4) top[i] = mask[i]; return turn(top); }
    finally { Object.assign(this, {parts, order, yaw, pitch, size, target, follow, back, marks}); this.draw(); }
  }

  /** One finger turns the model, two move and enlarge it. ``tool`` may take over a finger: {start(x, y) → whether it does, move, end, cancel}. A tap is a finger that hardly moved: it never stands quite still. */
  #touch() {
    const canvas = this.canvas, points = new Map(); let first = null, moved = 0, far = 0, busy = false; canvas.style.touchAction = "none";
    canvas.addEventListener("pointerdown", event => { canvas.setPointerCapture(event.pointerId); points.set(event.pointerId, event); far = 0; if (points.size === 1) { first = event; moved = 0; busy = !event.shiftKey && event.button !== 2 && !!this.tool?.start?.(event.clientX, event.clientY); } else { moved = Infinity; if (busy) { busy = false; this.tool?.cancel?.(); } } });
    canvas.addEventListener("pointermove", event => { const old = points.get(event.pointerId); if (!old) { if (event.pointerType === "mouse") this.tool?.hover?.(event.clientX, event.clientY); return; } const dx = event.clientX - old.clientX, dy = event.clientY - old.clientY, unit = this.size / canvas.clientHeight; if (first) moved = Math.max(moved, Math.hypot(event.clientX - first.clientX, event.clientY - first.clientY)); points.set(event.pointerId, event); if (busy) return this.tool?.move?.(event.clientX, event.clientY);
      if (points.size === 1 && moved <= slack(event)) return; // Perhaps only a tap.
      if (points.size === 1 && !event.shiftKey) { this.yaw += dx * .01; this.pitch = Math.max(-1.2, Math.min(1.2, this.pitch + dy * .006)); }
      else { this.#pan(-dx * unit / points.size, dy * unit / points.size); const [a, b] = points.values(); if (b) { const now = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); if (far) this.#zoom(far / now); far = now; } } this.draw(); });
    const end = event => { if (points.delete(event.pointerId) && !points.size) { if (busy) { busy = false; if (event.type === "pointerup") this.tool?.end?.(event.clientX, event.clientY); else this.tool?.cancel?.(); } else if (event.type === "pointerup" && moved <= slack(event)) this.ontap?.(first.clientX, first.clientY); } far = 0; }; canvas.addEventListener("pointerup", end); canvas.addEventListener("pointercancel", end); canvas.addEventListener("contextmenu", event => { if (this.tool) event.preventDefault(); });
    canvas.addEventListener("wheel", event => { event.preventDefault(); this.#zoom(Math.exp(event.deltaY * .001)); this.draw(); }, {passive: false});
  }
  #pan(right, up) { const camera = this.#camera(1, 1); this.target = this.target.map((value, i) => value + camera.right[i] * right + camera.up[i] * up); }
  #zoom(by) { this.size = Math.max(.15, Math.min(3, this.size * by)); this.target[1] = Math.max(-.1, Math.min(1.8, this.target[1])); for (const i of [0, 2]) this.target[i] = Math.max(-.8, Math.min(.8, this.target[i])); }
}
