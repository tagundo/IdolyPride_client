// SPDX-License-Identifier: AGPL-3.0-or-later
// The look of the game's dressing room: runs the character shaders that the game itself carries.
//
// The file "actor-shader" of the Android game holds every shader also as OpenGL ES 3 source, which is what
// WebGL 2 reads. Nothing of it is part of this project: the page reads it from the installed game files.
// The numbers below are those of the dressing room's light (env_dress_dressroom-00-000-noon).
import {Bundle, lz4Decode} from "./bundle.js";

const RADIAN = Math.PI / 180, GLES = 9;
export const LOOK_FILES = ["actor-shader", "t_evm_chr-all_cub_spclit_general-00", "t_evm_chr-eye_cub_spclit_general-00"];
/** A light direction before the camera, from two angles as the game turns them. */
const direction = (x, y) => [Math.sin(y) * Math.cos(x), -Math.sin(x), Math.cos(y) * Math.cos(x)];
const ROOM = {
  _MatCapLightColor: [.98, .98, .98, 1], _MatCapMainLight: [...direction(10 * -RADIAN, -10 * RADIAN), 0], _MatCapParam: [.3, 1, 0, 32], _ShadeMultiplyColor: [1, 1, 1, 1],
  _MatCapRimLight: [...direction(5 * RADIAN, 8 * RADIAN), 0], _MatCapRimColor: [.3302, .3302, .3302, 1], _GlobalLightParameter: [0, 0, 0, 0], _ActorShadowParams: [0, 0, 0, 0],
  _VLSpecColor: [.867, .867, .867, 1], _VLEyeSpecColor: [1.2, 1.2, 1.2, 1],
};
const OUTLINE = {least: .05, most: 1, distance: 20, view: 42.5}; // The line of the game's own camera; ``view`` is its curve near 30 degrees.
const GLOBAL_KEYWORDS = ["USE_REFLECTION_TEXTURE", "USE_EYE_REFLECTION_TEXTURE", "_DEBUG_OFF"];
const linear = v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;

/** The sources of both stages, with the lines that only desktop drivers accept taken out. */
export function stages(text) {
  const middle = text.indexOf("#ifdef FRAGMENT\n"); return [["#ifdef VERTEX\n", text.slice(0, middle)], ["#ifdef FRAGMENT\n", text.slice(middle)]].map(([mark, part]) => {
    part = part.slice(part.indexOf(mark) + mark.length); return part.slice(0, part.lastIndexOf("#endif")).replace("#define UNITY_SUPPORTS_UNIFORM_LOCATION 1", "#define UNITY_SUPPORTS_UNIFORM_LOCATION 0"); });
}

