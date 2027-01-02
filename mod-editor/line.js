// SPDX-License-Identifier: AGPL-3.0-or-later
// How thick the outline of an outfit is drawn. The game keeps it in every point, next to the colour of the line: 1 is its
// full width, 0 is no line at all. A file holds these numbers as bytes, which end at 1, so a thicker line needs wider ones.
import {fromText, sizeOf, toText, withoutParts} from "./cut.js";
import {halfOf, layoutOf} from "./model.js";

/** What a recipe asks for: ``line`` is {all: for the whole outfit, parts: [{by, faces: {number of a mesh: triangles as text}}]}.
 *  Chosen triangles have their own number in place of ``all``. Gives a number for each point of a mesh, or null if nothing changes. */
export function widthsOf({line}, model, number) {
  const mesh = model.meshes[number], all = line?.all ?? 1, parts = (line?.parts ?? []).filter(row => row.faces[number]); if (!mesh.colors || all === 1 && !parts.length) return null;
  const out = new Float32Array(mesh.count).fill(all); for (const {by, faces} of parts) { const set = fromText(faces[number], sizeOf(mesh)); let t = 0; for (const list of mesh.whole ?? mesh.parts) for (let k = 0; k < list.length; k += 3, t++) if (set[t]) for (let r = 0; r < 3; r++) out[list[k + r]] = by; }
  return out;
}
/** The colours of the points with the line in this width. */
export function drawnWith(colors, widths) { const out = colors.slice(); widths?.forEach((by, i) => { out[i * 4 + 3] *= by; }); return out; }

/** ``line`` with a width of their own for the chosen triangles (a byte for each, by mesh); without ``by`` they follow the whole outfit again. */
export function chosenLine(line, chosen, by) {
  const faces = sets => Object.fromEntries(sets.flatMap((set, i) => set.some(Boolean) ? [[i, toText(set)]] : [])), rest = (line?.parts ?? []).map(row => ({...row, sets: chosen.map((set, i) => { const own = row.faces[i] ? fromText(row.faces[i], set.length) : new Uint8Array(set.length); return own.map((on, t) => on && !set[t] ? 1 : 0); })}));
  if (by !== undefined && chosen.some(set => set.some(Boolean))) { const same = rest.find(row => row.by === by); if (same) same.sets = same.sets.map((set, i) => set.map((on, t) => on || chosen[i][t] ? 1 : 0)); else rest.push({by, sets: chosen}); }
  return tidied({all: line?.all ?? 1, parts: rest.map(({by, sets}) => ({by, faces: faces(sets)}))});
}
/** Without what says nothing; undefined if that is all of it. */
export function tidied(line) { const parts = (line?.parts ?? []).filter(row => Object.keys(row.faces).length), all = line?.all ?? 1; return all === 1 && !parts.length ? undefined : {...all !== 1 && {all}, ...parts.length && {parts}}; }
/** ``line`` for a model that lost some parts of its meshes; ``drop(i, n)``: part ``n`` of mesh ``i`` is gone. */
export const lineWithout = (line, model, drop) => line && tidied({...line, parts: (line.parts ?? []).map(row => ({...row, faces: Object.fromEntries(Object.entries(row.faces).map(([i, text]) => [i, withoutParts(text, model.meshes[i], n => drop(i, n))]).filter(([, text]) => text))}))});

/** Writes the widths into the file. The last of all edits of the meshes: a mesh that needs wider numbers moves to the end of the file. */
export function writeLine(model, recipe) {
  const rows = model.meshes.map((mesh, i) => [mesh, widthsOf(recipe, model, i)]).filter(([, widths]) => widths).map(([mesh, widths]) => [mesh, drawnWith(mesh.colors, widths)]), wider = ([mesh, colors]) => !mesh.thick && colors.some((v, at) => at % 4 === 3 && v > 1);
  for (const [mesh, colors] of rows.filter(row => !wider(row))) mesh.width(colors); for (const [mesh, colors] of rows.filter(wider)) thicken(model, mesh, colors);
}
function thicken({assets}, mesh, colors) {
  const object = assets.byId.get(mesh.renderer.m_Mesh.m_PathID), value = assets.read(object), data = value.m_VertexData, old = data.m_DataSize, count = data.m_VertexCount, c = data.m_Channels[3], own = c.stream;
  const channels = data.m_Channels.map((row, i) => i === 3 ? {...row, format: 1} : row.dimension && row.stream === own && row.offset > c.offset ? {...row, offset: row.offset + 4} : row), from = layoutOf(data.m_Channels, count), to = layoutOf(channels, count), out = new Uint8Array(to.size), view = new DataView(out.buffer);
  for (let s = 0; s < 4; s++) { if (!from.strides[s]) continue; if (s !== own) { out.set(old.subarray(from.starts[s], from.starts[s] + from.strides[s] * count), to.starts[s]); continue; }
    for (let i = 0; i < count; i++) { const a = from.starts[s] + i * from.strides[s], b = to.starts[s] + i * to.strides[s]; out.set(old.subarray(a, a + c.offset), b); for (let k = 0; k < 4; k++) view.setUint16(b + c.offset + k * 2, halfOf(k < 3 ? old[a + c.offset + k] / 255 : colors[i * 4 + 3]), true); out.set(old.subarray(a + c.offset + 4, a + from.strides[s]), b + c.offset + 8); } }
  value.m_VertexData = {...data, m_Channels: channels, m_DataSize: out}; assets.replace(object, assets.pack(object, value));
}
