// The screen module under node, with stub imports, for the kit's tests.
//
//   node kit.mjs WASM < PROGRAM
//
// PROGRAM is JSON: {"steps": [...]}, each step one of
//   {"state": VIEW}             writes VIEW with the app's state.js writer
//   {"clock": MS}               sets what now_ms answers
//   {"level": X}                kit_level(X)
//   {"activate": NAME}          kit_activate on the first node named NAME
//   {"press": [NAME, DOWN]}     kit_press on the first node named NAME
//   {"content": [FIELD, H]}     kit_field_content(FIELD, H), recording it
//   {"layout": W}               kit_layout(W), then kit_dock(), recording both
//   {"dock": true}              kit_dock() alone, recording it
// and the answer, on stdout, is a record per press, layout and dock step:
// {content: {commands, height}, dock: {commands, height}, tree, fields,
// lines, wake, error, measured, shown, palette}. content is null for a dock
// step, and with dock for a press or content step; shown is kit_press's
// answer for a press step, kit_field_content's for a content step; lines is
// kit_lines' (draw.js's readLines); measured counts the measure_text calls
// since the last record; palette is kit_palette's colours, by kit_color, as
// 0xRRGGBBAA. Text measures as 0.55 of its size per character and a line as
// 1.2 times its size, so layout is the same on every machine.

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const phone = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "tray", "phone");
const { writeState } = await import(join(phone, "state.js"));
const { readFrame, readHeader, readLines } = await import(join(phone, "draw.js"));
const { readTree } = await import(join(phone, "tree.js"));

const [wasm] = process.argv.slice(2);
const COLORS = 15; // kit.h's KIT_COLORS
const program = JSON.parse(readFileSync(0, "utf8"));
const decoder = new TextDecoder();
let memory = null;
let clock = 0;
let measured = 0;
const imports = {
  kit: {
    measure_text: (address, length, size) => {
      measured += 1;
      return [...decoder.decode(new Uint8Array(memory.buffer, address, length))].length * size * 0.55;
    },
    line_height: (size) => size * 1.2,
    now_ms: () => clock,
  },
};
const { instance } = await WebAssembly.instantiate(readFileSync(wasm), imports);
const kit = instance.exports;
memory = kit.memory;

const part = (address) => {
  const { commands, height } = readFrame(memory, address);
  return { commands, height, generation: readHeader(memory, address).generation };
};
const named = (name) => readTree(memory, kit.kit_tree()).findIndex((node) => node.name === name);
const records = [];
const record = (content, dock, shown = 0) => {
  records.push({
    content,
    dock,
    tree: readTree(memory, kit.kit_tree()),
    fields: [0, 1].map((field) => [...new Float32Array(memory.buffer, kit.kit_field_rect(field), 4)]),
    lines: readLines(memory, kit.kit_lines()),
    wake: kit.kit_wake(),
    palette: [...new Uint32Array(memory.buffer, kit.kit_palette(), COLORS)],
    error: kit.kit_error(),
    measured,
    shown,
  });
  measured = 0;
};
for (const step of program.steps) {
  if ("state" in step) writeState(memory, kit.kit_state(), step.state);
  if ("clock" in step) clock = step.clock;
  if ("level" in step) kit.kit_level(step.level);
  if ("activate" in step) kit.kit_activate(named(step.activate));
  if ("press" in step) {
    const [name, down] = step.press;
    record(null, null, kit.kit_press(named(name), down ? 1 : 0));
  }
  if ("content" in step) {
    const [field, height] = step.content;
    record(null, null, kit.kit_field_content(field, height));
  }
  if ("layout" in step) {
    const content = part(kit.kit_layout(step.layout));
    record(content, part(kit.kit_dock()));
  }
  if ("dock" in step) record(null, part(kit.kit_dock()));
}
process.stdout.write(JSON.stringify(records));