class Shader {
  constructor(value) {
    const form = value.m_ParsedForm; this.name = form.m_Name; this.names = form.m_KeywordNames; this.value = value; this.queue = 2000;
    this.defaults = {}; for (const row of form.m_PropInfo.m_Props) this.defaults[row.m_Name] = {color: row.m_Type === 0 && !(row.m_Flags & 16), values: [0, 1, 2, 3].map(i => row[`m_DefValue[${i}]`]), texture: row.m_DefTexture?.m_DefaultName};
    this.passes = form.m_SubShaders[0].m_Passes.map(pass => { const state = pass.m_State, tags = Object.fromEntries((state.m_Tags.tags ?? []).map(({first, second}) => [first, second])); return {used: pass.m_Type ? pass.m_UseName : null, light: tags.LIGHTMODE, queue: tags.QUEUE, state, programs: (pass.progVertex.m_PlayerSubPrograms ?? []).flat()}; });
    const first = this.passes.find(pass => pass.light === "VLActor"); if (first?.queue) this.queue = 2000 + Number(first.queue.split("+")[1] ?? 0);
  }
  #entries() {
    if (this.entries) return this.entries; const {platforms, offsets, compressedLengths, decompressedLengths, compressedBlob: blob} = this.value, at = platforms.indexOf(GLES); if (at < 0) throw new Error("look_platform_missing");
    const parts = offsets[at].map((offset, i) => { const raw = blob.subarray(offset, offset + compressedLengths[at][i]), size = decompressedLengths[at][i]; return raw.length === size ? raw : lz4Decode(raw, size); }), view = new DataView(parts[0].buffer, parts[0].byteOffset);
    return this.entries = Array.from({length: view.getInt32(0, true)}, (_, i) => { const [offset, length, part] = [4, 8, 12].map(k => view.getInt32(i * 12 + k, true)); return parts[part].subarray(offset, offset + length); });
  }
  /** The variant for the switches of a material, as text of both stages. */
  source(pass, keywords) {
    const wanted = new Set([...keywords, ...GLOBAL_KEYWORDS]), score = program => program.m_KeywordIndices.reduce((sum, i) => sum + (wanted.has(this.names[i]) ? 1 : -10), 0);
    const best = pass.programs.reduce((a, b) => score(b) > score(a) ? b : a); return stages(new TextDecoder("latin1").decode(this.#entries()[best.m_BlobIndex]));
  }
}

export class Look {
  constructor(gl, files) {
    this.gl = gl; const assets = new Bundle(files[0]).assets[0]; this.shaders = new Map(); this.programs = new Map(); this.assets = assets; this.objects = new Map(assets.objects.filter(row => row.type === "Shader").map(row => [row.id, row]));
    this.outline = [...this.objects.values()].map(row => row.id).find(id => this.shader(id).name === "Hidden/VL SRP/Outline"); this.cubes = {_VLSpecCube: this.#cube(files[1]), _VLEyeSpecCube: this.#cube(files[2])};
    this.solid = Object.fromEntries([["white", [255, 255, 255, 255]], ["black", [0, 0, 0, 0]], ["bump", [128, 128, 255, 255]]].map(([name, color]) => { const texture = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, texture); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(color)); return [name, texture]; }));
    this.blocks = [gl.createBuffer(), gl.createBuffer()]; this.scratch = new Float32Array(256);
  }
  shader(id) { let shader = this.shaders.get(id); if (!shader) { const row = this.objects.get(id); if (!row) return null; this.shaders.set(id, shader = new Shader(this.assets.read(row))); } return shader; }

  #cube(raw) { // 64 x 64, shared-exponent colours, all sizes one after another for each side.
    const gl = this.gl, bundle = new Bundle(raw), assets = bundle.assets[0], value = assets.read(assets.objects.find(row => row.type === "Cubemap")), data = value.m_StreamData.size ? bundle.stream(value.m_StreamData) : value["image data"]; if (value.m_TextureFormat !== 22) throw new Error("look_cube_unsupported");
    const texture = gl.createTexture(); gl.bindTexture(gl.TEXTURE_CUBE_MAP, texture); let at = 0; for (let side = 0; side < 6; side++) { const start = at; for (let level = 0, size = value.m_Width; level < value.m_MipCount; level++, size = Math.max(1, size >> 1)) { gl.texImage2D(gl.TEXTURE_CUBE_MAP_POSITIVE_X + side, level, gl.RGB9_E5, size, size, 0, gl.RGB, gl.UNSIGNED_INT_5_9_9_9_REV, new Uint32Array(data.slice(at, at + size * size * 4).buffer)); at += size * size * 4; } at = start + value.m_CompleteImageSize; }
    gl.texParameteri(gl.TEXTURE_CUBE_MAP, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_CUBE_MAP, gl.TEXTURE_MAX_LEVEL, value.m_MipCount - 1); return texture;
  }

  #program(shader, pass, material) {
    const key = [shader.name, pass.state.m_Name, ...material.keywords].join("|"); let row = this.programs.get(key); if (row) return row;
    const gl = this.gl, program = gl.createProgram(); ["in_POSITION0", "in_NORMAL0", "in_TEXCOORD0", "in_TEXCOORD1", "in_COLOR0", "in_TANGENT0"].forEach((name, i) => gl.bindAttribLocation(program, i, name));
    shader.source(pass, material.keywords).forEach((source, i) => { const part = gl.createShader(i ? gl.FRAGMENT_SHADER : gl.VERTEX_SHADER); gl.shaderSource(part, source); gl.compileShader(part); if (!gl.getShaderParameter(part, gl.COMPILE_STATUS)) throw new Error("look_compile: " + key + " " + gl.getShaderInfoLog(part)); gl.attachShader(program, part); });
    gl.linkProgram(program); if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error("look_link: " + key + " " + gl.getProgramInfoLog(program));
    row = {program, globals: [], samplers: [], blocks: []}; gl.useProgram(program); const count = gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS), indices = Array.from({length: count}, (_, i) => i), inBlock = gl.getActiveUniforms(program, indices, gl.UNIFORM_BLOCK_INDEX), offsets = gl.getActiveUniforms(program, indices, gl.UNIFORM_OFFSET);
    indices.forEach(i => { const info = gl.getActiveUniform(program, i), name = info.name.replace(/\[0\]$/, "").replace(/^hlslcc_mtx4x4/, "").replace(/^.*\./, "");
      if (inBlock[i] >= 0) (row.blocks[inBlock[i]] ??= {rows: []}).rows.push({name, offset: offsets[i] / 4, size: info.type === gl.FLOAT ? 1 : info.type === gl.FLOAT_VEC2 ? 2 : 4, array: info.size});
      else if (info.type === gl.SAMPLER_2D || info.type === gl.SAMPLER_CUBE) { const unit = row.samplers.length; gl.uniform1i(gl.getUniformLocation(program, info.name), unit); row.samplers.push({name, cube: info.type === gl.SAMPLER_CUBE}); }
      else row.globals.push({name, at: gl.getUniformLocation(program, info.name), size: info.type === gl.FLOAT_VEC3 ? 3 : info.type === gl.FLOAT ? 1 : 4}); });
    row.blocks.forEach((block, i) => { block.size = gl.getActiveUniformBlockParameter(program, i, gl.UNIFORM_BLOCK_DATA_SIZE); block.material = gl.getActiveUniformBlockName(program, i).includes("Material"); gl.uniformBlockBinding(program, i, block.material ? 0 : 1); }); this.programs.set(key, row); return row;
  }

  /** One value of a material, as the game hands it to the shader: colours are turned into light. */
  #value(shader, material, name, extra) {
    if (extra[name]) return extra[name]; if (name.endsWith("_ST")) return material.places[name.slice(0, -3)] ?? [1, 1, 0, 0]; const known = shader.defaults[name], color = material.colors[name];
    if (color) return known?.color ? [linear(color.r), linear(color.g), linear(color.b), color.a] : [color.r, color.g, color.b, color.a]; if (name in material.floats) return [material.floats[name], 0, 0, 0]; if (!known) return [0, 0, 0, 0]; return known.color ? [...known.values.slice(0, 3).map(linear), known.values[3]] : known.values;
  }

  /** What to draw, in the order of the game: every part by its queue with the passes of the character, then the outlines. */
  plan(parts) {
    const rows = parts.flatMap(part => part.ranges.map(range => ({part, range, shader: this.shader(range.material.shader)}))).filter(row => row.shader), order = [];
    rows.sort((a, b) => a.shader.queue - b.shader.queue); for (const row of rows) for (const light of ["VLActor", "VLActorCoverZPrePass", "VLActorCover"]) { const pass = row.shader.passes.find(item => item.light === light); if (pass) order.push({...row, pass}); }
    const outline = this.shader(this.outline), line = outline.passes.find(pass => pass.light === "VLOutline"); for (const row of rows) if (row.shader.passes.some(pass => /Outline\/USEVERTEX/i.test(pass.used ?? ""))) order.push({...row, shader: outline, pass: line}); return order;
  }

  /** ``camera``: view, projection (both 16 numbers), position, angle. ``textureOf`` gives the texture for a slot of a material. */
  draw(order, camera, textureOf, extra) {
    const gl = this.gl, globals = {...ROOM, unity_MatrixVP: camera.both, unity_MatrixV: camera.view, _WorldSpaceCameraPos: camera.position, _VLCameraPos: [...camera.position, 1], _OutlineParam: [OUTLINE.least, OUTLINE.most, 1 / OUTLINE.distance, camera.angle / OUTLINE.view]};
    gl.enable(gl.DEPTH_TEST); gl.enable(gl.STENCIL_TEST); gl.frontFace(gl.CW); const compare = [0, gl.NEVER, gl.LESS, gl.EQUAL, gl.LEQUAL, gl.GREATER, gl.NOTEQUAL, gl.GEQUAL, gl.ALWAYS], mix = [gl.ZERO, gl.ONE, gl.DST_COLOR, gl.SRC_COLOR, gl.ONE_MINUS_DST_COLOR, gl.SRC_ALPHA, gl.ONE_MINUS_SRC_COLOR, gl.DST_ALPHA, gl.ONE_MINUS_DST_ALPHA, gl.SRC_ALPHA_SATURATE, gl.ONE_MINUS_SRC_ALPHA], keep = [gl.KEEP, gl.ZERO, gl.REPLACE, gl.INCR, gl.DECR, gl.INVERT, gl.INCR_WRAP, gl.DECR_WRAP];
    for (const {part, range, shader, pass} of order) {
      const {material} = range, {state} = pass, read = row => row.name in material.floats ? material.floats[row.name] : row.val, blend = state.rtBlend0, cull = read(state.culling), row = this.#program(shader, pass, material); gl.useProgram(row.program);
      if (cull) { gl.enable(gl.CULL_FACE); gl.cullFace(cull === 1 ? gl.FRONT : gl.BACK); } else gl.disable(gl.CULL_FACE); gl.depthMask(read(state.zWrite) > 0); gl.depthFunc(compare[read(state.zTest)] || gl.LEQUAL);
      const [source, target] = [read(blend.srcBlend), read(blend.destBlend)]; if (source === 1 && target === 0) gl.disable(gl.BLEND); else { gl.enable(gl.BLEND); gl.blendFuncSeparate(mix[source], mix[target], mix[read(blend.srcBlendAlpha)], mix[read(blend.destBlendAlpha)]); } const mask = read(blend.colMask); gl.colorMask((mask & 8) > 0, (mask & 4) > 0, (mask & 2) > 0, (mask & 1) > 0);
      gl.stencilFunc(compare[read(state.stencilOp.comp)] || gl.ALWAYS, read(state.stencilRef), read(state.stencilReadMask)); gl.stencilOp(keep[read(state.stencilOp.fail)], keep[read(state.stencilOp.zFail)], keep[read(state.stencilOp.pass)]); gl.stencilMask(read(state.stencilWriteMask));
      for (const item of row.globals) { const value = globals[item.name] ?? [0, 0, 0, 0]; if (item.size === 3) gl.uniform3fv(item.at, value.slice(0, 3)); else if (item.size === 1) gl.uniform1f(item.at, value[0]); else gl.uniform4fv(item.at, value); }
      row.samplers.forEach(({name, cube}, unit) => { gl.activeTexture(gl.TEXTURE0 + unit); if (cube) gl.bindTexture(gl.TEXTURE_CUBE_MAP, this.cubes[name] ?? null); else gl.bindTexture(gl.TEXTURE_2D, textureOf(material, name, part) ?? this.solid[shader.defaults[name]?.texture] ?? this.solid.black); });
      for (const block of row.blocks) { const data = this.scratch.fill(0, 0, block.size / 4); for (const item of block.rows) { const value = block.material ? this.#value(shader, material, item.name, extra) : item.name === "unity_ObjectToWorld" || item.name === "unity_WorldToObject" ? [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1] : [0, 0, 0, 0]; for (let i = 0; i < Math.min(value.length, item.size * item.array); i++) data[item.offset + i] = value[i]; }
        const unit = block.material ? 0 : 1; gl.bindBuffer(gl.UNIFORM_BUFFER, this.blocks[unit]); gl.bufferData(gl.UNIFORM_BUFFER, data.subarray(0, block.size / 4), gl.DYNAMIC_DRAW); gl.bindBufferBase(gl.UNIFORM_BUFFER, unit, this.blocks[unit]); }
      gl.bindVertexArray(part.array); gl.drawElements(gl.TRIANGLES, range.count, gl.UNSIGNED_INT, range.at * 4);
    }
    gl.bindVertexArray(null); gl.colorMask(true, true, true, true); gl.depthMask(true); gl.stencilMask(255); gl.disable(gl.STENCIL_TEST); gl.disable(gl.BLEND); gl.disable(gl.CULL_FACE); gl.depthFunc(gl.LEQUAL); gl.activeTexture(gl.TEXTURE0);
  }
}
